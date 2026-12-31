"""Sensy reads the words inside stored PDF and text files.

Only files the person can already download are opened: the same project check as the download route, and the same proof
that the file is an approved upload (``approved_source``). A file indexed from the NAS but never uploaded is not opened.
Pages that are only a picture (a scan, a photo, a drawing exported as an image) have no words to read, and are said so.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

from sqlalchemy import select

from . import agent_file_photos, chat_sources
from .access import visible_project_ids

TOOL = 'read_files'
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_FILES = 40
MAX_SECONDS = 20
MAX_PAGES = 40
MAX_TEXT = 200_000
PART = 4_000
TEXT_ENDINGS = ('.txt', '.csv', '.md')

SPEC = {'name': TOOL,
        'description': ('Read the words inside stored PDF and text files, including drawing PDFs. With words: search the '
                        'files. With document_id: read one file, a part at a time, or one photo or scan if the Admin allows it.'),
        'parameters': {'type': 'object', 'properties': {
            'words': {'type': 'string', 'maxLength': 100}, 'document_id': {'type': 'integer'},
            'part': {'type': 'integer', 'minimum': 1}}}}

_ASKS = re.compile(r'\bpdfs?\b|\bscan(s|ned)?\b|\bphotos?\b|drawings?|\bfiles?\b|documents?|attach|agreement|contract|specification|inside the|'
                   r'ఫైల్|డ్రాయింగ్|పత్ర|డాక్యుమెంట్|అగ్రిమెంట్|ఒప్పంద', re.IGNORECASE)

# Run apart from the app, with a cap on time and memory: a damaged or hostile PDF must not take StudioOS down.
_WORKER = """
import sys
if sys.platform.startswith('linux'):
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2, 768 * 1024**2))
import pypdfium2 as pdfium
out, size = [], 0
with pdfium.PdfDocument(sys.stdin.buffer.read()) as pdf:
    for number in range(min(len(pdf), int(sys.argv[1]))):
        text = pdf[number].get_textpage().get_text_bounded()
        out.append(text)
        size += len(text)
        if size > int(sys.argv[2]):
            break
sys.stdout.buffer.write('\\f'.join(out).encode('utf-8', 'replace'))
"""


def asks_about_files(message: str) -> bool:
    return bool(_ASKS.search(message or ''))


def _pdf_words(path: str) -> str:
    try:
        with open(path, 'rb') as source:
            done = subprocess.run([sys.executable, '-I', '-c', _WORKER, str(MAX_PAGES), str(MAX_TEXT)], stdin=source,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                                  env={'PATH': os.defpath}, check=True)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.decode('utf-8', 'replace')[:MAX_TEXT]


def _words_of(db, document) -> str | None:
    """The file's text, or None when this file is not one that can be read."""
    from .intake_documents import approved_source
    name = (document.name or '').casefold()
    if not name.endswith(('.pdf',) + TEXT_ENDINGS) or (document.size_bytes or 0) > MAX_FILE_BYTES:
        return None
    try:
        path, _, _ = approved_source(db, document)
    except ValueError:
        return None
    if name.endswith('.pdf'):
        return _pdf_words(str(path))
    try:
        return Path(path).read_bytes().decode('utf-8-sig', 'replace')[:MAX_TEXT]
    except OSError:
        return None


def _visible(db, user):
    from .db import Document, Project
    allowed = visible_project_ids(db, user)
    gone = set(db.scalars(select(Project.id).where(Project.deleted_at.is_not(None))))
    query = select(Document).order_by(Document.id.desc())
    if allowed is not None:
        query = query.where(Document.project_id.in_(allowed))
    return [d for d in db.scalars(query) if d.project_id not in gone]


def _note(sink, document) -> None:
    if document.project_id:
        chat_sources.note(sink, 'project', document.project_id)
    else:
        chat_sources.note(sink, 'project', 0, 'scope')


def _read_picture(db, document, sink: dict) -> dict:
    from .intake_documents import approved_source
    try:
        path, _, _ = approved_source(db, document)
    except ValueError:
        return {'error': 'That kind of file cannot be read here.'}
    if sink.get('pictures_read', 0) >= agent_file_photos.PER_QUESTION:
        return {'error': 'Enough pictures have been read for this question. Ask again for another one.'}
    sink['pictures_read'] = sink.get('pictures_read', 0) + 1
    try:
        text = agent_file_photos.words_in(db, path, document.name)
    except agent_file_photos.CannotRead as error:
        return {'error': str(error)}
    _note(sink, document)
    return {'id': document.id, 'name': document.name, 'text': text,
            'note': f'Read from a picture (first {agent_file_photos.MAX_PAGES} pages at most), so it can have mistakes. Say so.'}


def read_files(db, user, args: dict, sink: dict) -> dict:
    if user is None:
        return {'error': 'Sign in to read files.'}
    words = [w for w in str((args or {}).get('words') or '').casefold().split() if w][:6]
    documents = _visible(db, user)
    if (args or {}).get('document_id') not in (None, ''):
        try:
            wanted, part = int(args['document_id']), max(int(args.get('part') or 1), 1)
        except (TypeError, ValueError):
            return {'error': 'The file number and the part are whole numbers.'}
        document = next((d for d in documents if d.id == wanted), None)
        if document is None:
            return {'error': 'That file is not there, or this person cannot open it.'}
        text = _words_of(db, document)
        if not (text or '').strip() and agent_file_photos.is_picture(document.name) and agent_file_photos.enabled(db):
            return _read_picture(db, document, sink)
        if text is None:
            return {'error': 'That kind of file cannot be read here.'}
        if not text.strip():
            return {'error': 'That file has no readable words. It may be a scan or a picture.'}
        _note(sink, document)
        parts = max((len(text) + PART - 1) // PART, 1)
        return {'id': document.id, 'name': document.name, 'part': min(part, parts), 'parts': parts,
                'text': text[(min(part, parts) - 1) * PART:min(part, parts) * PART]}
    if not words:
        return {'error': 'Give words to look for, or a file number.'}
    started, found, read, unread = time.monotonic(), [], 0, 0
    for document in documents:
        if len(found) >= 6 or read >= MAX_FILES or time.monotonic() - started > MAX_SECONDS:
            break
        text = _words_of(db, document)
        if text is None or not text.strip():
            unread += 1
            continue
        read += 1
        low = (document.name + '\n' + text).casefold()
        if not all(w in low for w in words):
            continue
        spot = max(text.casefold().find(words[0]) - 120, 0)
        _note(sink, document)
        found.append({'id': document.id, 'name': document.name, 'excerpt': ' '.join(text[spot:spot + 360].split())})
    out = {'found': found, 'files_searched': read, 'files_that_could_not_be_read': unread}
    if read + unread < len(documents):
        out['note'] = 'Only the newest files were searched. Say so if nothing was found.'
    return out

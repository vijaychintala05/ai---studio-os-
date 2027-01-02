"""Indexed documents: the list, the file download and the NAS index run.

Moved out of main.py without changing the code; only `@app.` became `@router.`. The router is included in
main.py where its first route used to be, so route order is unchanged.
"""
from __future__ import annotations
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import visible_project_ids
from .db import Document, Project, User, add_audit
from .document_categories import active_file_categories
from .deps import get_db
from .security import current_user, permit

router = APIRouter()


def visible_documents(*, user, db, limit):
    """Read document metadata in the person's project scope, before applying the limit."""
    allowed = visible_project_ids(db, user)
    query = select(Document)
    if allowed is not None:
        query = query.where(Document.project_id.in_(allowed))
    rows = db.scalars(query.order_by(Document.id.desc()).limit(limit)).all()
    return [{"id":d.id,"name":d.name,"relative_path":d.relative_path,"project_id":d.project_id,
             "size_bytes":d.size_bytes,"doc_type":d.doc_type,"category":d.category,"created_at":d.created_at.isoformat() if d.created_at else None} for d in rows]


@router.get('/api/documents')
def documents(user:User=Depends(current_user),db:Session=Depends(get_db)):
    return visible_documents(user=user, db=db, limit=500)


@router.get('/api/documents/categories')
def document_categories(user:User=Depends(permit('admin','manager'))):
    """The approved business categories a file may be given (the list is fixed in document_categories.py)."""
    return {'categories': active_file_categories()}


@router.get('/api/documents/{document_id}/file')
def document_file(document_id:int,user:User=Depends(current_user),db:Session=Depends(get_db), drawing_page: int | None = None):
    from fastapi.responses import FileResponse
    from .intake_documents import approved_source
    document=db.get(Document,document_id)
    allowed=visible_project_ids(db,user)
    if not document or (allowed is not None and document.project_id not in allowed):raise HTTPException(404,'Document not found')
    try:path,filename,_=approved_source(db,document)
    except ValueError as ex:raise HTTPException(404,str(ex))
    if drawing_page is not None:
        if not document.name.lower().endswith('.pdf'):
            raise HTTPException(422, 'Choose a PDF drawing.')
        return drawing_image(path, drawing_page)
    return FileResponse(path,media_type='application/octet-stream',filename=filename,
        headers={'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; sandbox"})


@router.post('/api/documents/index-nas')
def index_nas(user:User=Depends(permit('admin','manager')),db:Session=Depends(get_db)):
    # Never accepts a user-supplied path. Index only explicitly mounted root and never read file contents.
    root_s=os.getenv('STUDIOOS_NAS_ROOT','').strip()
    if not root_s: raise HTTPException(400,'STUDIOOS_NAS_ROOT is not configured. Mount a read-only NAS folder first.')
    root=Path(root_s).resolve()
    if not root.is_dir(): raise HTTPException(400,'Configured NAS directory does not exist')
    existing=set(db.scalars(select(Document.relative_path)).all())
    projects=db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()
    inserted=0; scanned=0
    allowed={'.pdf','.dwg','.dxf','.skp','.rvt','.rfa','.xlsx','.xls','.csv','.png','.jpg','.jpeg','.webp','.docx','.ifc','.txt'}
    for p in root.rglob('*'):
        scanned+=1
        if scanned>4000: break
        if not p.is_file() or p.is_symlink() or p.suffix.lower() not in allowed: continue
        try:
            if not p.resolve().is_relative_to(root): continue
            rel=p.relative_to(root).as_posix()
            if rel in existing: continue
            matched=next((proj for proj in projects if proj.name.casefold() in rel.casefold()),None)
            db.add(Document(project_id=matched.id if matched else None,name=p.name,relative_path=rel,doc_type=p.suffix.lower().lstrip('.'),size_bytes=p.stat().st_size))
            inserted+=1; existing.add(rel)
        except (OSError,ValueError): continue
    if inserted: add_audit(db,'index','document',0,f'Indexed {inserted} new NAS document references',actor=user.username)
    db.commit(); return {"added":inserted,"scanned":min(scanned,4000),"scope":"filenames and metadata only"}


def drawing_image(path, page, *, validate_only=False):
    """Render only a single numbered sheet in a short-lived process. Never serve active PDF content inline."""
    import subprocess
    import sys
    from fastapi.responses import Response
    if not 1 <= page <= 10000 or Path(path).stat().st_size > 32 * 1024 * 1024:
        raise HTTPException(422, 'Choose a valid page of a PDF up to 32 MB.')
    worker = """
import sys
if sys.platform.startswith('linux'):
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2, 768 * 1024**2))
import pypdfium2 as pdfium
with pdfium.PdfDocument(sys.stdin.buffer.read()) as pdf:
    page = pdf[int(sys.argv[1]) - 1]
    w, h = page.get_size()
    if not (0 < w <= 100000 and 0 < h <= 100000):
        sys.exit(1)
    if sys.argv[2] == 'validate':
        sys.exit(0)
    bitmap = page.render(scale=min(4, 1800 / max(w, h)))
    bitmap.to_pil().save(sys.stdout.buffer, format='PNG')
"""
    try:
        with open(path, 'rb') as source:
            result = subprocess.run([sys.executable, '-I', '-c', worker, str(page),
                                     'validate' if validate_only else 'render'], stdin=source,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                                    env={'PATH': os.defpath}, check=True)
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(422, 'Cannot render that page. Check the page number and use an unlocked PDF.')
    if validate_only:
        return
    return Response(content=result.stdout, media_type='image/png',
                    headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})

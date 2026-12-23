"""Sharp drawing pages for a phone: a page is cut once into small PNG squares ("tiles") at several sizes, so the viewer loads only what is
on the screen and stays sharp when zoomed in. Also the comparison sheet: what the newer revision removed is orange, what it added is blue
and what stayed is grey.

The work runs in a short-lived process with limits on time and memory, one page at a time, and the result is kept beside the files it came
from under their fingerprints. The kept squares can be deleted at any time; they are made again when next opened."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

TILE = 512
SIDES = (750, 1500, 3000, 6000)        # the long side of each size, in pixels; the largest is about 180 dpi on an A1 sheet
COMPARE_SIDE = 3000
MAX_PAGES_KEPT = 400
WAIT_SECONDS = 60
_ONE_AT_A_TIME = threading.Semaphore(1)


class SheetError(ValueError):
    """The page cannot be shown; the message is for the person."""


class SheetBusy(Exception):
    """Another page is still being prepared."""


_WORKER = r'''
import json, sys
if sys.platform.startswith('linux'):
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (50, 50))
    resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024**2, 1536 * 1024**2))
from PIL import Image, ImageChops, ImageFilter, ImageOps
Image.MAX_IMAGE_PIXELS = 60_000_000
job = json.loads(sys.argv[1])

def load(source, page, side):
    if not source['pdf']:
        if page != 1:
            sys.exit(3)
        im = ImageOps.exif_transpose(Image.open(source['path'])).convert('RGB')
        im.thumbnail((side, side), Image.LANCZOS)
        return im, 1
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(source['path']) as pdf:
        count = len(pdf)
        if not 1 <= page <= count:
            sys.exit(3)
        sheet = pdf[page - 1]
        w, h = sheet.get_size()
        if not (0 < w <= 100000 and 0 < h <= 100000):
            sys.exit(1)
        return sheet.render(scale=min(6, side / max(w, h))).to_pil().convert('RGB'), count

im, pages = load(job['a'], job['page'], job['sides'][-1])
if job.get('b'):
    other, _ = load(job['b'], job['other_page'], job['sides'][-1])
    W, H = im.size
    fit = job.get('fit')
    if fit:
        # Two points marked on each sheet: where a point of the newer sheet lies on the older one (turn, size and shift together).
        size = lambda p, s: complex(p[0] * s.width, p[1] * s.height)
        a1, a2, b1, b2 = size(fit[0], im), size(fit[1], im), size(fit[2], other), size(fit[3], other)
        m = (b2 - b1) / (a2 - a1)
        c = b1 - m * a1
        other = other.transform((W, H), Image.AFFINE, (m.real, -m.imag, c.real, m.imag, m.real, c.imag), Image.BICUBIC, fillcolor='white')
    else:
        other = other.resize((W, H), Image.LANCZOS)
    old, new = (ImageOps.invert(x.convert('L')) for x in (im, other))
    near = lambda x: x.filter(ImageFilter.MaxFilter(3))          # a hair's breadth of difference is not a change
    removed, added, same = ImageChops.subtract(old, near(new)), ImageChops.subtract(new, near(old)), ImageChops.darker(old, near(new))
    ink = ((removed, (217, 95, 2)), (added, (31, 95, 191)), (same, (120, 120, 120)))
    out = []
    for band in range(3):
        channel = Image.new('L', (W, H), 255)
        for mask, colour in ink:
            channel = ImageChops.subtract(channel, mask.point([v * (255 - colour[band]) // 255 for v in range(256)]))
        out.append(channel)
    im = Image.merge('RGB', out)
levels, tile = [], job['tile']
sides = [s for s in job['sides'] if s < max(im.size)] + [max(im.size)]
for n in reversed(range(len(sides))):
    if max(im.size) > sides[n]:
        im = im.resize((max(1, round(im.width * sides[n] / max(im.size))), max(1, round(im.height * sides[n] / max(im.size)))), Image.LANCZOS)
    levels.insert(0, {'w': im.width, 'h': im.height})
    for row in range(0, im.height, tile):
        for col in range(0, im.width, tile):
            im.crop((col, row, min(col + tile, im.width), min(row + tile, im.height))).save(f"{job['out']}/{n}_{col // tile}_{row // tile}.png", compress_level=6)
with open(job['out'] + '/sheet.json', 'w') as f:
    json.dump({'pages': pages, 'tile': tile, 'levels': levels}, f)
'''


def cache_root() -> str:
    from .intake_wiring import intake_dir
    return os.path.join(os.path.dirname(intake_dir()), 'drawing_cache')


def sheet_key(digest: str, page: int, other: str = '', other_page: int = 1, fit=None) -> str:
    """The name of one kept page. It changes with the file, the page and the line-up, so an old picture is never shown for a new one."""
    if not re.fullmatch(r'[0-9a-f]{64}', digest) or (other and not re.fullmatch(r'[0-9a-f]{64}', other)) or not 1 <= page <= 10000 or not 1 <= other_page <= 10000:
        raise SheetError('Choose a valid page')
    if not other:
        return f'{digest}-{page}'
    import hashlib
    line = hashlib.sha256(json.dumps(fit).encode()).hexdigest()[:12]
    return f'{digest[:32]}-{page}-{other[:32]}-{other_page}-{line}'


def kept(key: str) -> dict | None:
    try:
        with open(os.path.join(cache_root(), key, 'sheet.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def tile_path(key: str, level: int, col: int, row: int) -> str | None:
    path = os.path.join(cache_root(), key, f'{int(level)}_{int(col)}_{int(row)}.png')
    return path if os.path.isfile(path) else None


def _prune(root: str) -> None:
    pages = [e for e in os.scandir(root) if e.is_dir() and not e.name.startswith('.')]
    for entry in sorted(pages, key=lambda e: e.stat().st_mtime)[:max(0, len(pages) - MAX_PAGES_KEPT)]:
        shutil.rmtree(entry.path, ignore_errors=True)


def prepare(key: str, a, page: int, b=None, other_page: int = 1, fit=None) -> dict:
    """Return the page's sizes, making its squares first when they are not kept yet. ``a`` and ``b`` are (path, is_pdf)."""
    ready = kept(key)
    if ready:
        return ready
    if not _ONE_AT_A_TIME.acquire(timeout=WAIT_SECONDS):
        raise SheetBusy()
    try:
        ready = kept(key)                      # somebody else may have just made it
        if ready:
            return ready
        root = cache_root()
        os.makedirs(root, exist_ok=True)
        work = tempfile.mkdtemp(prefix='.making-', dir=root)
        try:
            job = {'a': {'path': str(a[0]), 'pdf': a[1]}, 'page': page, 'out': work, 'tile': TILE, 'sides': list(SIDES)}
            if b:
                job.update(b={'path': str(b[0]), 'pdf': b[1]}, other_page=other_page, fit=fit, sides=[s for s in SIDES if s <= COMPARE_SIDE])
            done = subprocess.run([sys.executable, '-I', '-c', _WORKER, json.dumps(job)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=WAIT_SECONDS, env={'PATH': os.defpath})
            if done.returncode == 3:
                raise SheetError('This drawing does not have that page')
            if done.returncode:
                raise SheetError('This page cannot be shown. The file may be locked or damaged')
            os.replace(work, os.path.join(root, key))
            _prune(root)
        except subprocess.TimeoutExpired:
            raise SheetError('This page took too long to prepare. Ask for a lighter file')
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return kept(key)
    finally:
        _ONE_AT_A_TIME.release()

"""Drawing pages cut into squares, and the comparison colours. Runs the real worker on small made-up drawings; no server and no database."""
import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
Image = pytest.importorskip('PIL.Image')
pytest.importorskip('pypdfium2')


@pytest.fixture
def sheets(tmp_path, monkeypatch):
    # The module alone, with only the one setting it reads, so this test needs neither the web server nor a database.
    package = types.ModuleType('sheets_only')
    package.__path__ = []
    wiring = types.ModuleType('sheets_only.intake_wiring')
    wiring.intake_dir = lambda: str(tmp_path / 'files' / 'intake')
    monkeypatch.setitem(sys.modules, 'sheets_only', package)
    monkeypatch.setitem(sys.modules, 'sheets_only.intake_wiring', wiring)
    spec = importlib.util.spec_from_file_location('sheets_only.drawing_sheets', ROOT / 'studioos' / 'drawing_sheets.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    os.makedirs(tmp_path / 'files' / 'intake')
    return module


def pdf(path, boxes, pages=1, size=(1190, 842)):
    from reportlab.pdfgen.canvas import Canvas
    c = Canvas(str(path), pagesize=size)
    for _ in range(pages):
        for x, y, w, h in boxes:
            c.rect(x, y, w, h, stroke=0, fill=1)
        c.showPage()
    c.save()
    return str(path), True


def pixel(sheets, key, level, x, y):
    """The colour at a place given as a share of the page (from its top left)."""
    size = sheets.kept(key)['levels'][level]
    px, py = int(x * size['w']), int(y * size['h'])
    with Image.open(sheets.tile_path(key, level, px // sheets.TILE, py // sheets.TILE)) as im:
        return im.convert('RGB').getpixel((px % sheets.TILE, py % sheets.TILE))


def test_a_page_is_cut_once_into_sharp_squares(sheets, tmp_path):
    source = pdf(tmp_path / 'a.pdf', [(100, 100, 200, 200)], pages=2)
    key = sheets.sheet_key('a' * 64, 1)
    made = sheets.prepare(key, source, 1)
    assert made['pages'] == 2 and [max(v['w'], v['h']) for v in made['levels']] == [750, 1500, 3000, 6000]
    top = made['levels'][-1]
    files = {f for f in os.listdir(os.path.join(sheets.cache_root(), key)) if f.startswith('3_')}
    assert len(files) == -(-top['w'] // 512) * -(-top['h'] // 512)
    assert pixel(sheets, key, 3, 200 / 1190, 1 - 200 / 842) == (0, 0, 0) and pixel(sheets, key, 0, 0.9, 0.1) == (255, 255, 255)
    os.remove(source[0])
    assert sheets.prepare(key, source, 1) == made                       # kept: the file is not opened again


def test_a_missing_page_or_a_broken_file_gives_a_plain_message_and_leaves_nothing(sheets, tmp_path):
    source = pdf(tmp_path / 'a.pdf', [(10, 10, 20, 20)])
    with pytest.raises(sheets.SheetError, match='does not have that page'):
        sheets.prepare(sheets.sheet_key('b' * 64, 9), source, 9)
    (tmp_path / 'bad.pdf').write_bytes(b'%PDF-1.4 broken')
    with pytest.raises(sheets.SheetError, match='cannot be shown'):
        sheets.prepare(sheets.sheet_key('c' * 64, 1), (str(tmp_path / 'bad.pdf'), True), 1)
    assert os.listdir(sheets.cache_root()) == []
    with pytest.raises(sheets.SheetError):
        sheets.sheet_key('../../etc', 1)


def test_the_comparison_shows_removed_orange_added_blue_and_the_same_grey(sheets, tmp_path):
    old = pdf(tmp_path / 'old.pdf', [(100, 600, 100, 100), (500, 600, 100, 100)])
    new = pdf(tmp_path / 'new.pdf', [(100, 600, 100, 100), (900, 600, 100, 100)])
    key = sheets.sheet_key('d' * 64, 1, 'e' * 64, 1)
    sheets.prepare(key, old, 1, new, 1)
    at = lambda x: pixel(sheets, key, 1, x / 1190, 1 - 650 / 842)  # noqa: E731
    assert at(150) == (120, 120, 120) and at(550) == (217, 95, 2) and at(950) == (31, 95, 191) and at(300) == (255, 255, 255)


def test_two_marked_points_line_up_a_shifted_and_resized_sheet(sheets, tmp_path):
    old = pdf(tmp_path / 'old.pdf', [(200, 200, 100, 100), (800, 500, 100, 100)])
    new = pdf(tmp_path / 'new.pdf', [(150, 120, 50, 50), (450, 270, 50, 50)])          # half the size, somewhere else
    spot = lambda x, y: [x / 1190, 1 - y / 842]  # noqa: E731
    fit = [spot(200, 200), spot(800, 500), spot(150, 120), spot(450, 270)]
    plain, lined = sheets.sheet_key('1' * 64, 1, '2' * 64, 1), sheets.sheet_key('1' * 64, 1, '2' * 64, 1, fit)
    assert plain != lined
    sheets.prepare(plain, old, 1, new, 1)
    sheets.prepare(lined, old, 1, new, 1, fit)
    middle = (250 / 1190, 1 - 250 / 842)
    assert pixel(sheets, plain, 1, *middle) == (217, 95, 2) and pixel(sheets, lined, 1, *middle) == (120, 120, 120)

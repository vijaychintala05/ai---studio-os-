"""The drawing viewer's arithmetic, run in node: which size and squares to load, zooming about a point, and laying a newer sheet over an older
one the same way the server does. Plus the page rules. Made-up numbers only."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
JS = (STATIC / 'siteviewer.js').read_text(encoding='utf-8')
HTML = (STATIC / 'index.html').read_text(encoding='utf-8')
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
LEVELS = [{'w': 750, 'h': 530}, {'w': 1500, 'h': 1060}, {'w': 3000, 'h': 2120}, {'w': 6000, 'h': 4240}]
FULL = LEVELS[-1]


def node(expr):
    pure = JS.split('// ------------------------------------------------------------------ pages: from the phone')[0].replace("'use strict';", '')
    out = subprocess.run(['node', '-e', pure + f'\nconsole.log(JSON.stringify({expr}));'], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_phone_loads_the_smallest_size_that_is_still_sharp():
    assert [node(f'svLevel({json.dumps(LEVELS)},{share},780)') for share in (1, 0.5, 0.2, 0.01)] == [0, 1, 3, 3]


def test_the_squares_cover_the_page_exactly_and_only_what_is_seen_is_asked_for():
    whole = node(f'svTiles({json.dumps(LEVELS[1])},{json.dumps(FULL)},512,{{x:0,y:0,w:6000,h:4240}})')
    assert len(whole) == 3 * 3 and max(t['x'] + t['w'] for t in whole) == 6000 and max(t['y'] + t['h'] for t in whole) == 4240
    part = node(f'svTiles({json.dumps(FULL)},{json.dumps(FULL)},512,{{x:600,y:600,w:300,h:300}})')
    assert [(t['col'], t['row']) for t in part] == [(1, 1)]


def test_zooming_keeps_the_point_under_the_fingers_and_stays_on_the_page():
    view = node(f'svZoom({{x:0,y:0,w:6000,h:4240}},2,{{x:3000,y:1000}},{json.dumps(FULL)},6000/4240)')
    assert view['w'] == 3000 and (3000 - view['x']) / view['w'] == 0.5
    out = node(f'svZoom({json.dumps(view)},0.01,{{x:0,y:0}},{json.dumps(FULL)},6000/4240)')
    assert out == pytest.approx({'x': 0, 'y': 0, 'w': 6000, 'h': 4240})
    corner = node(f'svHold({{x:9999,y:-50,w:600,h:424}},{json.dumps(FULL)})')
    assert corner == {'x': 5400, 'y': 0, 'w': 600, 'h': 424}


def test_marked_points_land_on_each_other():
    fit, a, b = [[0.2, 0.3], [0.8, 0.7], [0.1, 0.2], [0.5, 0.45]], {'w': 6000, 'h': 4240}, {'w': 5000, 'h': 3600}
    m = node(f'svLay({json.dumps(fit)},{json.dumps(a)},{json.dumps(b)})')
    for old, new in ((fit[0], fit[2]), (fit[1], fit[3])):
        x, y = new[0] * b['w'], new[1] * b['h']
        assert (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) == pytest.approx((old[0] * a['w'], old[1] * a['h']))
    assert node(f'svLay(null,{json.dumps(a)},{json.dumps(b)})')[0] == 1.2                 # without points the edges of the page are used


def test_the_page_rules():
    assert HTML.index('/static/sitework.js') < HTML.index('/static/siteviewer.js') < HTML.index('/static/offline.js')
    assert not re.search(r'\sstyle\s*=|\.style\.|onclick=|blob:|createObjectURL', JS) and 'eval(' not in JS
    assert 'Do not build from this' in JS                                                    # a replaced revision says so
    assert "from an older revision" in JS and 'svNextPin' in JS                              # older pins wait for a person

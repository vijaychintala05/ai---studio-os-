"""Drawing over a photo: shapes stay on the photo and small, words are escaped, a stray tap is not a mark. Run in node; made-up data."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
JS = (STATIC / 'sitemarkup.js').read_text(encoding='utf-8')
SW = (STATIC / 'sitework.js').read_text(encoding='utf-8')
HTML = (STATIC / 'index.html').read_text(encoding='utf-8')
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def node(expr):
    pure = JS.split('// ------------------------------------------------------------------ the photo, large')[0].replace("'use strict';", '')
    esc = "const esc = s => String(s).replace(/[&<>\"']/g, c => '&#' + c.charCodeAt(0) + ';');"
    out = subprocess.run(['node', '-e', esc + pure + f'\nconsole.log(JSON.stringify({expr}));'], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_mark_stays_on_the_photo_in_whole_numbers():
    assert node('[mkPoint(-5,10.6,750),mkPoint(1200,900,750)]') == [[0, 11], [1000, 750]]


def test_a_long_free_line_is_kept_short_and_keeps_its_ends():
    line = node('mkSimplify(Array.from({length:900},(_,i)=>[i,(i*7)%750]))')
    assert len(line) == 400 and line[:2] == [0, 0] and line[-2:] == [899, (899 * 7) % 750]
    assert node('mkSimplify([[0,0],[1,1],[2,2],[50,50]])') == [0, 0, 50, 50]


def test_a_stray_tap_is_not_a_mark():
    shapes = [{'t': 'arrow', 'p': [5, 5, 9, 9]}, {'t': 'box', 'p': [0, 0, 100, 100]}, {'t': 'line', 'p': [1, 1, 2, 2]}, {'t': 'text', 'p': [1, 1], 's': '  '}, {'t': 'text', 'p': [1, 1], 's': 'Gap'}]
    assert node(f'{json.dumps(shapes)}.map(mkUseful)') == [False, True, False, False, True]


def test_words_and_colours_cannot_carry_markup_into_the_page():
    html = node("mkOver({height:750,shapes:[{t:'text',c:'1\" onload=\"x',p:['\"><script>',5],s:'<img src=x onerror=alert(1)>'}]})")
    assert '<script' not in html and '<img' not in html and 'onload' not in html
    assert node('mkOver(null)') == '' == node('mkOver({height:750,shapes:[]})')


def test_the_marks_travel_with_a_photo_that_is_not_sent_yet():
    send = SW[SW.index('async function swSendPhoto'):SW.index('async function swFinish')]
    assert 'markup: photo.markup' in send
    assert HTML.index('/static/sitework.js') < HTML.index('/static/sitemarkup.js')
    assert not re.search(r'\sstyle\s*=|\.style\.|onclick=|toBlob|blob:', JS) and 'eval(' not in JS       # the photo is never redrawn

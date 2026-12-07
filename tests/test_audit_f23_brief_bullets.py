"""Phone audit F23: a brief line never shows two bullets. Fictional text only."""
import json
import subprocess
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'mywork.js'


def _render(lines):
    source = JS.read_text()
    start = source.index('function mwBriefCard(')
    end = source.index('\nfunction mwRow(', start)
    code = (
        "const esc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\"/g,'&quot;');\n"
        "const state = {mywork: {view: 'list'}};\n"
        + source[start:end]
        + f"\nconsole.log(JSON.stringify(mwBriefCard({{greeting: 'Hello', headline: 'Fictional', lines: {json.dumps(lines)}}}, {{compact: true}})));"
    )
    return json.loads(subprocess.run(['node', '-e', code], capture_output=True, text=True, check=True).stdout)


def test_a_bullet_in_the_text_is_not_shown_twice():
    html = _render([{'text': "• Today's site report is not in yet."}, {'text': '- Fictional second line'}])
    assert '•' not in html
    assert 'site report is not in yet.</span>' in html
    assert '<span> ' not in html and '<span>•' not in html
    assert '<span>Fictional second line</span>' in html


def test_plain_lines_are_unchanged():
    html = _render([{'text': 'Fictional plain line'}])
    assert '<span>Fictional plain line</span>' in html

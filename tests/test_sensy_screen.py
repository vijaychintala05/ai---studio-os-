"""The Ask Sensy screen's own rules, run with node. Fictional data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
CHAT = (STATIC / 'chat.js').read_text(encoding='utf-8')
BLOCKS = (STATIC / 'ui_blocks.js').read_text(encoding='utf-8')
PURE = CHAT.split('// --- pure chat ux helpers')[1].split('\n', 1)[1].split('// --- end pure chat ux helpers')[0]
DOM = """
class Element {
  constructor(tag) { this.tag = this.localName = tag; this.children = []; }
  append(value) { if (value !== '') this.children.push(value); }
  set textContent(value) { this.children = [value]; }
  toJSON() { return [this.className ? this.tag + '.' + this.className : this.tag, ...this.children]; }
}
globalThis.document = {createElement: tag => new Element(tag), createDocumentFragment: () => new Element('fragment')};
"""
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def node(source, expr):
    out = subprocess.run(['node', '-e', source + f'\nconsole.log(JSON.stringify({expr}));'], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def shown(text):
    return node(DOM + PURE, f'cxFormatReply({json.dumps(text)})')[1:]


def test_nested_lists_italics_code_and_quotes():
    assert shown('1. Tiles\n   - matte\n   - grey\n2. Paint') == [
        ['ol', ['li', 'Tiles', ['ul', ['li', 'matte'], ['li', 'grey']]], ['li', 'Paint']]]
    assert shown('- one\n\n- two') == [['ul', ['li', 'one'], ['li', 'two']]]
    assert shown('It is *late* by 5 * 3 * 2 days') == [['p', 'It is ', ['em', 'late'], ' by 5 * 3 * 2 days']]
    assert shown('```\n<b>x</b>\n- y\n```\ndone') == [['pre.cx-pre', ['code', '<b>x</b>\n- y']], ['p', 'done']]
    assert shown('> Client said yes') == [['blockquote', 'Client said yes']]


def test_links_and_markup_stay_plain_words():
    assert shown('[Pay here](https://example.com) <img src=x>') == [['p', '[Pay here](https://example.com) <img src=x>']]


@pytest.mark.parametrize('arriving, expected', [
    ('Total is **₹2,5', 'Total is **₹2,5**'),
    ('Total is **', 'Total is '),
    ('Two tasks\n| Task | Due |', 'Two tasks'),
    ('| Task | Due |\n| --- | --- |\n| Tiles | 2', '| Task | Due |\n| --- | --- |'),
    ('| Task | Due |\n| --- | --- |\n| Tiles | 2 Jan |', '| Task | Due |\n| --- | --- |\n| Tiles | 2 Jan |'),
    ('```\ncode', '```\ncode\n```'),
    ('Steps\n-', 'Steps\n'),
    ('All done.', 'All done.'),
])
def test_a_reply_still_arriving_shows_only_what_is_whole(arriving, expected):
    assert node(PURE, f'cxHalfWritten({json.dumps(arriving)})') == expected


def test_a_long_table_shows_eight_rows_and_figures_line_up():
    esc = 'const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");'
    block = {'title': 'Bills', 'columns': ['Supplier', 'Amount'], 'rows': [[f'<b>{i}</b>', f'₹{i},500'] for i in range(14)]}
    html = node(esc + BLOCKS, f'uiTable({json.dumps(block)})')
    assert html.count('data-more hidden') == 6 and 'Show all 14 rows' in html
    assert html.count('class="num"') == 15 and '<b>' not in html
    assert 'data-more' not in node(esc + BLOCKS, f'uiTable({json.dumps({**block, "rows": block["rows"][:10]})})')
    bar = {'title': 'Spent', 'max': 900000, 'bars': [{'label': 'Fictional House', 'value': 900000, 'text': '₹9,00,000'}]}
    assert '>₹9,00,000<' in node(esc + BLOCKS, f'uiBar({json.dumps(bar)})')

"""Section D, defect 41: an empty table result shows a sentence, not an empty table. Fictional data only."""
import os


def test_empty_markdown_table_becomes_a_sentence():
    js = open(os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static', 'chat.js'), encoding='utf-8').read()
    assert "if (!rows.length) { make('p', content).textContent = 'Nothing to show for this.'; continue; }" in js
    assert 'rows.forEach(r => addRow(body' in js

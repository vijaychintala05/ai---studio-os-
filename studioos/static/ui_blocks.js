// Tables and bar charts the chat shows. Built only from data the server has already checked (agent_blocks.py).
// Every value is escaped; no inline styles (the page's Content Security Policy forbids them).
const UI_TABLE_ROWS = 8;                  // the rest stay one tap away, so an answer is not a wall of rows
const UI_NUMBER = /^-?₹?-?[\d,]+(?:\.\d+)?%?$/;
function uiTable(block) {
  const number = block.columns.map((_, i) => {
    const values = block.rows.map(row => String(row[i] ?? '')).filter(v => v && v !== '—');
    return values.length > 0 && values.every(v => UI_NUMBER.test(v)) ? ' class="num"' : '';
  });
  const head = block.columns.map((c, i) => `<th scope="col"${number[i]}>${esc(c)}</th>`).join('');
  const more = block.rows.length > UI_TABLE_ROWS + 2;
  const body = block.rows.map((row, r) => `<tr${more && r >= UI_TABLE_ROWS ? ' data-more hidden' : ''}>${row.map((v, i) => `<td${number[i] || ''}>${esc(v)}</td>`).join('')}</tr>`).join('');
  const label = `Show all ${block.rows.length} rows`;
  const button = more ? `<button type="button" class="cx-link cx-table-more" data-action="cx-table-more" aria-expanded="false" data-label="${label}">${label}</button>` : '';
  const note = block.truncated ? '<p class="cx-block-note">Showing the first rows only.</p>' : '';
  return `<div class="cx-block cx-block-table"><div class="cx-block-title">${esc(block.title)}</div>`
    + `<div class="cx-block-scroll" tabindex="0" role="region" aria-label="${esc(block.title)}"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>${button}${note}</div>`;
}
function uiBar(block) {
  const max = Number(block.max) || 1;
  const rows = block.bars.map(b => `<li><span class="cx-block-label">${esc(b.label)}</span>`
    + `<meter min="0" max="${max}" value="${Math.abs(Number(b.value)) || 0}" aria-hidden="true"></meter>`
    + `<span class="cx-block-value">${esc(b.text ?? b.value)}</span></li>`).join('');
  return `<div class="cx-block cx-block-bar"><div class="cx-block-title">${esc(block.title)}</div><ul>${rows}</ul></div>`;
}
function cxBlocks(blocks) {
  return (blocks || []).map(b => b.kind === 'table' ? uiTable(b) : b.kind === 'bar' ? uiBar(b) : '').join('');
}

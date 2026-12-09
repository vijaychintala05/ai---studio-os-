// Tables and bar charts the chat shows. Built only from data the server has already checked (agent_blocks.py).
// Every value is escaped; no inline styles (the page's Content Security Policy forbids them).
function uiTable(block) {
  const head = block.columns.map(c => `<th scope="col">${esc(c)}</th>`).join('');
  const body = block.rows.map(row => `<tr>${row.map(v => `<td>${esc(v)}</td>`).join('')}</tr>`).join('');
  const note = block.truncated ? '<p class="cx-block-note">Showing the first rows only.</p>' : '';
  return `<div class="cx-block cx-block-table"><div class="cx-block-title">${esc(block.title)}</div>`
    + `<div class="cx-block-scroll"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>${note}</div>`;
}
function uiBar(block) {
  const max = Number(block.max) || 1;
  const rows = block.bars.map(b => `<li><span class="cx-block-label">${esc(b.label)}</span>`
    + `<meter min="0" max="${max}" value="${Math.abs(Number(b.value)) || 0}" aria-hidden="true"></meter>`
    + `<span class="cx-block-value">${esc(b.value)}</span></li>`).join('');
  return `<div class="cx-block cx-block-bar"><div class="cx-block-title">${esc(block.title)}</div><ul>${rows}</ul></div>`;
}
function cxBlocks(blocks) {
  return (blocks || []).map(b => b.kind === 'table' ? uiTable(b) : b.kind === 'bar' ? uiBar(b) : '').join('');
}

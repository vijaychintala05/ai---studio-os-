from tests.gk_harness import needs_node, run


@needs_node
def test_report_actions_only_use_the_current_successful_period():
    run(['reports.js'], r"""
(async () => {
  const controls = {
    rpFrom: {value: '2026-12-01', validity: {valid: true}},
    rpTo: {value: '2026-12-15', validity: {valid: true}},
  };
  $ = id => controls[id];
  Object.assign(state.rp, {entityId: 1, tab: 'tb'});
  const address = date => '/api/books/reports/trial-balance?entity_id=1&date_from=' + date + '&date_to=2026-12-15';
  replies[address('2026-12-01')] = {rows: []};
  await rpApplyDates();
  assert.match(rpExportLink('tb'), /date_from=2026-12-01/);

  controls.rpFrom.value = '2026-12-20';
  await rpApplyDates();
  await rpApplyDates(true);
  assert.match(rpBodyHtml(), /From date must be on or before To date/);
  assert.match(rpExportLink('tb'), /disabled/);
  assert.equal(calls.filter(c => c[0] === 'notify').length, 0);

  controls.rpFrom.value = '2026-12-02';
  const failed = rpApplyDates();
  assert.match(rpExportLink('tb'), /disabled/);
  await failed;
  assert.match(rpExportLink('tb'), /disabled/);

  replies[address('2026-12-02')] = {rows: []};
  await rpApplyDates(true);
  assert.match(rpExportLink('tb'), /date_from=2026-12-02/);
  assert.doesNotMatch(rpBodyHtml(), /From date must/);
  console.log(JSON.stringify(true));
})();
""")

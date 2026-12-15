/* Fictional create/edit fixtures for the task panel and its approval payload. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const people = [
  {display_name: 'Aster Vale', username: 'aster.one', role: 'architect'},
  {display_name: 'Aster Vale', username: 'aster.two', role: 'architect'},
  {display_name: 'Mica Fern', username: 'mica', role: 'manager'},
];
const ctx = vm.createContext({
  taskPriorities: () => ['Low', 'Medium', 'High', 'Critical'],   // app.js serves the server's TASK_PRIORITIES
  people, assert, esc: String, $: () => null, document: {addEventListener() {}},
  state: {projects: [{id: 7, name: 'Fictional Atrium'}], user: {role: 'admin'}},
});
require('./format_loader.cjs')(ctx);
vm.runInContext(fs.readFileSync(require.resolve('../studioos/static/taskpanel.js'), 'utf8'), ctx);
vm.runInContext(`
  tpState.options = {people, project_context: {members: people}};
  tpResetDraft({prefill: {title: 'Fictional drawing'}});
  const html = tpRenderPanel();
  for (const p of people.slice(0, 2)) {
    assert.ok(html.includes('value="' + p.username + '" label="' + p.display_name + ' · Architect · ' + p.username + '"'));
    tpState.draft.assignee = p.username;
    assert.equal(tpBuildPayload().assignee, p.username);
  }
  tpState.draft.assignee = '  ASTER VALE ';
  assert.throws(() => tpBuildPayload(), /username/i);
  tpState.options.project_context.members = [people[2]];
  assert.match(tpRenderPanel(), /<option value="Mica Fern"/);
  assert.doesNotMatch(tpRenderPanel(), /value="aster.one"/);
  tpState.draft.assignee = 'Mica Fern';
  assert.equal(tpBuildPayload().assignee, 'Mica Fern');
  tpState.options.project_context.members = people;
  tpState.editTaskId = 9;
  for (const owner of ['Aster Vale', 'Former owner', 'aster.two']) {
    tpResetDraft({prefill: {title: 'Existing drawing', assignee: owner}});
    assert.equal(tpBuildPayload().assignee, owner);
    const box = tpRenderPanel().match(/<input[^>]*data-tp-field="assignee"[^>]*>/)[0];   // attribute order belongs to the shared field row
    assert.ok(box.includes('value="' + owner + '"'), box);
    tpState.draft.assignee = 'aster.one';
    assert.equal(tpBuildPayload().assignee, 'aster.one');
  }
  const crossed = [
    {display_name: 'Fictional Casey', username: 'casey.primary'},
    {display_name: 'casey.primary', username: 'casey.secondary'},
  ];
  tpState.options = {people: crossed, project_context: {members: crossed}};
  const picker = () => tpRenderPanel().split('<datalist id="tpPeopleList">')[1].split('</datalist>')[0];
  for (const value of ['Fictional Casey', 'casey.secondary']) {
    assert.ok(picker().includes('<option value="' + value + '"'));
    tpState.draft.assignee = value;
    assert.equal(tpBuildPayload().assignee, value);
  }
  assert.doesNotMatch(picker(), /value="casey.primary"/);
  crossed.push({display_name: 'Fictional Casey', username: 'casey.third'});
  assert.doesNotMatch(picker(), /value="(?:Fictional Casey|casey.primary)"/);
  assert.match(tpRenderPanel(), /Cannot select Fictional Casey [(]casey.primary[)]/);
  for (const value of ['Fictional Casey', 'casey.primary']) {
    tpState.draft.assignee = value;
    assert.throws(() => tpBuildPayload(), /matches this owner/);
  }
`, ctx);

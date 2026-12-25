'use strict';
// For node tests that run a page script in a vm context with their own stubs: load the real format.js first
// (paiseText, roleIn, addDaysIso) and give state the role lists the server sends at sign-in (from studioos/roles.py).
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { spawnSync } = require('node:child_process');

const root = path.join(__dirname, '..');
const lists = JSON.parse(spawnSync('python', ['-c',
  'import json; from studioos.roles import role_lists; print(json.dumps(role_lists()))'], { cwd: root, encoding: 'utf8' }).stdout);

const facts = JSON.parse(spawnSync('python', ['-c',
  'import json; from studioos.form_fields import PRIORITIES, PROJECT_TYPES; print(json.dumps({"project_types": list(PROJECT_TYPES), "priorities": list(PRIORITIES)}))'],
  { cwd: root, encoding: 'utf8' }).stdout);

// The real filter bar parts (uikit.js), without its page listeners, and an empty icon unless the test has its own.
const uikit = fs.readFileSync(path.join(root, 'studioos/static/uikit.js'), 'utf8');
const bar = uikit.slice(uikit.indexOf('const UI_BAR_OPEN'), uikit.indexOf('function uiFilterSet'));

module.exports = function loadFormat(ctx) {
  vm.runInContext("if (typeof icon === 'undefined') globalThis.icon = () => '';", ctx);
  vm.runInContext(`Object.assign(globalThis, (() => { ${bar}; return {uiFilterField, uiFilterMenu, uiFilterChips}; })());`, ctx);
  vm.runInContext(fs.readFileSync(path.join(root, 'studioos/static/format.js'), 'utf8'), ctx);
  const inr = fs.readFileSync(path.join(root, 'studioos/static/app.js'), 'utf8').match(/^function inr\(n\)\{.*$/m)[0];
  vm.runInContext(`if (typeof inr === 'undefined') var inr = ${inr.replace('function inr', 'function')}\n;`, ctx);   // the real rupee formatter
  vm.runInContext(fs.readFileSync(path.join(root, 'studioos/static/fields.js'), 'utf8'), ctx);   // fieldRow, fieldControl, peopleChoices
  vm.runInContext(`if (typeof studioProjectTypes === 'undefined') var studioProjectTypes = () => ${JSON.stringify(facts.project_types)};
if (typeof taskPriorities === 'undefined') var taskPriorities = () => ${JSON.stringify(facts.priorities)};`, ctx);   // app.js serves these from the server's lists
  vm.runInContext('if (typeof state !== "undefined" && state && !state.roles) state.roles = ' + JSON.stringify(lists) + ';', ctx);
};
module.exports.lists = lists;

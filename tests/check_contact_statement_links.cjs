const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

// The Contacts page: each kind of contact links to its own statement.
const context = vm.createContext({state: {}, esc: String, pill: String, paiseText: String});
vm.runInContext(fs.readFileSync(require.resolve('../studioos/static/moneylists.js'), 'utf8').split('\nconst mlKind')[0], context);
for (const [kind, routes] of [
  ['client', ['/api/sales/clients/42/statement.pdf']],
  ['vendor', ['/api/books/parties/42/statement.pdf']],
  ['both', ['/api/books/parties/42/statement.pdf', '/api/sales/clients/42/statement.pdf']],
]) {
  context.row = {id: 42, kind, name: 'Fictional Studio'};
  const html = vm.runInContext("ML_LISTS.contacts.columns.find(c => c.key === 'statement').html(row)", context);
  assert.deepEqual([...html.matchAll(/href="([^"]+)"/g)].map(match => match[1]), routes);
}

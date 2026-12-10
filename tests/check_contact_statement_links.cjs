const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const context = vm.createContext({render() {}, document: {addEventListener() {}}, esc: String, pill: String});
vm.runInContext(fs.readFileSync(require.resolve('../studioos/static/sense_ux.js'), 'utf8'), context);
// A dual-role contact appears in both lists with the same party ID.
vm.runInContext(`
  SENSE_CONTACTS.clients = [{id: 42, name: 'Fictional Studio'}];
  SENSE_CONTACTS.vendors = [{id: 42, name: 'Fictional Studio'}];
`, context);
for (const [kind, route, label] of [
  ['client', '/api/sales/clients/42/statement.pdf', 'Client statement PDF'],
  ['vendor', '/api/books/parties/42/statement.pdf', 'Supplier statement PDF'],
]) {
  context.filter = kind;
  const html = vm.runInContext('SENSE_CONTACTS.filter = filter; senseContactsBodyHtml()', context);
  const links = [...html.matchAll(/href="([^"]+)"[^>]*>([^<]+)<\/a>/g)];
  assert.deepEqual(links.map(match => match.slice(1)), [[route, label]]);
}

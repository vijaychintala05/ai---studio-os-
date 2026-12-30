"""A failed mutation response is not proof that the save failed."""
import json
from pathlib import Path
import subprocess

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def test_network_error_distinguishes_mutations_from_reads_and_auth():
    source = (STATIC / 'app.js').read_text()
    api = source[source.index('async function api(path'):source.index('\nconst VIEW_DATA')]
    code = api + r"""
globalThis.state = {session: 1};
globalThis.csrf = () => '';
const failure = new TypeError('Failed to fetch');
globalThis.fetch = () => Promise.reject(failure);
const attempts = [
  ['/api/sales/receipts', 'POST'], ['/api/projects/1', 'PUT'],
  ['/api/projects/1', 'DELETE'], ['/api/projects', 'GET'],
  ['/api/projects', 'HEAD'], ['/api/auth/login', 'POST']
];
(async () => {
  const errors = [];
  for (const [path, method] of attempts) {
    try { await api(path, {method}); } catch (e) {
      errors.push({message:e.message, type:e instanceof TypeError, sameCause:e.cause===failure});
    }
  }
  console.log(JSON.stringify(errors));
})();
"""
    errors = json.loads(subprocess.run(['node', '-e', code], check=True,
                                       capture_output=True, text=True).stdout)
    assert len(errors) == 6
    assert all(e['type'] and e['sameCause'] for e in errors)
    for error in errors[:3]:
        assert 'may already be saved' in error['message']
        assert 'refresh' in error['message']
    for error in errors[3:]:
        assert error['message'] == 'Check your connection and try again.'

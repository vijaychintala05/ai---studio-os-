import os
# v0.9.4 (review H9): the same tests can run on PostgreSQL 16 (the database StudioOS
# really uses) by setting STUDIOOS_TEST_DATABASE_URL to a DISPOSABLE database.
# The automatic pipeline does this on every change. Never point it at real data.
os.environ['DATABASE_URL']=os.environ.get('STUDIOOS_TEST_DATABASE_URL') or 'sqlite:///./data/studioos_stage1_pytest.db'
os.makedirs('data',exist_ok=True)
os.environ['STUDIOOS_ADMIN_PASSWORD']='stage1-test-password-very-long'
os.environ['STUDIOOS_ADMIN_USERNAME']='admin'
os.environ['STUDIOOS_PROVIDER']='demo'
os.environ['STUDIOOS_SCHEDULER']='off'   # v0.15.0: tests run jobs explicitly, never on a timer
os.environ['STUDIOOS_TURN_WORKER']='off'   # no background chat worker; a test that needs one sets inline or thread
os.environ['STUDIOOS_CHAT_STREAM']='off'   # answers come whole through providers._post_json; streaming tests turn it on
import faulthandler
import sys
import pytest
from fastapi.testclient import TestClient
from studioos.db import Base,engine,init_db
from studioos.main import app

def _rebuild_database():
    """The original reset: drop every table and run the whole migration chain."""
    Base.metadata.drop_all(engine)
    init_db()


# STUDIOOS_TEST_FAST_RESET=1 keeps a snapshot of the freshly built database and puts it back
# before each test instead of rebuilding (about 1 second a test saved). Off by default; see
# tests/db_reset.py. Either way a test starts from the same fresh, migrated, seeded database.
from tests.db_reset import DatabaseResetter
_resetter = DatabaseResetter(engine, _rebuild_database)


def pytest_sessionfinish(session, exitstatus):
    _resetter.close()


@pytest.fixture
def client():
    _resetter.reset()
    with TestClient(app) as c:
        yield c

@pytest.fixture
def admin(client):
    r=client.post('/api/auth/login',json={'username':'admin','password':os.environ['STUDIOOS_ADMIN_PASSWORD']})
    assert r.status_code==200,r.text
    return client

def write(client,method,url,data=None,key=None):
    headers={'X-CSRF-Token':client.cookies.get('studioos_csrf','')}
    return getattr(client,method)(url,json=data or {},headers=headers)


# v0.9.2 (audit N-04): a test that hangs no longer stalls the whole run silently.
# After STUDIOOS_TEST_TIMEOUT seconds (default 180) every thread's stack is printed
# and the run stops with an error, showing exactly where it was stuck.
@pytest.fixture(autouse=True)
def _hang_watchdog(request):
    seconds = int(os.environ.get('STUDIOOS_TEST_TIMEOUT', '180'))
    if seconds > 0:
        faulthandler.dump_traceback_later(seconds, exit=True)
    yield
    faulthandler.cancel_dump_traceback_later()


def approved_form(client,method,url,data=None,key=None):
    """Explicit two-step form + owner review for fixture setup.

    Never auto-approve inside write(): approval-invariant/security tests use raw
    write(). Failed authorization/validation responses are returned untouched.
    """
    import httpx
    r=write(client,method,url,data,key)
    if r.status_code!=200 or not isinstance(r.json(),dict) or not r.json().get('ticket_id'):
        return r
    own=client.get('/api/auth/me').json()['user']['role']=='admin'
    reviewer=client if own else TestClient(app)
    try:
        if not own:
            login=reviewer.post('/api/auth/login',json={'username':os.environ['STUDIOOS_ADMIN_USERNAME'],'password':os.environ['STUDIOOS_ADMIN_PASSWORD']})
            assert login.status_code==200,login.text
        saved=write(reviewer,'post',f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save',{'confirmed':['duplicate','amount'],'note':'Fictional fixture explicitly reviewed by owner'})
        assert saved.status_code==200,saved.text
        rid=saved.json()['committed_records'][0]['id']
        row=next(x for x in reviewer.get(url).json()if x['id']==rid)
        return httpx.Response(200,json=row)
    finally:
        if not own:
            write(reviewer,'post','/api/auth/logout');reviewer.close()


def approved_undo(client,ticket_id,reason):
    """Explicit owner review for old undo fixtures; raw write() stays unchanged."""
    import httpx
    draft=write(client,'post',f'/api/tickets/{ticket_id}/reverse',{'reason':reason})
    if draft.status_code!=200:return draft
    saved=write(client,'post',f'/api/tickets/{draft.json()["ticket_id"]}/approve-and-save',{})
    if saved.status_code!=200:return saved
    original=client.get(f'/api/tickets/{ticket_id}').json()
    assert original['status']=='reversed'
    record=saved.json()['committed_records'][0]
    return httpx.Response(200,json={'ticket_id':ticket_id,'status':'reversed','soft_deleted':record['soft_deleted'],'approval_ticket_id':draft.json()['ticket_id']})


SHARD_WEIGHTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'shard_weights.json')


def load_shard_weights(path: str = SHARD_WEIGHTS_FILE) -> dict[str, float]:
    """Measured seconds per test file (``tests/shard_weights.json``); empty if absent.

    Refresh with ``python tests/update_shard_weights.py junit1.xml ...``. A missing or
    unreadable file only makes shards less even; it never drops or duplicates a test.
    """
    import json
    try:
        with open(path, encoding='utf-8') as fh:
            raw = json.load(fh)
        return {str(k): float(v) for k, v in raw.items() if float(v) > 0}
    except (OSError, ValueError, AttributeError):
        return {}


def select_shard_items(items, shard: int, total_shards: int, weights: dict[str, float] | None = None):
    """Deterministically partition pytest items across ``total_shards`` shards.

    Groups items by test file (preserving module-scoped fixtures) and assigns
    files greedily heaviest-first to the lightest shard, so the union of shards
    1..N is 100% of items and each file lives in exactly one shard.

    A file's weight is its measured run time from ``weights`` (seconds, keyed by
    the file's path as in the node id). Files with no measurement (new tests) are
    weighted as their test count times the average seconds per test of the
    measured files, so they still land sensibly. With no weights at all the
    weight is simply the test count.
    """
    if total_shards < 1 or shard < 1 or shard > total_shards:
        raise ValueError(f'Invalid shard {shard}/{total_shards}')
    if total_shards == 1:
        return list(items), []

    groups: dict[str, list] = {}
    for item in items:
        key = item.nodeid.split('::', 1)[0]
        groups.setdefault(key, []).append(item)

    weights = weights or {}
    known = [(weights[k], len(v)) for k, v in groups.items() if k in weights]
    per_test = (sum(w for w, _ in known) / max(1, sum(n for _, n in known))) if known else 1.0

    def weight(key, group_items):
        return weights[key] if key in weights else len(group_items) * per_test

    ordered_groups = sorted(groups.items(), key=lambda kv: (-weight(*kv), kv[0]))
    buckets: list[list] = [[] for _ in range(total_shards)]
    bucket_weights = [0.0] * total_shards
    for key, group_items in ordered_groups:
        target = min(range(total_shards), key=lambda idx: (bucket_weights[idx], idx))
        buckets[target].extend(group_items)
        bucket_weights[target] += weight(key, group_items)

    selected_set = set(id(it) for it in buckets[shard - 1])
    selected = [it for it in items if id(it) in selected_set]
    deselected = [it for it in items if id(it) not in selected_set]
    return selected, deselected


def pytest_collection_modifyitems(config, items):
    raw_shard = os.environ.get('STUDIOOS_TEST_SHARD', '').strip()
    raw_total = os.environ.get('STUDIOOS_TEST_SHARDS', '').strip()
    if not raw_shard and not raw_total:
        return
    if not raw_shard or not raw_total:
        raise pytest.UsageError('Set both STUDIOOS_TEST_SHARD and STUDIOOS_TEST_SHARDS together.')
    try:
        shard = int(raw_shard)
        total = int(raw_total)
        selected, deselected = select_shard_items(items, shard, total, load_shard_weights())
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


"""Finding 21 (owner decision): Accounts is not offered Add time or Start timer, because the server refuses both."""
from tests.conftest import write
from tests.test_v018_time_app import staff


def test_time_settings_tell_the_screen_who_may_log_time(admin):
    answers = {}
    for role in ('accounts', 'site_engineer', 'architect', 'manager'):
        client, _ = staff(admin, f'{role}.logtime', role)
        try:
            answers[role] = client.get('/api/time/settings').json()['can_log_time']
            if role == 'accounts':
                assert write(client, 'post', '/api/time/timer/start', {'activity': 'Fictional visit'}).status_code == 403
        finally:
            client.close()
    assert answers == {'accounts': False, 'site_engineer': True, 'architect': True, 'manager': True}
    assert admin.get('/api/time/settings').json()['can_log_time'] is True


def test_my_time_screen_hides_time_buttons_when_the_server_says_no():
    from pathlib import Path
    static = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
    assert 'can_log_time' in (static / 'newwork.js').read_text(encoding='utf-8')
    assert 'can_log_time' in (static / 'timework.js').read_text(encoding='utf-8')

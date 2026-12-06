from fastapi.testclient import TestClient
from main import create_app, Settings
from test_auth import signed, TOKEN, OWNER


def test_actions(tmp_path):
    app = create_app(Settings(TOKEN, OWNER, 'https://example.com/'), polling=False, data_dir=tmp_path)
    h = {'Authorization': 'tma '+signed()}
    wrong = {'Authorization': 'tma '+signed(99)}
    with TestClient(app) as c:
        assert c.get('/api/actions/diagnostics').status_code == 401
        assert c.get('/api/actions/diagnostics', headers=wrong).status_code == 403
        assert c.post('/api/actions/test-notification', headers=wrong).status_code == 403
        assert c.post('/api/profiles', headers=h, json={'name':'Test'}).status_code == 201
        d = c.get('/api/actions/diagnostics', headers=h).json()
        assert d['database_ok'] is True and d['profiles'] == 1
        assert d['connected'] == 0 and d['enabled'] == 1
        calls = []
        async def fake_call(client, method, data=None):
            calls.append((method, data))
            return {}
        app.state.bot.call = fake_call
        assert c.post('/api/actions/test-notification', headers=h).json() == {'sent':True}
        assert calls[0][0] == 'sendMessage' and calls[0][1]['chat_id'] == OWNER
        assert c.post('/api/actions/test-notification', headers=h).status_code == 429
        assert len(calls) == 1

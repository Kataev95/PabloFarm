from fastapi.testclient import TestClient
from main import Settings, create_app
from test_auth import signed, TOKEN, OWNER


def test_optional_accounts(tmp_path, monkeypatch):
    for key in ('TG_API_ID','TG_API_HASH','SESSION_KEY'):
        monkeypatch.delenv(key,raising=False)
    with TestClient(create_app(Settings(TOKEN,OWNER,'https://example.com/'),polling=False,data_dir=tmp_path)) as c:
        h={'Authorization':'tma '+signed()}
        wrong={'Authorization':'tma '+signed(99)}
        assert c.get('/api/real-accounts').status_code==401
        assert c.get('/api/real-accounts',headers=wrong).status_code==403
        assert c.get('/api/real-accounts',headers=h).json()=={'configured':False,'accounts':[]}
        assert c.post('/api/real-accounts/check',headers=h).status_code==503
        assert c.get('/api/real-accounts/1/dialogs',headers=wrong).status_code==403
        assert c.post('/api/real-accounts/1/dialogs/2/messages',headers=wrong,json={'text':'test'}).status_code==403
        assert c.delete('/api/real-accounts/1',headers=wrong).status_code==403

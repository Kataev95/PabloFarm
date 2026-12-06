from fastapi.testclient import TestClient
from main import create_app, Settings
from test_auth import signed, TOKEN, OWNER


def test_profiles(tmp_path):
    cfg = Settings(TOKEN, OWNER, 'https://example.com/')
    h = {'Authorization': 'tma '+signed()}
    wrong = {'Authorization': 'tma '+signed(99)}
    body = {'name': 'Personal', 'username': '@Example', 'enabled': True}
    with TestClient(create_app(cfg, polling=False, data_dir=tmp_path)) as c:
        assert c.get('/api/profiles').status_code == 401
        assert c.post('/api/profiles', json=body, headers=wrong).status_code == 403
        assert c.get('/api/events', headers=wrong).status_code == 403
        r = c.post('/api/profiles', json=body, headers=h)
        assert r.status_code == 201
        p = r.json()
        assert p['connection'] == 'not_connected'
        assert p['username'] == 'Example'
        assert c.post('/api/profiles', json=body, headers=h).status_code == 409
        assert c.post('/api/profiles', json={**body, 'name':' '}, headers=h).status_code == 422
        assert c.get('/api/dashboard', headers=h).json()['accounts'] == 1
        path = '/api/profiles/'+str(p['id'])
        assert c.put(path, json={**body, 'enabled':False}, headers=h).json()['enabled'] is False
    with TestClient(create_app(cfg, polling=False, data_dir=tmp_path)) as c:
        assert c.get('/api/profiles',headers=h).json()[0]['enabled'] is False
        assert c.delete(path,headers=wrong).status_code == 403
        assert c.delete(path,headers=h).status_code == 204
        assert c.get('/api/profiles',headers=h).json() == []
        assert [x['action'] for x in c.get('/api/events',headers=h).json()] == ['deleted','updated','created']


def test_catalog_migration(tmp_path):
    import sqlite3
    from profiles import Store, ProfileInput
    path = tmp_path / 'old.sqlite3'
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE profiles(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, username TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        c.execute("INSERT INTO profiles(name) VALUES('Old')")
    store = Store(path)
    old = store.list()[0]
    assert old['name'] == 'Old' and old['category'] == ''
    updated = store.save(ProfileInput(name='Old', telegram_id='9007199254740993', category='Работа', notes='Test', avatar_color='blue'), old['id'])
    assert updated['telegram_id'] == '9007199254740993'
    assert Store(path).list()[0]['avatar_color'] == 'blue'
    assert Store(path).list()[0]['category'] == 'Работа'


def test_extended_api(tmp_path):
    h = {'Authorization': 'tma '+signed()}
    with TestClient(create_app(Settings(TOKEN, OWNER, 'https://example.com/'), polling=False, data_dir=tmp_path)) as c:
        body = {'name':'Test', 'telegram_id':'123456789', 'category':'Personal', 'avatar_color':'rose', 'notes':'Note'}
        assert c.post('/api/profiles', json=body, headers=h).status_code == 201
        assert c.post('/api/profiles', json=body, headers=h).status_code == 409
        assert c.post('/api/profiles', json={**body, 'telegram_id':'abc'}, headers=h).status_code == 422
        assert c.get('/api/profiles', headers=h).json()[0]['notes'] == 'Note'

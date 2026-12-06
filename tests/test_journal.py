from fastapi.testclient import TestClient
from main import create_app, Settings
from test_auth import signed, TOKEN, OWNER


def test_journal(tmp_path):
    app = create_app(Settings(TOKEN, OWNER, 'https://example.com/'), polling=False, data_dir=tmp_path)
    h = {'Authorization': 'tma '+signed()}
    wrong = {'Authorization': 'tma '+signed(99)}
    with TestClient(app) as c:
        assert c.get('/api/journal').status_code == 401
        assert c.get('/api/journal', headers=wrong).status_code == 403
        assert c.get('/api/journal', headers=h).json()['stats']['total'] == 0
        with app.state.store.db() as db:
            db.execute("INSERT INTO events(action,profile_id,profile_name,created_at) VALUES('created',1,'Test','2026-01-01 10:00:00')")
            db.execute("INSERT INTO maintenance_runs(created_at,status,detail,notification) VALUES('2026-01-01T11:00:00+01:00','ok','SQLite OK','not_needed')")
            db.execute("INSERT INTO channel_posts(chat_id,message_id,title,created_at,notification) VALUES('-100123',3,'Channel','2026-01-02T10:00:00+00:00','failed')")
            db.execute("INSERT INTO scheduled_runs(task_id,at,status,detail) VALUES(5,1767348000,'unknown','Unconfirmed')")
        r = c.get('/api/journal', headers=h)
        assert r.status_code == 200 and 'no-store' in r.headers['Cache-Control']
        data = r.json()
        assert data['stats'] == {'total':4,'success':1,'error':1,'unknown':1,'cancelled':0,'info':1}
        assert {i['source'] for i in data['events']} == {'profiles','maintenance','channels','scheduler'}
        assert data['events'] == sorted(data['events'], key=lambda i:(i['at'],i['id']), reverse=True)
        assert all(i['at'].endswith('+00:00') for i in data['events'])

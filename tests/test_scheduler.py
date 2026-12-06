import asyncio
import time
from fastapi.testclient import TestClient
from main import create_app, Settings
from test_auth import signed, TOKEN, OWNER


def test_reminders(tmp_path):
    cfg = Settings(TOKEN, OWNER, 'https://example.com/')
    h = {'Authorization': 'tma '+signed()}
    wrong = {'Authorization': 'tma '+signed(99)}
    app = create_app(cfg, polling=False, data_dir=tmp_path)
    due = int(time.time())+600
    body = {'kind':'reminder','text':'Test','due_at':due,'repeat':'daily'}
    calls = []
    async def fake_call(client, method, data=None):
        calls.append((method,data))
        return {'message_id':123}
    with TestClient(app) as c:
        app.state.bot.call = fake_call
        assert c.get('/api/scheduler').status_code == 401
        assert c.post('/api/scheduler',headers=wrong,json=body).status_code == 403
        assert c.post('/api/scheduler',headers=h,json={**body,'due_at':1}).status_code == 422
        r = c.post('/api/scheduler',headers=h,json=body)
        assert r.status_code == 200
        assert asyncio.run(app.state.scheduler.tick(now=due-1)) is False
        assert asyncio.run(app.state.scheduler.tick(now=due)) is True
        assert calls[0][1]['chat_id'] == OWNER
        assert asyncio.run(app.state.scheduler.tick(now=due)) is False
        d = c.get('/api/scheduler',headers=h).json()
        assert d['tasks'][0]['due_at'] == due+86400
        assert d['runs'][0]['status'] == 'done'
        task_id = d['tasks'][0]['id']
        assert c.delete('/api/scheduler/'+str(task_id),headers=h).status_code == 200
    with TestClient(create_app(cfg,polling=False,data_dir=tmp_path)) as c:
        assert c.get('/api/scheduler',headers=h).json()['tasks'][0]['status'] == 'cancelled'


def test_unregistered_publication(tmp_path):
    app = create_app(Settings(TOKEN, OWNER, 'https://example.com/'), polling=False, data_dir=tmp_path)
    with TestClient(app) as c:
        body = {'kind':'publication','text':'Test','due_at':int(time.time())+600,'chat_id':'-1001234567890'}
        assert c.post('/api/scheduler',headers={'Authorization':'tma '+signed()},json=body).status_code == 422

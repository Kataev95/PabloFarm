import asyncio
import time
from fastapi.testclient import TestClient
from main import create_app, Settings
from test_auth import signed, TOKEN, OWNER


def test_maintenance(tmp_path):
    cfg = Settings(TOKEN, OWNER, 'https://example.com/')
    h = {'Authorization': 'tma '+signed()}
    wrong = {'Authorization': 'tma '+signed(99)}
    app = create_app(cfg, polling=False, data_dir=tmp_path)
    with TestClient(app) as c:
        assert c.get('/api/maintenance').status_code == 401
        assert c.put('/api/maintenance', json={}, headers=wrong).status_code == 403
        assert c.get('/api/maintenance', headers=h).json()['config']['enabled'] is False
        assert c.put('/api/maintenance', json={'interval_minutes':1}, headers=h).status_code == 422
        r = c.put('/api/maintenance', json={'enabled':True,'interval_minutes':5,'notify_errors':False}, headers=h)
        assert r.status_code == 200
        service = app.state.maintenance
        assert asyncio.run(service.tick(now=time.time())) is False
        assert asyncio.run(service.tick(now=r.json()['next_run']+1)) is True
        assert c.get('/api/maintenance',headers=h).json()['history'][0]['status'] == 'error'
        c.put('/api/maintenance',json={'enabled':False},headers=h)
        assert asyncio.run(service.tick(now=time.time()+3600)) is False
    with TestClient(create_app(cfg,polling=False,data_dir=tmp_path)) as c:
        data = c.get('/api/maintenance',headers=h).json()
        assert data['config']['enabled'] is False
        assert len(data['history']) == 1

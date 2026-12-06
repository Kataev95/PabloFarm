import hashlib
import hmac
import sqlite3
import time
from urllib.parse import parse_qsl, urlencode

import pytest
from fastapi.testclient import TestClient
from auth import verify_init_data
from backup import backup
from main import create_app, Settings
from test_auth import signed, TOKEN, OWNER


def test_strict_auth():
    with pytest.raises(ValueError):
        verify_init_data(signed().split('&hash=')[0]+'&hash=%C3%A9', TOKEN, OWNER)
    fields = dict(parse_qsl(signed()))
    fields.pop('hash')
    fields['query_id'] = 'bad\nfield=value'
    key = hmac.new(b'WebAppData', TOKEN.encode(), hashlib.sha256).digest()
    fields['hash'] = hmac.new(key, '\n'.join(f'{k}={v}' for k,v in sorted(fields.items())).encode(), hashlib.sha256).hexdigest()
    with pytest.raises(ValueError):
        verify_init_data(urlencode(fields), TOKEN, OWNER)


def test_api_protection(tmp_path):
    app = create_app(Settings(TOKEN, OWNER, 'https://example.com/'), polling=False, data_dir=tmp_path)
    valid = {'Authorization': 'tma '+signed()}
    wrong = {'Authorization': 'tma '+signed(99)}
    with TestClient(app) as c:
        for path in ('dashboard','profiles','events','actions/diagnostics','maintenance','channels','scheduler','journal'):
            for headers, expected in (({},401),(wrong,403),(valid,200)):
                r = c.get('/api/'+path, headers=headers)
                assert r.status_code == expected
                assert r.headers['Cache-Control'] == 'no-store'
                assert r.headers['X-Content-Type-Options'] == 'nosniff'
        for method,path in [('POST','profiles'),('PUT','profiles/1'),('DELETE','profiles/1'),('POST','actions/test-notification'),('PUT','maintenance'),('POST','channels'),('PUT','channels/-1001'),('DELETE','channels/-1001'),('POST','scheduler'),('PUT','scheduler/1'),('DELETE','scheduler/1')]:
            r = c.request(method,'/api/'+path,headers=wrong)
            assert r.status_code == 403
        r = c.post('/api/profiles', headers=valid, json={'name':'', 'secret':'must-not-echo'})
        assert r.status_code == 422 and 'must-not-echo' not in r.text
        assert c.get('/health').json() == {'status':'ok'}


def test_backup(tmp_path):
    app = create_app(Settings(TOKEN, OWNER, 'https://example.com/'), polling=False, data_dir=tmp_path)
    with TestClient(app) as c:
        h = {'Authorization': 'tma '+signed()}
        assert c.post('/api/profiles',headers=h,json={'name':'Saved'}).status_code == 201
        target = tmp_path / 'backup.sqlite3'
        backup(app.state.store.path, target)
        with sqlite3.connect(target) as db:
            assert db.execute('SELECT name FROM profiles').fetchone()[0] == 'Saved'
        with pytest.raises(FileExistsError):
            backup(app.state.store.path,target)
        assert target.is_file()

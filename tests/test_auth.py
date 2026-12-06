import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient
from auth import verify_init_data
from main import create_app, Settings

TOKEN = '999999:test-token'
OWNER = 42


def signed(uid=OWNER, date=None):
    data = {'auth_date': str(int(time.time()) if date is None else date), 'user': json.dumps({'id':uid,'first_name':'Pablo'}), 'query_id':'abc'}
    check = '\n'.join(f'{k}={v}' for k,v in sorted(data.items()))
    key = hmac.new(b'WebAppData',TOKEN.encode(),hashlib.sha256).digest()
    data['hash'] = hmac.new(key,check.encode(),hashlib.sha256).hexdigest()
    return urlencode(data)


def test_signature():
    assert verify_init_data(signed(),TOKEN,OWNER)['id'] == OWNER
    with pytest.raises(ValueError):
        verify_init_data(signed().replace('Pablo','Other'),TOKEN,OWNER)
    with pytest.raises(ValueError):
        verify_init_data(signed()+'&auth_date=0',TOKEN,OWNER)
    with pytest.raises(ValueError):
        verify_init_data(signed(date=int(time.time())-3601),TOKEN,OWNER)
    with pytest.raises(PermissionError):
        verify_init_data(signed(99),TOKEN,OWNER)


def test_dashboard(tmp_path):
    app = create_app(Settings(TOKEN,OWNER,'https://example.com/'),polling=False, data_dir=tmp_path)
    with TestClient(app) as c:
        assert c.get('/health').json() == {'status':'ok'}
        assert c.get('/').status_code == 200
        assert c.get('/static/app.js').status_code == 200
        assert c.get('/api/dashboard').status_code == 401
        assert c.get('/api/dashboard',headers={'Authorization':'tma '+signed(99)}).status_code == 403
        r = c.get('/api/dashboard',headers={'Authorization':'tma '+signed()})
        assert r.status_code == 200
        assert r.json()['owner']['id'] == OWNER
        assert r.json()['bot_connected'] is False
        assert 'no-store' in r.headers['Cache-Control']
        assert TOKEN not in r.text


def test_bot_commands():
    import asyncio
    from main import Bot
    bot = Bot(Settings(TOKEN,OWNER,'https://example.com/'))
    calls = []
    async def fake_call(client, method, data=None):
        calls.append((method,data))
    bot.call = fake_call
    def upd(uid, text, kind='private'):
        return {'message': {'chat': {'id': uid,'type':kind}, 'from': {'id':uid}, 'text':text}}
    asyncio.run(bot.handle(None,upd(OWNER,'/start')))
    assert calls[-1][1]['reply_markup']['inline_keyboard'][0][0]['web_app']['url']=='https://example.com/'
    asyncio.run(bot.handle(None,upd(99,'/start')))
    assert 'reply_markup' not in calls[-1][1]
    asyncio.run(bot.handle(None,upd(99,'/id')))
    assert calls[-1][1]['text'].endswith('99')
    count=len(calls)
    asyncio.run(bot.handle(None,upd(OWNER,'/start','group')))
    assert len(calls)==count

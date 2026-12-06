import asyncio
from fastapi.testclient import TestClient
from main import create_app, Settings
from test_auth import signed, TOKEN, OWNER


def test_channels(tmp_path):
    app = create_app(Settings(TOKEN, OWNER, 'https://example.com/'), polling=False, data_dir=tmp_path)
    h = {'Authorization': 'tma '+signed()}
    wrong = {'Authorization': 'tma '+signed(99)}
    calls = []
    async def fake_call(client, method, data=None):
        calls.append((method,data))
        if method == 'getChat':
            return {'id':-1001234567890,'type':'channel','title':'Example','username':'example_channel'}
        if method == 'getMe':
            return {'id':123}
        if method == 'getChatMember':
            return {'status':'administrator'}
        if method == 'sendMessage':
            return {}
        raise AssertionError(method)
    with TestClient(app) as c:
        app.state.bot.call = fake_call
        assert c.get('/api/channels').status_code == 401
        assert c.post('/api/channels', headers=wrong, json={'reference':'@example_channel'}).status_code == 403
        assert c.post('/api/channels', headers=h, json={'reference':'https://t.me/+secret'}).status_code == 422
        r = c.post('/api/channels', headers=h, json={'reference':'@example_channel'})
        assert r.status_code == 200
        assert r.json()['channels'][0]['chat_id'] == '-1001234567890'
        update = {'channel_post':{'chat':{'id':-1001234567890,'type':'channel'},'message_id':10,'date':1700000000}}
        asyncio.run(app.state.bot.handle(None, update))
        asyncio.run(app.state.bot.handle(None, update))
        assert len([x for x in calls if x[0]=='sendMessage']) == 1
        assert [x for x in calls if x[0]=='sendMessage'][0][1]['chat_id'] == OWNER
        assert c.get('/api/channels',headers=h).json()['posts'][0]['notification']=='sent'
        path = '/api/channels/-1001234567890'
        assert c.put(path,headers=h,json={'enabled':False,'notify':True}).status_code==200
        update['channel_post']['message_id']=11
        asyncio.run(app.state.bot.handle(None,update))
        assert len(c.get('/api/channels',headers=h).json()['posts'])==1
        assert c.delete(path,headers=h).json()=={'channels':[],'posts':[]}

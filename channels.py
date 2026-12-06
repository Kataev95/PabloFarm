"""Owner-authorized channel notifications using the standard Bot API."""
import re
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field


class ChannelInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reference: str = Field(min_length=1, max_length=128)


class ChannelSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: bool
    notify: bool


def parse_reference(value):
    value = value.strip()
    if value.startswith('https://t.me/'):
        value = '@' + value[len('https://t.me/'):].rstrip('/')
    if re.fullmatch(r'@[A-Za-z0-9_]{5,32}', value):
        return value
    if re.fullmatch(r'-100[0-9]{1,15}', value):
        return int(value)
    raise HTTPException(422, 'Укажи @username, ссылку t.me/username или числовой ID канала.')


class ChannelMonitor:
    def __init__(self, store, bot, owner_id):
        self.store = store
        self.bot = bot
        self.owner_id = owner_id
        with store.db() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS monitored_channels (
                    chat_id TEXT PRIMARY KEY, title TEXT NOT NULL,
                    username TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    notify INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS channel_posts (
                    chat_id TEXT NOT NULL, message_id INTEGER NOT NULL,
                    title TEXT NOT NULL, created_at TEXT NOT NULL,
                    notification TEXT NOT NULL,
                    PRIMARY KEY(chat_id,message_id)
                );
            """)

    async def verify(self, client, chat_id):
        chat = await self.bot.call(client, 'getChat', {'chat_id': chat_id})
        if chat.get('type') != 'channel':
            raise HTTPException(422, 'Это не канал.')
        me = await self.bot.call(client, 'getMe')
        member = await self.bot.call(client, 'getChatMember', {'chat_id': chat['id'], 'user_id': me['id']})
        if member.get('status') != 'administrator':
            raise HTTPException(403, 'Добавь бота администратором канала.')
        owner = await self.bot.call(client, 'getChatMember', {'chat_id': chat['id'], 'user_id': self.owner_id})
        if owner.get('status') not in ('creator', 'administrator'):
            raise HTTPException(403, 'Ты должен быть владельцем или администратором канала.')
        return chat

    async def add(self, reference):
        chat_id = parse_reference(reference)
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                chat = await self.verify(client, chat_id)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(502, 'Не удалось проверить канал через Telegram. Проверь ID и права бота.') from None
        with self.store.db() as c:
            c.execute('INSERT INTO monitored_channels(chat_id,title,username) VALUES(?,?,?) ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title,username=excluded.username',
                      (str(chat['id']), chat.get('title', 'Канал'), chat.get('username', '')))
        return self.state()

    def state(self):
        with self.store.db() as c:
            channels = [dict(r) for r in c.execute('SELECT * FROM monitored_channels ORDER BY title')]
            posts = [dict(r) for r in c.execute('SELECT * FROM channel_posts ORDER BY created_at DESC, message_id DESC LIMIT 100')]
        for item in channels:
            item['enabled'] = bool(item['enabled'])
            item['notify'] = bool(item['notify'])
        return {'channels': channels, 'posts': posts}

    def update(self, chat_id, body):
        with self.store.db() as c:
            changed = c.execute('UPDATE monitored_channels SET enabled=?,notify=? WHERE chat_id=?',
                                (int(body.enabled), int(body.notify), chat_id)).rowcount
            if not changed:
                raise HTTPException(404, 'Канал не найден.')
        return self.state()

    def remove(self, chat_id):
        with self.store.db() as c:
            c.execute('DELETE FROM monitored_channels WHERE chat_id=?', (chat_id,))
            c.execute('DELETE FROM channel_posts WHERE chat_id=?', (chat_id,))
        return self.state()

    async def on_post(self, client, post):
        chat = post.get('chat', {})
        if chat.get('type') != 'channel':
            return
        chat_id, message_id = str(chat['id']), post['message_id']
        with self.store.db() as c:
            row = c.execute('SELECT * FROM monitored_channels WHERE chat_id=? AND enabled=1', (chat_id,)).fetchone()
            if row is None:
                return
            if c.execute('SELECT 1 FROM channel_posts WHERE chat_id=? AND message_id=?', (chat_id,message_id)).fetchone():
                return
        # Recheck access for each post before storing any metadata or notifying.
        try:
            verified = await self.verify(client, int(chat_id))
        except HTTPException:
            with self.store.db() as c:
                c.execute('UPDATE monitored_channels SET enabled=0 WHERE chat_id=?', (chat_id,))
            return
        except Exception:
            return
        title = verified.get('title', row['title'])
        username = verified.get('username', '')
        date = datetime.fromtimestamp(post['date'], timezone.utc).isoformat()
        with self.store.db() as c:
            current = c.execute('SELECT * FROM monitored_channels WHERE chat_id=? AND enabled=1', (chat_id,)).fetchone()
            if current is None:
                return
            inserted = c.execute('INSERT OR IGNORE INTO channel_posts(chat_id,message_id,title,created_at,notification) VALUES(?,?,?,?,?)',
                                 (chat_id,message_id,title,date,'pending' if current['notify'] else 'disabled')).rowcount
            if not inserted:
                return
            c.execute('UPDATE monitored_channels SET title=?,username=? WHERE chat_id=?', (title, username, chat_id))
            c.execute('DELETE FROM channel_posts WHERE rowid NOT IN (SELECT rowid FROM channel_posts ORDER BY rowid DESC LIMIT 500)')
        if not current['notify']:
            return
        status = 'sent'
        text = f'PabloFarm: новая публикация\n{title}\nСообщение №{message_id}'
        if username and re.fullmatch(r'[A-Za-z0-9_]+', username):
            text += f'\nhttps://t.me/{username}/{message_id}'
        try:
            await self.bot.call(client, 'sendMessage', {'chat_id': self.owner_id, 'text': text, 'link_preview_options': {'is_disabled': True}})
        except Exception:
            status = 'failed'
        with self.store.db() as c:
            c.execute('UPDATE channel_posts SET notification=? WHERE chat_id=? AND message_id=?', (status,chat_id,message_id))


def channels_router(owner, get_monitor):
    router = APIRouter(prefix='/api/channels', dependencies=[Depends(owner)])

    @router.get('')
    async def state(response: Response, monitor=Depends(get_monitor)):
        response.headers['Cache-Control'] = 'no-store'
        return monitor.state()

    @router.post('')
    async def add(body: ChannelInput, response: Response, monitor=Depends(get_monitor)):
        response.headers['Cache-Control'] = 'no-store'
        return await monitor.add(body.reference)

    @router.put('/{chat_id}')
    async def update(chat_id: str, body: ChannelSettings, response: Response, monitor=Depends(get_monitor)):
        response.headers['Cache-Control'] = 'no-store'
        return monitor.update(chat_id, body)

    @router.delete('/{chat_id}')
    async def remove(chat_id: str, response: Response, monitor=Depends(get_monitor)):
        response.headers['Cache-Control'] = 'no-store'
        return monitor.remove(chat_id)

    return router

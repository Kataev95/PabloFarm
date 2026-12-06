"""Private, explicitly enrolled Telegram accounts. No web-based credential intake."""
import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from telethon import TelegramClient, errors
from telethon.sessions import StringSession


class MessageInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=3500)


class Accounts:
    def __init__(self, data_dir):
        self.directory = Path(data_dir) / 'private_accounts'
        self.lock = asyncio.Lock()
        self.last_send = None
        self.api_id = None
        self.api_hash = None
        self.cipher = None
        try:
            api_id = int(os.environ.get('TG_API_ID', '0'))
            api_hash = os.environ.get('TG_API_HASH', '')
            key = os.environ.get('SESSION_KEY', '')
            if api_id > 0 and re.fullmatch(r'[0-9a-fA-F]{32}', api_hash) and key:
                self.cipher = Fernet(key.encode('ascii'))
                self.api_id, self.api_hash = api_id, api_hash
        except (ValueError, UnicodeError):
            pass

    @property
    def configured(self):
        return self.cipher is not None

    def require(self):
        if not self.configured:
            raise HTTPException(503, 'Настрой TG_API_ID, TG_API_HASH и SESSION_KEY на сервере.')

    def path(self, account_id):
        if not re.fullmatch(r'[1-9][0-9]{0,18}', str(account_id)):
            raise HTTPException(404, 'Аккаунт не найден.')
        return self.directory / (str(account_id) + '.enc')

    def ids(self):
        return sorted(p.stem for p in self.directory.glob('*.enc') if re.fullmatch(r'[1-9][0-9]{0,18}', p.stem))

    def load(self, account_id):
        self.require()
        try:
            data = json.loads(self.cipher.decrypt(self.path(account_id).read_bytes()))
            if data['id'] != str(account_id):
                raise ValueError('account mismatch')
            return data
        except FileNotFoundError:
            raise HTTPException(404, 'Аккаунт не найден.') from None
        except (InvalidToken, ValueError, KeyError, TypeError):
            raise HTTPException(409, 'Сессия не читается. Проверь ключ на сервере.') from None

    def list(self):
        entries = []
        if self.configured:
            for uid in self.ids():
                try:
                    record = self.load(uid)
                    entries.append({k: record[k] for k in ('id', 'name', 'username')})
                except HTTPException:
                    entries.append({'id':uid,'name':'Сессия недоступна','username':''})
        return {'configured':self.configured,'accounts':entries}

    def client(self, session=''):
        self.require()
        return TelegramClient(StringSession(session), self.api_id, self.api_hash,
                              device_model='PabloFarm private client', app_version='1.1.0',
                              receive_updates=False, timeout=10, request_retries=0,
                              connection_retries=0, flood_sleep_threshold=0)

    @asynccontextmanager
    async def open(self, uid):
        data = self.load(uid)
        client = self.client(data['session'])
        try:
            async with asyncio.timeout(35):
                await client.connect()
                if not await client.is_user_authorized():
                    raise HTTPException(409, 'Сессия отозвана или истекла.')
                me = await client.get_me()
                if me is None or str(me.id) != uid or me.bot:
                    raise HTTPException(409, 'Сессия не соответствует аккаунту.')
                yield client
        except HTTPException:
            raise
        except errors.FloodWaitError as exc:
            raise HTTPException(429, f'Telegram требует паузу {exc.seconds} сек.') from None
        except Exception:
            raise HTTPException(502, 'Telegram не подтвердил операцию. Не повторяй отправку, пока не проверишь чат.') from None
        finally:
            await client.disconnect()

    async def dialogs(self, uid):
        async with self.lock:
            async with self.open(uid) as client:
                dialogs = await client.get_dialogs(limit=100)
                return [{'id':str(d.id),'title':d.name or str(d.id),
                         'kind':'channel' if d.is_channel and not d.is_group else 'group' if d.is_group else 'private',
                         'unread':d.unread_count} for d in dialogs]

    async def peer(self, client, peer_id):
        # Resolve only from this account's existing dialogs, not arbitrary recipients.
        for dialog in await client.get_dialogs(limit=100):
            if str(dialog.id) == peer_id:
                return dialog.input_entity
        raise HTTPException(404, 'Диалог не найден среди первых 100 чатов.')

    async def messages(self, uid, peer_id):
        async with self.lock:
            async with self.open(uid) as client:
                peer = await self.peer(client, peer_id)
                messages = await client.get_messages(peer, limit=30)
                return [{'id':m.id,'text':m.message or ('[Медиа]' if m.media else '[Служебное сообщение]'),
                         'date':m.date.isoformat() if m.date else None,'out':bool(m.out)}
                        for m in messages if m is not None]

    async def send(self, uid, peer_id, body):
        message = body.text.strip()
        if not message:
            raise HTTPException(422, 'Введи сообщение.')
        async with self.lock:
            now = time.monotonic()
            if self.last_send is not None and now - self.last_send < 10:
                raise HTTPException(429, 'Повтори не раньше чем через 10 секунд.')
            async with self.open(uid) as client:
                peer = await self.peer(client, peer_id)
                self.last_send = time.monotonic()
                sent = await client.send_message(peer, message, parse_mode=None, link_preview=False)
                return {'sent':True,'id':sent.id}

    async def check_all(self):
        self.require()
        result = []
        async with self.lock:
            for uid in self.ids()[:10]:
                try:
                    async with self.open(uid):
                        result.append({'id':uid,'status':'authorized'})
                except HTTPException as exc:
                    result.append({'id':uid,'status':'unavailable','detail':exc.detail})
                    if exc.status_code == 429:
                        break
        return result

    async def revoke(self, uid):
        async with self.lock:
            async with self.open(uid) as client:
                if not await client.log_out():
                    raise HTTPException(502, 'Telegram не подтвердил отзыв сессии.')
            self.path(uid).unlink(missing_ok=True)
        return self.list()


def accounts_router(owner, get_accounts):
    router = APIRouter(prefix='/api/real-accounts', dependencies=[Depends(owner)])

    @router.get('')
    def listing(service=Depends(get_accounts)):
        return service.list()

    @router.post('/check')
    async def check(service=Depends(get_accounts)):
        return await service.check_all()

    @router.get('/{uid}/dialogs')
    async def dialogs(uid: str, service=Depends(get_accounts)):
        return await service.dialogs(uid)

    @router.get('/{uid}/dialogs/{peer}/messages')
    async def messages(uid: str, peer: str, service=Depends(get_accounts)):
        return await service.messages(uid, peer)

    @router.post('/{uid}/dialogs/{peer}/messages')
    async def send(uid: str, peer: str, body: MessageInput, service=Depends(get_accounts)):
        return await service.send(uid, peer, body)

    @router.delete('/{uid}')
    async def revoke(uid: str, service=Depends(get_accounts)):
        return await service.revoke(uid)

    return router

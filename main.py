import asyncio
import contextlib
import logging
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Response, Depends, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from auth import verify_init_data
from profiles import Store, profile_router
from maintenance import Maintenance, maintenance_router
from channels import ChannelMonitor, channels_router
from scheduler import Scheduler, scheduler_router
from journal import journal_router
from accounts import Accounts, accounts_router

ROOT = Path(__file__).resolve().parent
log = logging.getLogger('pablofarm')
# HTTP client logs may contain the bot token in the request URL.
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)


@dataclass(frozen=True)
class Settings:
    token: str
    owner_id: int
    webapp_url: str

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / '.env')
        token = os.environ.get('BOT_TOKEN', '').strip()
        if ':' not in token or token.startswith('123456:'):
            raise RuntimeError('Set BOT_TOKEN in .env')
        owner = int(os.environ.get('OWNER_ID', '0'))
        if owner <= 0:
            raise RuntimeError('Set OWNER_ID in .env')
        url = os.environ.get('WEBAPP_URL', '').strip()
        parsed = urlparse(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            raise RuntimeError('Set a public HTTPS WEBAPP_URL in .env')
        return cls(token, owner, url)


class TelegramError(Exception):
    pass


class Bot:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.connected = False
        self.username = None
        self.monitor = None

    async def call(self, client, method, data=None):
        r = await client.post(f'https://api.telegram.org/bot{self.settings.token}/{method}', json=data or {})
        body = r.json()
        if not r.is_success or not body.get('ok'):
            raise TelegramError(f'{method}: HTTP {r.status_code}')
        return body['result']

    async def handle(self, client, update):
        if 'channel_post' in update:
            if self.monitor is not None:
                await self.monitor.on_post(client, update['channel_post'])
            return
        msg = update.get('message', {})
        chat = msg.get('chat', {})
        if chat.get('type') != 'private':
            return
        uid = msg.get('from', {}).get('id')
        cmd = msg.get('text', '').split(maxsplit=1)
        cmd = cmd[0].split('@')[0] if cmd else ''
        if cmd == '/id':
            await self.call(client, 'sendMessage', {'chat_id': chat['id'], 'text': f'Твой Telegram ID: {uid}'})
            return
        if uid != self.settings.owner_id:
            if cmd == '/start':
                await self.call(client, 'sendMessage', {'chat_id': chat['id'], 'text': 'Доступ закрыт.'})
            return
        if cmd == '/start':
            await self.call(client, 'sendMessage', {'chat_id': chat['id'], 'text': 'PabloFarm • Личный центр управления\nPabloFarm v1.1.0: центр управления.', 'reply_markup': {'inline_keyboard': [[{'text': '⚡ Открыть панель', 'web_app': {'url': self.settings.webapp_url}}]]}})
        elif cmd == '/status':
            await self.call(client, 'sendMessage', {'chat_id': chat['id'], 'text': 'Сервер работает. Каталог профилей доступен в Mini App.'})

    async def poll(self):
        offset = 0
        async with httpx.AsyncClient(timeout=40.0) as client:
            while True:
                try:
                    if not self.connected:
                        me = await self.call(client, 'getMe')
                        self.username = me.get('username')
                    updates = await self.call(client, 'getUpdates', {'offset': offset, 'timeout': 25, 'allowed_updates': ['message', 'channel_post']})
                    self.connected = True
                    for update in updates:
                        try:
                            await self.handle(client, update)
                        except Exception as exc:
                            log.warning('Update handling failed (%s)', type(exc).__name__)
                        offset = update['update_id'] + 1
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.connected = False
                    log.warning('Telegram polling failed (%s); retrying', type(exc).__name__)
                    await asyncio.sleep(5)


def create_app(settings: Settings | None = None, *, polling=True, data_dir=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.settings = settings or Settings.from_env()
        app.state.bot = Bot(app.state.settings)
        app.state.notice_lock = asyncio.Lock()
        app.state.last_notice = None
        app.state.store = Store(Path(data_dir or os.environ.get('DATA_DIR', str(ROOT / 'data'))) / 'profiles.sqlite3')
        app.state.accounts = Accounts(app.state.store.path.parent)
        app.state.monitor = ChannelMonitor(app.state.store, app.state.bot, app.state.settings.owner_id)
        app.state.bot.monitor = app.state.monitor
        app.state.maintenance = Maintenance(app.state.store, app.state.bot, app.state.settings.owner_id)
        app.state.scheduler = Scheduler(app.state.store, app.state.bot, app.state.monitor, app.state.settings.owner_id)
        tasks = [asyncio.create_task(app.state.bot.poll()), asyncio.create_task(app.state.maintenance.loop()), asyncio.create_task(app.state.scheduler.loop())] if polling else []
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title='PabloFarm', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    @app.middleware('http')
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if request.url.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
            response.headers['Pragma'] = 'no-cache'
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        # Do not echo submitted values (including accidentally entered secrets).
        return JSONResponse(status_code=422, content={'detail': 'Некорректные данные запроса.'})

    app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')

    @app.get('/')
    async def index():
        return FileResponse(ROOT / 'static' / 'index.html', headers={'Cache-Control': 'no-store'})

    @app.get('/health')
    async def health():
        return {'status': 'ok'}

    def owner(authorization: str = Header(default='')):
        cfg = app.state.settings
        if not authorization.startswith('tma '):
            raise HTTPException(401, 'Открой Mini App через Telegram.')
        try:
            user = verify_init_data(authorization[4:], cfg.token, cfg.owner_id)
        except PermissionError:
            raise HTTPException(403, 'Доступ только владельцу.') from None
        except (ValueError, TypeError, UnicodeError, OverflowError):
            raise HTTPException(401, 'Авторизация недействительна. Открой Mini App заново.') from None
        return user

    def get_store():
        return app.state.store

    app.include_router(profile_router(owner, get_store))

    def get_maintenance():
        return app.state.maintenance

    app.include_router(maintenance_router(owner, get_maintenance))

    def get_monitor():
        return app.state.monitor

    app.include_router(channels_router(owner, get_monitor))

    def get_scheduler():
        return app.state.scheduler

    app.include_router(scheduler_router(owner, get_scheduler))
    app.include_router(journal_router(owner, get_store))

    def get_accounts():
        return app.state.accounts

    app.include_router(accounts_router(owner, get_accounts))

    @app.get('/api/dashboard')
    async def dashboard(response: Response, user=Depends(owner)):
        response.headers['Cache-Control'] = 'no-store'
        bot = app.state.bot
        return {'owner': {'id': user['id'], 'name': user.get('first_name', ''), 'username': user.get('username', '')}, 'server': 'online', 'bot_connected': bot.connected, 'bot_username': bot.username, 'stage': 10, 'version': '1.1.0', 'accounts': app.state.store.count()}

    @app.get('/api/actions/diagnostics')
    def diagnostics(response: Response, user=Depends(owner)):
        response.headers['Cache-Control'] = 'no-store'
        store = app.state.store
        with store.db() as c:
            db_ok = all(r[0] == 'ok' for r in c.execute('PRAGMA quick_check'))
            row = c.execute('SELECT count(*) AS total, coalesce(sum(enabled),0) AS enabled FROM profiles').fetchone()
        bot = app.state.bot
        return {'database_ok': db_ok, 'server_ok': True, 'bot_connected': bot.connected,
                'profiles': row['total'], 'enabled': row['enabled'],
                'disabled': row['total'] - row['enabled'], 'connected': 0}

    @app.post('/api/actions/test-notification')
    async def test_notification(response: Response, user=Depends(owner)):
        response.headers['Cache-Control'] = 'no-store'
        async with app.state.notice_lock:
            now = time.monotonic()
            last = app.state.last_notice
            if last is not None and now - last < 60:
                raise HTTPException(429, 'Повтори через минуту.')
            app.state.last_notice = now
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    await app.state.bot.call(client, 'sendMessage', {
                        'chat_id': app.state.settings.owner_id,
                        'text': 'PabloFarm: тестовое уведомление. Панель действий работает.'
                    })
            except Exception:
                raise HTTPException(502, 'Telegram не принял уведомление. Проверь доступность бота.') from None
        return {'sent': True}

    return app


app = create_app()

if __name__ == '__main__':
    load_dotenv(ROOT / '.env')
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host='0.0.0.0', port=int(os.environ.get('PORT', '3000')), access_log=False)

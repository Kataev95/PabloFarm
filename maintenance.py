"""Local maintenance only. No user-account sessions or external action rules."""
import asyncio
import logging
import time
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

log = logging.getLogger('pablofarm.maintenance')


class MaintenanceConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: bool = False
    check_database: bool = True
    check_bot: bool = True
    notify_errors: bool = True
    interval_minutes: int = Field(default=15, ge=5, le=1440)


class Maintenance:
    def __init__(self, store, bot, owner_id):
        self.store = store
        self.bot = bot
        self.owner_id = owner_id
        self.lock = asyncio.Lock()
        with store.db() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS maintenance_config (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    enabled INTEGER NOT NULL DEFAULT 0,
                    check_database INTEGER NOT NULL DEFAULT 1,
                    check_bot INTEGER NOT NULL DEFAULT 1,
                    notify_errors INTEGER NOT NULL DEFAULT 1,
                    interval_minutes INTEGER NOT NULL DEFAULT 15,
                    next_run REAL NOT NULL DEFAULT 0,
                    last_alert REAL NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO maintenance_config(id) VALUES(1);
                CREATE TABLE IF NOT EXISTS maintenance_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    notification TEXT NOT NULL
                );
            """)

    def state(self):
        with self.store.db() as c:
            row = dict(c.execute('SELECT * FROM maintenance_config WHERE id=1').fetchone())
            history = [dict(r) for r in c.execute('SELECT * FROM maintenance_runs ORDER BY id DESC LIMIT 50')]
        config = {k: bool(row[k]) for k in ('enabled', 'check_database', 'check_bot', 'notify_errors')}
        config['interval_minutes'] = row['interval_minutes']
        return {'config': config, 'next_run': row['next_run'] if row['enabled'] else None, 'history': history}

    async def configure(self, body):
        async with self.lock:
            with self.store.db() as c:
                c.execute('UPDATE maintenance_config SET enabled=?,check_database=?,check_bot=?,notify_errors=?,interval_minutes=?,next_run=? WHERE id=1',
                          (int(body.enabled), int(body.check_database), int(body.check_bot), int(body.notify_errors), body.interval_minutes,
                           time.time() + body.interval_minutes * 60 if body.enabled else 0))
            return self.state()

    def check_database(self):
        with self.store.db() as c:
            return all(r[0] == 'ok' for r in c.execute('PRAGMA quick_check'))

    async def tick(self, now=None):
        async with self.lock:
            now = time.time() if now is None else now
            with self.store.db() as c:
                c.execute('BEGIN IMMEDIATE')
                cfg = dict(c.execute('SELECT * FROM maintenance_config WHERE id=1').fetchone())
                if not cfg['enabled'] or now < cfg['next_run']:
                    return False
                # One running instance on the configured host; no replay of missed runs.
                c.execute('UPDATE maintenance_config SET next_run=? WHERE id=1',
                          (now + cfg['interval_minutes'] * 60,))
            problems, checks = [], []
            if cfg['check_database']:
                try:
                    ok = await asyncio.to_thread(self.check_database)
                except Exception:
                    ok = False
                checks.append('SQLite: OK' if ok else 'SQLite: ошибка')
                if not ok:
                    problems.append('SQLite')
            if cfg['check_bot']:
                ok = self.bot.connected
                checks.append('Управляющий бот: Online' if ok else 'Управляющий бот: Offline')
                if not ok:
                    problems.append('Управляющий бот')
            notice = 'not_needed'
            if problems and cfg['notify_errors']:
                if now - cfg['last_alert'] < 3600:
                    notice = 'limited'
                else:
                    with self.store.db() as c:
                        c.execute('UPDATE maintenance_config SET last_alert=? WHERE id=1', (now,))
                    try:
                        async with httpx.AsyncClient(timeout=15.0) as client:
                            await self.bot.call(client, 'sendMessage', {
                                'chat_id': self.owner_id,
                                'text': 'PabloFarm: диагностика обнаружила проблему: ' + ', '.join(problems)
                            })
                        notice = 'sent'
                    except Exception:
                        notice = 'failed'
            with self.store.db() as c:
                c.execute('INSERT INTO maintenance_runs(created_at,status,detail,notification) VALUES(?,?,?,?)',
                          (datetime.fromtimestamp(now, timezone.utc).isoformat(),
                           'error' if problems else ('ok' if checks else 'skipped'),
                           '; '.join(checks) or 'Проверки отключены', notice))
                c.execute('DELETE FROM maintenance_runs WHERE id NOT IN (SELECT id FROM maintenance_runs ORDER BY id DESC LIMIT 500)')
            return True

    async def loop(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning('Maintenance check failed (%s)', type(exc).__name__)
            await asyncio.sleep(10)


def maintenance_router(owner, get_maintenance):
    router = APIRouter(prefix='/api/maintenance', dependencies=[Depends(owner)])

    @router.get('')
    async def state(response: Response, service=Depends(get_maintenance)):
        response.headers['Cache-Control'] = 'no-store'
        return service.state()

    @router.put('')
    async def configure(body: MaintenanceConfig, response: Response, service=Depends(get_maintenance)):
        response.headers['Cache-Control'] = 'no-store'
        return await service.configure(body)

    return router

"""Scheduled personal reminders and one-off posts to owner-administered channels."""
import asyncio
import logging
import time
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

log = logging.getLogger('pablofarm.scheduler')


class TaskInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['reminder', 'publication'] = 'reminder'
    text: str = Field(min_length=1, max_length=3500)
    due_at: int = Field(gt=0, le=4102444800)
    repeat: Literal['once', 'daily', 'weekly'] = 'once'
    chat_id: str = Field(default='', max_length=24)

    @field_validator('text')
    @classmethod
    def clean_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('empty text')
        return value


class Scheduler:
    def __init__(self, store, bot, monitor, owner_id):
        self.store = store
        self.bot = bot
        self.monitor = monitor
        self.owner_id = owner_id
        self.lock = asyncio.Lock()
        with store.db() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS scheduled_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL, text TEXT NOT NULL,
                    chat_id TEXT NOT NULL, due_at INTEGER NOT NULL,
                    repeat TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending'
                );
                CREATE INDEX IF NOT EXISTS scheduled_tasks_due ON scheduled_tasks(status,due_at);
                CREATE TABLE IF NOT EXISTS scheduled_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL, at INTEGER NOT NULL,
                    status TEXT NOT NULL, detail TEXT NOT NULL
                );
            """)
            # A request interrupted by restart might already have reached Telegram.
            # Do not silently resend it.
            c.execute("INSERT INTO scheduled_runs(task_id,at,status,detail) SELECT id,?,'unknown','Прервано перезапуском; проверь доставку вручную' FROM scheduled_tasks WHERE status='running'", (int(time.time()),))
            c.execute("UPDATE scheduled_tasks SET status='unknown' WHERE status='running'")

    def state(self):
        with self.store.db() as c:
            tasks = [dict(r) for r in c.execute("SELECT * FROM scheduled_tasks WHERE status IN ('pending','running') ORDER BY due_at,id")]
            tasks += [dict(r) for r in c.execute("SELECT * FROM scheduled_tasks WHERE status NOT IN ('pending','running') ORDER BY id DESC LIMIT 100")]
            runs = [dict(r) for r in c.execute('SELECT * FROM scheduled_runs ORDER BY id DESC LIMIT 100')]
            channels = [dict(r) for r in c.execute('SELECT chat_id,title FROM monitored_channels ORDER BY title')]
        return {'tasks':tasks, 'runs':runs, 'channels':channels}

    def registered(self, chat_id):
        with self.store.db() as c:
            return c.execute('SELECT 1 FROM monitored_channels WHERE chat_id=?', (chat_id,)).fetchone() is not None

    async def verify_publication(self, client, chat_id):
        if not self.registered(chat_id):
            raise HTTPException(422, 'Сначала подключи свой канал в мониторинге.')
        chat = await self.monitor.verify(client, int(chat_id))
        me = await self.bot.call(client, 'getMe')
        member = await self.bot.call(client, 'getChatMember', {'chat_id':chat['id'], 'user_id':me['id']})
        owner = await self.bot.call(client, 'getChatMember', {'chat_id':chat['id'], 'user_id':self.owner_id})
        if member.get('status') != 'administrator' or not member.get('can_post_messages') or (owner.get('status') != 'creator' and (owner.get('status') != 'administrator' or not owner.get('can_post_messages'))):
            raise HTTPException(403, 'У бота и владельца должны быть права публикации.')
        if not self.registered(chat_id):
            raise HTTPException(422, 'Канал удалён из каталога.')
        return chat['id']

    async def save(self, body, task_id=None):
        if body.due_at <= time.time():
            raise HTTPException(422, 'Выбери время в будущем.')
        chat_id = body.chat_id if body.kind == 'publication' else ''
        if body.kind == 'publication':
            if body.repeat != 'once':
                raise HTTPException(422, 'Публикации планируются по одной.')
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    await self.verify_publication(client, chat_id)
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(502, 'Не удалось проверить права канала.') from None
        async with self.lock:
            if body.due_at <= time.time():
                raise HTTPException(422, 'Выбери время в будущем.')
            with self.store.db() as c:
                args = (body.kind, body.text, chat_id, body.due_at, body.repeat)
                if task_id is None:
                    if c.execute("SELECT count(*) FROM scheduled_tasks WHERE status='pending'").fetchone()[0] >= 100:
                        raise HTTPException(409, 'Достигнут лимит 100 ожидающих задач.')
                    c.execute('INSERT INTO scheduled_tasks(kind,text,chat_id,due_at,repeat) VALUES(?,?,?,?,?)', args)
                else:
                    if not c.execute("UPDATE scheduled_tasks SET kind=?,text=?,chat_id=?,due_at=?,repeat=? WHERE id=? AND status='pending'", (*args,task_id)).rowcount:
                        raise HTTPException(409, 'Редактировать можно только ожидающую задачу.')
            return self.state()

    async def cancel(self, task_id):
        async with self.lock:
            with self.store.db() as c:
                if not c.execute("UPDATE scheduled_tasks SET status='cancelled' WHERE id=? AND status='pending'", (task_id,)).rowcount:
                    raise HTTPException(409, 'Задача уже выполняется или завершена.')
                c.execute("INSERT INTO scheduled_runs(task_id,at,status,detail) VALUES(?,?,'cancelled','Отменено владельцем')", (task_id,int(time.time())))
                c.execute('DELETE FROM scheduled_runs WHERE id NOT IN (SELECT id FROM scheduled_runs ORDER BY id DESC LIMIT 500)')
            return self.state()

    async def tick(self, now=None):
        async with self.lock:
            now = int(time.time()) if now is None else int(now)
            with self.store.db() as c:
                c.execute('BEGIN IMMEDIATE')
                row = c.execute("SELECT * FROM scheduled_tasks WHERE status='pending' AND due_at<=? ORDER BY due_at,id LIMIT 1", (now,)).fetchone()
                if row is None:
                    return False
                task = dict(row)
                c.execute("UPDATE scheduled_tasks SET status='running' WHERE id=?", (task['id'],))
            status, detail = 'done', 'Telegram подтвердил отправку'
            # Avoid publishing stale material after a long outage.
            if task['kind'] == 'publication' and now - task['due_at'] > 900:
                status, detail = 'error', 'Пропущено: публикация просрочена более чем на 15 минут'
            else:
                try:
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        if task['kind'] == 'publication':
                            destination = await self.verify_publication(client, task['chat_id'])
                            message = task['text']
                        else:
                            destination = self.owner_id
                            message = 'PabloFarm: напоминание\n' + task['text']
                        result = await self.bot.call(client, 'sendMessage', {'chat_id':destination,'text':message,'link_preview_options':{'is_disabled':True}})
                        if isinstance(result,dict) and result.get('message_id'):
                            detail += ' · №' + str(result['message_id'])
                except HTTPException:
                    status, detail = 'error', 'Нет необходимых прав или канал отключён'
                except Exception:
                    status, detail = 'unknown', 'Отправка не подтверждена; проверь Telegram вручную'
            with self.store.db() as c:
                c.execute('INSERT INTO scheduled_runs(task_id,at,status,detail) VALUES(?,?,?,?)', (task['id'],now,status,detail))
                period = {'daily':86400,'weekly':604800}.get(task['repeat'])
                if status == 'done' and period:
                    finished = max(now, int(time.time()))
                    next_due = task['due_at'] + (max(0,(finished-task['due_at'])//period)+1)*period
                    c.execute("UPDATE scheduled_tasks SET status='pending',due_at=? WHERE id=?", (next_due,task['id']))
                else:
                    c.execute('UPDATE scheduled_tasks SET status=? WHERE id=?', (status,task['id']))
                c.execute('DELETE FROM scheduled_runs WHERE id NOT IN (SELECT id FROM scheduled_runs ORDER BY id DESC LIMIT 500)')
            return True

    async def loop(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning('Scheduler failed (%s)', type(exc).__name__)
            await asyncio.sleep(5)


def scheduler_router(owner, get_scheduler):
    router = APIRouter(prefix='/api/scheduler', dependencies=[Depends(owner)])

    @router.get('')
    async def state(response: Response, service=Depends(get_scheduler)):
        response.headers['Cache-Control'] = 'no-store'
        return service.state()

    @router.post('')
    async def create(body: TaskInput, response: Response, service=Depends(get_scheduler)):
        response.headers['Cache-Control'] = 'no-store'
        return await service.save(body)

    @router.put('/{task_id}')
    async def update(task_id: int, body: TaskInput, response: Response, service=Depends(get_scheduler)):
        response.headers['Cache-Control'] = 'no-store'
        return await service.save(body,task_id)

    @router.delete('/{task_id}')
    async def cancel(task_id: int, response: Response, service=Depends(get_scheduler)):
        response.headers['Cache-Control'] = 'no-store'
        return await service.cancel(task_id)

    return router

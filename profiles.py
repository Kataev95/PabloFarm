from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
import re


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=80)
    username: str = Field(default='', max_length=33)
    enabled: bool = True
    telegram_id: str = Field(default='', max_length=19)
    category: str = Field(default='', max_length=40)
    notes: str = Field(default='', max_length=500)
    avatar_color: str = Field(default='violet', pattern='^(violet|blue|green|amber|rose)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('empty name')
        return value

    @field_validator('username')
    @classmethod
    def clean_username(cls, value):
        value = value.strip().removeprefix('@')
        if value and not re.fullmatch(r'[A-Za-z0-9_]{1,32}', value):
            raise ValueError('invalid username')
        return value


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL, username TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE UNIQUE INDEX IF NOT EXISTS unique_username
                    ON profiles(lower(username)) WHERE username <> '';
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL, profile_id INTEGER NOT NULL,
                    profile_name TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)
            # Additive migration: retain existing records and journal.
            c.execute('BEGIN IMMEDIATE')
            columns = {r['name'] for r in c.execute('PRAGMA table_info(profiles)')}
            for name, declaration in (
                ('telegram_id', "TEXT NOT NULL DEFAULT ''"),
                ('category', "TEXT NOT NULL DEFAULT ''"),
                ('notes', "TEXT NOT NULL DEFAULT ''"),
                ('avatar_color', "TEXT NOT NULL DEFAULT 'violet'"),
            ):
                if name not in columns:
                    c.execute(f'ALTER TABLE profiles ADD COLUMN {name} {declaration}')
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS unique_telegram_id ON profiles(telegram_id) WHERE telegram_id <> ''")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            c.row_factory = sqlite3.Row
            with c:
                yield c

    def list(self):
        with self.db() as c:
            return [self.public(r) for r in c.execute('SELECT * FROM profiles ORDER BY id DESC')]

    @staticmethod
    def public(row):
        return {**dict(row), 'enabled': bool(row['enabled']), 'connection': 'not_connected'}

    def count(self):
        with self.db() as c:
            return c.execute('SELECT count(*) FROM profiles').fetchone()[0]

    @staticmethod
    def event(c, action, row):
        c.execute('INSERT INTO events(action,profile_id,profile_name) VALUES(?,?,?)',
                  (action, row['id'], row['name']))
        c.execute('DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 500)')

    def save(self, body, profile_id=None):
        try:
            with self.db() as c:
                if profile_id is None:
                    cursor = c.execute('INSERT INTO profiles(name,username,enabled,telegram_id,category,notes,avatar_color) VALUES(?,?,?,?,?,?,?)',
                                       (body.name, body.username, int(body.enabled), body.telegram_id, body.category, body.notes, body.avatar_color))
                    profile_id = cursor.lastrowid
                    action = 'created'
                else:
                    cursor = c.execute('UPDATE profiles SET name=?,username=?,enabled=?,telegram_id=?,category=?,notes=?,avatar_color=? WHERE id=?',
                                       (body.name, body.username, int(body.enabled), body.telegram_id, body.category, body.notes, body.avatar_color, profile_id))
                    if not cursor.rowcount:
                        raise HTTPException(404, 'Профиль не найден')
                    action = 'updated'
                row = c.execute('SELECT * FROM profiles WHERE id=?', (profile_id,)).fetchone()
                self.event(c, action, row)
                return self.public(row)
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'Профиль с таким username или Telegram ID уже существует') from None

    def delete(self, profile_id):
        with self.db() as c:
            row = c.execute('SELECT * FROM profiles WHERE id=?', (profile_id,)).fetchone()
            if row is None:
                raise HTTPException(404, 'Профиль не найден')
            c.execute('DELETE FROM profiles WHERE id=?', (profile_id,))
            self.event(c, 'deleted', row)

    def events(self):
        with self.db() as c:
            return [dict(r) for r in c.execute('SELECT * FROM events ORDER BY id DESC LIMIT 100')]


def profile_router(owner, get_store):
    router = APIRouter(prefix='/api', dependencies=[Depends(owner)])

    @router.get('/profiles')
    def profiles(response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.list()

    @router.post('/profiles', status_code=201)
    def create(body: ProfileInput, response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.save(body)

    @router.put('/profiles/{profile_id}')
    def update(profile_id: int, body: ProfileInput, response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.save(body, profile_id)

    @router.delete('/profiles/{profile_id}', status_code=204)
    def remove(profile_id: int, store=Depends(get_store)):
        store.delete(profile_id)
        return Response(status_code=204, headers={'Cache-Control': 'no-store'})

    @router.get('/events')
    def events(response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.events()

    return router
)

    @field_validator('telegram_id')
    @classmethod
    def clean_id(cls, value):
        value = value.strip()
        if value and not re.fullmatch(r'[1-9][0-9]{0,18}', value):
            raise ValueError('invalid Telegram ID')
        return value

    @field_validator('category', 'notes')
    @classmethod
    def trim(cls, value):
        return value.strip()

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('empty name')
        return value

    @field_validator('username')
    @classmethod
    def clean_username(cls, value):
        value = value.strip().removeprefix('@')
        if value and not re.fullmatch(r'[A-Za-z0-9_]{1,32}', value):
            raise ValueError('invalid username')
        return value


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL, username TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE UNIQUE INDEX IF NOT EXISTS unique_username
                    ON profiles(lower(username)) WHERE username <> '';
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL, profile_id INTEGER NOT NULL,
                    profile_name TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            c.row_factory = sqlite3.Row
            with c:
                yield c

    def list(self):
        with self.db() as c:
            return [self.public(r) for r in c.execute('SELECT * FROM profiles ORDER BY id DESC')]

    @staticmethod
    def public(row):
        return {**dict(row), 'enabled': bool(row['enabled']), 'connection': 'not_connected'}

    def count(self):
        with self.db() as c:
            return c.execute('SELECT count(*) FROM profiles').fetchone()[0]

    @staticmethod
    def event(c, action, row):
        c.execute('INSERT INTO events(action,profile_id,profile_name) VALUES(?,?,?)',
                  (action, row['id'], row['name']))
        c.execute('DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 500)')

    def save(self, body, profile_id=None):
        try:
            with self.db() as c:
                if profile_id is None:
                    cursor = c.execute('INSERT INTO profiles(name,username,enabled) VALUES(?,?,?)',
                                       (body.name, body.username, int(body.enabled)))
                    profile_id = cursor.lastrowid
                    action = 'created'
                else:
                    cursor = c.execute('UPDATE profiles SET name=?,username=?,enabled=? WHERE id=?',
                                       (body.name, body.username, int(body.enabled), profile_id))
                    if not cursor.rowcount:
                        raise HTTPException(404, 'Профиль не найден')
                    action = 'updated'
                row = c.execute('SELECT * FROM profiles WHERE id=?', (profile_id,)).fetchone()
                self.event(c, action, row)
                return self.public(row)
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'Профиль с таким username уже существует') from None

    def delete(self, profile_id):
        with self.db() as c:
            row = c.execute('SELECT * FROM profiles WHERE id=?', (profile_id,)).fetchone()
            if row is None:
                raise HTTPException(404, 'Профиль не найден')
            c.execute('DELETE FROM profiles WHERE id=?', (profile_id,))
            self.event(c, 'deleted', row)

    def events(self):
        with self.db() as c:
            return [dict(r) for r in c.execute('SELECT * FROM events ORDER BY id DESC LIMIT 100')]


def profile_router(owner, get_store):
    router = APIRouter(prefix='/api', dependencies=[Depends(owner)])

    @router.get('/profiles')
    def profiles(response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.list()

    @router.post('/profiles', status_code=201)
    def create(body: ProfileInput, response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.save(body)

    @router.put('/profiles/{profile_id}')
    def update(profile_id: int, body: ProfileInput, response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.save(body, profile_id)

    @router.delete('/profiles/{profile_id}', status_code=204)
    def remove(profile_id: int, store=Depends(get_store)):
        store.delete(profile_id)
        return Response(status_code=204, headers={'Cache-Control': 'no-store'})

    @router.get('/events')
    def events(response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return store.events()

    return router

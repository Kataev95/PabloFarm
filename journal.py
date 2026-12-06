"""Read-only unified journal of local application events."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response


def timestamp(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def journal_state(store):
    items = []

    def add(source, ident, at, status, title, detail):
        items.append({'id': source + ':' + str(ident), 'source': source,
                      'at': timestamp(at), 'status': status,
                      'title': title, 'detail': detail})

    with store.db() as c:
        c.execute('BEGIN')
        for r in c.execute('SELECT * FROM events ORDER BY id DESC LIMIT 500'):
            label = {'created':'Добавлен', 'updated':'Изменён', 'deleted':'Удалён'}.get(r['action'], 'Изменение')
            add('profiles', r['id'], r['created_at'], 'info',
                label + ' профиль', r['profile_name'])
        for r in c.execute('SELECT * FROM maintenance_runs ORDER BY id DESC LIMIT 500'):
            status = {'ok':'success', 'error':'error', 'skipped':'info'}.get(r['status'], 'unknown')
            notice = {'sent':'Уведомление отправлено', 'failed':'Уведомление не доставлено',
                      'limited':'Уведомление ограничено по частоте', 'not_needed':'Без уведомления'}.get(r['notification'], '')
            if r['notification'] == 'failed':
                status = 'error'
            add('maintenance', r['id'], r['created_at'], status, 'Диагностика системы',
                r['detail'] + (' · ' + notice if notice else ''))
        for r in c.execute('SELECT * FROM channel_posts ORDER BY created_at DESC, rowid DESC LIMIT 500'):
            status = {'sent':'success','failed':'error','disabled':'info','pending':'unknown'}.get(r['notification'], 'unknown')
            notice = {'sent':'Уведомление отправлено','failed':'Ошибка доставки','disabled':'Уведомления выключены','pending':'Отправка не подтверждена'}.get(r['notification'], '')
            add('channels', r['chat_id'] + ':' + str(r['message_id']), r['created_at'], status,
                'Новая публикация · ' + r['title'], 'Пост №' + str(r['message_id']) + ' · ' + notice)
        for r in c.execute('SELECT * FROM scheduled_runs ORDER BY id DESC LIMIT 500'):
            status = {'done':'success','error':'error','cancelled':'cancelled','unknown':'unknown'}.get(r['status'], 'unknown')
            add('scheduler', r['id'], r['at'], status, 'Задача №' + str(r['task_id']), r['detail'])
        counts = {
            'profiles': c.execute('SELECT count(*) FROM profiles').fetchone()[0],
            'channels': c.execute('SELECT count(*) FROM monitored_channels').fetchone()[0],
            'pending_tasks': c.execute("SELECT count(*) FROM scheduled_tasks WHERE status='pending'").fetchone()[0]
        }
    items.sort(key=lambda i: (i['at'], i['id']), reverse=True)
    stats = {'total':len(items), 'success':0, 'error':0, 'unknown':0, 'cancelled':0, 'info':0}
    for item in items:
        stats[item['status']] += 1
    return {'events': items, 'stats': stats, 'counts': counts}


def journal_router(owner, get_store):
    router = APIRouter(prefix='/api/journal', dependencies=[Depends(owner)])

    @router.get('')
    def state(response: Response, store=Depends(get_store)):
        response.headers['Cache-Control'] = 'no-store'
        return journal_state(store)

    return router

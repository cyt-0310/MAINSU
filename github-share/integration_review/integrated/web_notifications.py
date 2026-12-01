"""In-app notifications for signed-in users (Neon only)."""
from threading import Lock
from uuid import UUID

from starlette.concurrency import run_in_threadpool
from starlette.routing import Route

import web_postgres as pg
from web_accounts import response

ADMIN_REASON_PREFIX = '管理者調整：'
schema_lock = Lock()
schema_ready = False


def ensure_schema():
    """Create the table once and turn earlier admin point adjustments into notifications."""
    global schema_ready
    if schema_ready:
        return
    with schema_lock:
        if schema_ready:
            return
        with pg.connect() as conn:
            conn.execute(
                'CREATE TABLE IF NOT EXISTS public.user_notifications ('
                ' id uuid PRIMARY KEY DEFAULT gen_random_uuid(),'
                ' user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,'
                ' kind text NOT NULL,'
                ' title text NOT NULL,'
                ' body text,'
                ' point_transaction_id uuid UNIQUE REFERENCES public.point_transactions(id) ON DELETE SET NULL,'
                ' created_at timestamptz NOT NULL DEFAULT now(),'
                ' read_at timestamptz)'
            )
            conn.execute('CREATE INDEX IF NOT EXISTS user_notifications_user_created '
                         'ON public.user_notifications (user_id, created_at DESC)')
            for row in conn.execute(
                'SELECT t.id, t.user_id, t.delta, t.reason, t.created_at FROM public.point_transactions t '
                'WHERE t.granted_by IS NOT NULL AND NOT EXISTS '
                '(SELECT 1 FROM public.user_notifications n WHERE n.point_transaction_id=t.id)'
            ).fetchall():
                add_point_notice(conn, row['user_id'], row['id'], row['delta'],
                                 row['reason'].removeprefix(ADMIN_REASON_PREFIX), row['created_at'])
        schema_ready = True


def add_notice(conn, user_id, kind, title, body=None):
    conn.execute('INSERT INTO public.user_notifications (user_id, kind, title, body) VALUES (%s, %s, %s, %s)',
                 (user_id, kind, title, body))


def notify_admins(conn, kind, title, body=None):
    for row in conn.execute('SELECT id FROM public.users WHERE is_admin').fetchall():
        add_notice(conn, row['id'], kind, title, body)


def add_point_notice(conn, user_id, transaction_id, delta, note, created_at=None):
    title = f'管理者幫你加了 {delta} 點' if delta > 0 else f'管理者扣除了你 {-delta} 點'
    conn.execute(
        'INSERT INTO public.user_notifications (user_id, kind, title, body, point_transaction_id, created_at) '
        'VALUES (%s, %s, %s, %s, %s, COALESCE(%s, now())) ON CONFLICT (point_transaction_id) DO NOTHING',
        (user_id, 'points', title, f'原因：{note}' if note else None, transaction_id, created_at),
    )


def listing(user_id):
    ensure_schema()
    with pg.connect() as conn:
        rows = conn.execute(
            'SELECT id, kind, title, body, created_at, read_at FROM public.user_notifications '
            'WHERE user_id=%s ORDER BY created_at DESC LIMIT 30', (user_id,),
        ).fetchall()
        unread = conn.execute('SELECT count(*) AS n FROM public.user_notifications WHERE user_id=%s AND read_at IS NULL',
                              (user_id,)).fetchone()['n']
    return {'unread': unread, 'items': [{
        'id': row['id'].hex, 'kind': row['kind'], 'title': row['title'], 'body': row['body'],
        'createdAt': row['created_at'].isoformat(), 'read': row['read_at'] is not None,
    } for row in rows]}


def mark_all_read(user_id):
    ensure_schema()
    with pg.connect() as conn:
        conn.execute('UPDATE public.user_notifications SET read_at=now() WHERE user_id=%s AND read_at IS NULL', (user_id,))
        # Keep the originally designed notifications table (deletion outcomes) in step with what the user has seen.
        if conn.execute("SELECT to_regclass('public.notifications') AS t").fetchone()['t']:
            conn.execute('UPDATE public.notifications SET read_at=greatest(now(), created_at) '
                         'WHERE user_id=%s AND read_at IS NULL', (user_id,))
    return {'unread': 0}


def mark_notice_read(user_id, notice_id):
    ensure_schema()
    with pg.connect() as conn:
        conn.execute('UPDATE public.user_notifications SET read_at=now() '
                     'WHERE user_id=%s AND id=%s AND read_at IS NULL', (user_id, notice_id))


async def notifications_endpoint(request):
    user = pg.owner.get()
    if user is None:
        return response({'unread': 0, 'items': []})
    user_id = UUID(str(user))
    if request.path_params.get('notice_id'):
        try:
            notice_id = UUID(request.path_params['notice_id'])
        except ValueError:
            return response({'error': '找不到這筆通知。'}, 404)
        await run_in_threadpool(mark_notice_read, user_id, notice_id)
        return response({'ok': True})
    if request.method == 'POST':
        return response(await run_in_threadpool(mark_all_read, user_id))
    return response(await run_in_threadpool(listing, user_id))


routes = [
    Route('/api/notifications', notifications_endpoint, methods=['GET']),
    Route('/api/notifications/read', notifications_endpoint, methods=['POST']),
    Route('/api/notifications/{notice_id}/read', notifications_endpoint, methods=['POST']),
]

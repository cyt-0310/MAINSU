"""Requests to become an administrator: a user applies in 帳號設定, an administrator approves or rejects (Neon only)."""
import logging
from threading import Lock
from uuid import UUID

from starlette.concurrency import run_in_threadpool
from starlette.routing import Route

import web_postgres as pg
from web_accounts import COOKIE, response
from web_admin import Forbidden, require_admin
from web_notifications import add_notice, ensure_schema as ensure_notifications, notify_admins

log = logging.getLogger(__name__)
schema_lock = Lock()
schema_ready = False


def ensure_schema():
    global schema_ready
    if schema_ready:
        return
    with schema_lock:
        if schema_ready:
            return
        ensure_notifications()
        with pg.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('mainsu:admin-request-schema', 0))")
            conn.execute(
                'CREATE TABLE IF NOT EXISTS public.admin_role_requests ('
                ' id uuid PRIMARY KEY DEFAULT gen_random_uuid(),'
                ' user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,'
                " reason text NOT NULL CHECK (length(btrim(reason)) > 0),"
                " status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),"
                ' admin_note text,'
                ' requested_at timestamptz NOT NULL DEFAULT now(),'
                ' handled_by uuid REFERENCES public.users(id) ON DELETE SET NULL,'
                ' handled_at timestamptz,'
                " CHECK ((status = 'pending') = (handled_at IS NULL)))"
            )
            conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS admin_role_requests_one_pending '
                         "ON public.admin_role_requests (user_id) WHERE status = 'pending'")
        schema_ready = True


def row_view(row):
    return {
        'id': row['id'].hex, 'reason': row['reason'], 'status': row['status'], 'adminNote': row['admin_note'],
        'requestedAt': row['requested_at'].isoformat(),
        'handledAt': row['handled_at'].isoformat() if row['handled_at'] else None,
    }


# ---------- the applicant ----------

def own_request(user_id):
    ensure_schema()
    with pg.connect() as conn:
        row = conn.execute('SELECT * FROM public.admin_role_requests WHERE user_id=%s '
                           'ORDER BY requested_at DESC LIMIT 1', (user_id,)).fetchone()
    return {'request': row_view(row) if row else None}


def create_request(user_id, body):
    ensure_schema()
    reason = body.get('reason')
    reason = reason.strip() if isinstance(reason, str) else ''
    if not 2 <= len(reason) <= 500:
        raise ValueError('請填寫申請原因（2 到 500 字）。')
    with pg.connect() as conn:
        user = conn.execute('SELECT display_name, email, is_admin FROM public.users WHERE id=%s', (user_id,)).fetchone()
        if user is None:
            raise LookupError
        if user['is_admin']:
            raise ValueError('你已經是管理者了，請重新整理頁面。')
        row = conn.execute(
            'INSERT INTO public.admin_role_requests (user_id, reason) VALUES (%s,%s) '
            "ON CONFLICT (user_id) WHERE status = 'pending' DO NOTHING RETURNING *", (user_id, reason),
        ).fetchone()
        if row is None:
            raise FileExistsError
        notify_admins(conn, 'admin_request', f"{user['display_name'] or user['email']} 申請成為管理者", f'原因：{reason}')
    return {'request': row_view(row)}


async def applicant_endpoint(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
    user = pg.owner.get()
    if user is None:
        return response({'error': '申請成為管理者需要連線到資料庫。'}, 503)
    user_id = UUID(str(user))
    try:
        if request.method == 'GET':
            return response(await run_in_threadpool(own_request, user_id))
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('資料格式不正確。')
        return response(await run_in_threadpool(create_request, user_id, body), 201)
    except LookupError:
        return response({'error': '找不到這個帳號。'}, 404)
    except FileExistsError:
        return response({'error': '你已經送出申請，請等待管理者審核。'}, 409)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)


# ---------- administrators ----------

def all_requests():
    ensure_schema()
    with pg.connect() as conn:
        rows = conn.execute(
            'SELECT r.*, u.display_name, u.email, u.is_admin, h.display_name AS handler '
            'FROM public.admin_role_requests r JOIN public.users u ON u.id=r.user_id '
            'LEFT JOIN public.users h ON h.id=r.handled_by '
            "ORDER BY (r.status = 'pending') DESC, r.requested_at DESC LIMIT 200"
        ).fetchall()
    return [{**row_view(row), 'userId': row['user_id'].hex, 'userName': row['display_name'], 'email': row['email'],
             'isAdmin': bool(row['is_admin']), 'handledBy': row['handler']} for row in rows]


def handle_request(admin_id, request_id, body):
    ensure_schema()
    approve, note = body.get('approve'), str(body.get('note', '')).strip()
    if not isinstance(approve, bool):
        raise ValueError('資料格式不正確。')
    if len(note) > 500:
        raise ValueError('說明最多 500 字。')
    if not approve and not note:
        raise ValueError('不同意時，請填寫說明讓申請人知道原因。')
    with pg.connect() as conn:
        row = conn.execute('SELECT * FROM public.admin_role_requests WHERE id=%s FOR UPDATE', (request_id,)).fetchone()
        if row is None:
            raise LookupError
        if row['status'] != 'pending':
            raise ValueError('這筆申請已經處理過了。')
        conn.execute(
            'UPDATE public.admin_role_requests SET status=%s, admin_note=%s, handled_by=%s, handled_at=now() WHERE id=%s',
            ('approved' if approve else 'rejected', note or None, UUID(admin_id), request_id),
        )
        if approve:
            conn.execute('UPDATE public.users SET is_admin=true WHERE id=%s', (row['user_id'],))
            add_notice(conn, row['user_id'], 'admin_approved', '你已成為管理者',
                       '重新整理頁面後，左側欄會出現管理功能。' + (f'｜說明：{note}' if note else ''))
        else:
            add_notice(conn, row['user_id'], 'admin_rejected', '你的管理者申請未通過', f'管理者說明：{note}')
    return {'status': 'approved' if approve else 'rejected'}


async def admin_endpoint(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
    try:
        admin = await run_in_threadpool(require_admin, request.cookies.get(COOKIE, ''))
        if admin is None:
            return response({'error': '請先登入。'}, 401)
        if request.method == 'GET':
            return response({'requests': await run_in_threadpool(all_requests)})
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('資料格式不正確。')
        request_id = UUID(request.path_params['request_id'])
        return response(await run_in_threadpool(handle_request, admin['id'], request_id, body))
    except Forbidden as error:
        return response({'error': str(error)}, 403)
    except LookupError:
        return response({'error': '找不到這筆申請。'}, 404)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)
    except Exception:
        log.exception('Could not handle the administrator role request')
        return response({'error': '處理失敗，請稍後再試。'}, 500)


routes = [
    Route('/api/admin-requests', applicant_endpoint, methods=['GET', 'POST']),
    Route('/api/admin/role-requests', admin_endpoint, methods=['GET']),
    Route('/api/admin/role-requests/{request_id}', admin_endpoint, methods=['POST']),
]

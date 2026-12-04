"""Paid plan lifecycle (Neon only).

- An administrator adding points makes the account paid (web_admin.adjust_points).
- When a paid account has no points left, the web app asks whether to buy more:
  yes keeps the paid plan and tells the administrators (users.topup_requested_at);
  no switches the account back to the free plan. Interviews and portfolios are kept either way.
"""
from threading import Lock
from uuid import UUID

from starlette.concurrency import run_in_threadpool
from starlette.routing import Route

import web_postgres as pg
from web_accounts import response
from web_notifications import ensure_schema as ensure_notifications, notify_admins

schema_lock = Lock()
schema_ready = False


def ensure_schema():
    global schema_ready
    if schema_ready:
        return
    with schema_lock:
        if schema_ready:
            return
        with pg.connect() as conn:
            conn.execute('ALTER TABLE public.users ADD COLUMN IF NOT EXISTS topup_requested_at timestamptz')
            # Points added before this rule existed left some free accounts holding points; they are paid.
            conn.execute("UPDATE public.users SET plan_tier='paid' "
                         "WHERE plan_tier='free' AND point_balance > 0 AND NOT is_admin")
        schema_ready = True


def choose(user_id, body):
    renew = body.get('renew')
    if not isinstance(renew, bool):
        raise ValueError('資料格式不正確。')
    ensure_schema()
    ensure_notifications()
    with pg.connect() as conn:
        user = conn.execute('SELECT display_name, email, point_balance, plan_tier, is_admin FROM public.users '
                            'WHERE id=%s FOR UPDATE', (user_id,)).fetchone()
        if user is None:
            raise LookupError
        if user['is_admin'] or user['plan_tier'] != 'paid' or user['point_balance'] > 0:
            raise ValueError('目前的方案不需要這個選擇，請重新整理頁面。')
        # Asked only after every unfinished interview is completed or given up (as listed on the dashboard).
        if conn.execute("SELECT 1 FROM public.interview_sessions WHERE user_id=%s AND status<>'completed' "
                        "AND mode='personalized' AND web_record IS NOT NULL LIMIT 1", (user_id,)).fetchone():
            raise ValueError('你還有未完成的面試，請先完成或放棄後再選擇。')
        if renew:
            conn.execute('UPDATE public.users SET topup_requested_at=now() WHERE id=%s', (user_id,))
            notify_admins(conn, 'topup_request', f"{user['display_name'] or user['email']} 申請續購點數",
                          '點數已用完，使用者選擇續購。加點後會維持付費版。')
        else:
            conn.execute("UPDATE public.users SET plan_tier='free', topup_requested_at=NULL WHERE id=%s", (user_id,))
    return {'planTier': 'paid' if renew else 'free', 'topupRequested': renew}


async def renewal_endpoint(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
    user = pg.owner.get()
    if user is None:
        return response({'error': '方案設定需要連線到資料庫。'}, 503)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('資料格式不正確。')
        return response(await run_in_threadpool(choose, UUID(str(user)), body))
    except LookupError:
        return response({'error': '找不到這個帳號。'}, 404)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)


routes = [Route('/api/plan-renewal', renewal_endpoint, methods=['POST'])]

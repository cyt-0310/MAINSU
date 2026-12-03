"""Administrator tools: account overview, point adjustments and admin roles (Neon only)."""
from uuid import UUID, uuid4

from starlette.concurrency import run_in_threadpool
from starlette.routing import Route

import web_postgres as pg
from web_accounts import COOKIE, auth, response


class Forbidden(Exception):
    pass


def require_admin(token):
    if not pg.enabled():
        raise Forbidden('管理後台需要連線到 Neon 資料庫。')
    account = auth(token)
    if not account:
        return None
    with pg.connect() as conn:
        row = conn.execute('SELECT is_admin FROM public.users WHERE id=%s', (UUID(account['id']),)).fetchone()
    if not row or not row['is_admin']:
        raise Forbidden('只有管理者可以使用此功能。')
    return account


def user_rows():
    from web_plan import ensure_schema as ensure_plan_schema

    ensure_plan_schema()
    with pg.connect() as conn:
        rows = conn.execute(
            'SELECT u.id, u.display_name, u.email, u.created_at, u.point_balance, u.is_admin, u.plan_tier, '
            'u.topup_requested_at, '
            '(u.password_hash IS NULL) AS no_password, '
            "(SELECT count(*) FROM public.interview_sessions s WHERE s.user_id=u.id) AS interviews, "
            "(SELECT count(*) FROM public.interview_sessions s WHERE s.user_id=u.id AND s.status='completed') "
            'AS completed_interviews, '
            '(SELECT count(DISTINCT portfolio_key) FROM public.web_portfolio_files f WHERE f.owner=u.id) AS portfolios, '
            '(SELECT max(started_at) FROM public.interview_sessions s WHERE s.user_id=u.id) AS last_interview '
            'FROM public.users u ORDER BY u.created_at',
        ).fetchall()
    return [{
        'id': row['id'].hex, 'name': row['display_name'], 'email': row['email'],
        'createdAt': row['created_at'].isoformat() if row['created_at'] else None,
        'pointBalance': row['point_balance'], 'isAdmin': bool(row['is_admin']),
        'canLogin': not row['no_password'], 'interviews': row['interviews'],
        'planTier': row['plan_tier'],
        'topupRequestedAt': row['topup_requested_at'].isoformat() if row['topup_requested_at'] else None,
        'completedInterviews': row['completed_interviews'], 'portfolios': row['portfolios'],
        'lastInterview': row['last_interview'].isoformat() if row['last_interview'] else None,
    } for row in rows]


def point_history(user_id):
    with pg.connect() as conn:
        rows = conn.execute(
            'SELECT t.delta, t.balance_after, t.reason, t.created_at, g.display_name AS granted_by '
            'FROM public.point_transactions t LEFT JOIN public.users g ON g.id=t.granted_by '
            'WHERE t.user_id=%s ORDER BY t.created_at DESC LIMIT 100', (user_id,),
        ).fetchall()
    return [{'delta': row['delta'], 'balanceAfter': row['balance_after'], 'reason': row['reason'],
             'createdAt': row['created_at'].isoformat(), 'grantedBy': row['granted_by']} for row in rows]


def user_interviews(user_id):
    """All interviews of one account, in the same shape the account's own history uses."""
    from web_interviews import view

    sessions = []
    for row in pg.interviews(user_id):
        record = row['record']
        try:
            item = view(record) if 'snapshot' in record else dict(record)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        item.setdefault('finished', row['finished'])
        item['updatedAt'] = row['updated_at'].isoformat()
        sessions.append(item)
    return sessions


def adjust_points(admin_id, user_id, body):
    delta, note = body.get('delta'), str(body.get('reason', '')).strip()
    if type(delta) is not int or delta == 0 or abs(delta) > 10000:
        raise ValueError('請輸入 -10000 到 10000 之間、不為 0 的整數點數。')
    if not 1 <= len(note) <= 100:
        raise ValueError('請填寫 1 到 100 字的調整原因。')
    from web_notifications import ADMIN_REASON_PREFIX, add_point_notice, ensure_schema
    from web_plan import ensure_schema as ensure_plan_schema

    ensure_schema()
    ensure_plan_schema()
    transaction_id = uuid4()
    with pg.connect() as conn:
        # Adding points makes the account paid and answers any pending top-up request.
        row = conn.execute(
            'UPDATE public.users SET point_balance=point_balance+%s, '
            "plan_tier=CASE WHEN %s > 0 THEN 'paid' ELSE plan_tier END, "
            'topup_requested_at=CASE WHEN %s > 0 THEN NULL ELSE topup_requested_at END '
            'WHERE id=%s AND point_balance+%s >= 0 AND NOT is_admin '
            'RETURNING point_balance, plan_tier', (delta, delta, delta, user_id, delta),
        ).fetchone()
        if row is None:
            target = conn.execute('SELECT is_admin FROM public.users WHERE id=%s', (user_id,)).fetchone()
            if target and target['is_admin']:
                raise ValueError('管理者帳號沒有點數，不需要加點或扣點。')
            if target:
                raise ValueError('扣點後餘額不可小於 0。')
            raise LookupError
        conn.execute(
            'INSERT INTO public.point_transactions '
            '(id,user_id,delta,balance_after,reason,reference_key,granted_by) VALUES (%s,%s,%s,%s,%s,%s,%s)',
            (transaction_id, user_id, delta, row['point_balance'], f'{ADMIN_REASON_PREFIX}{note}',
             f'admin:{admin_id}:{uuid4()}', UUID(admin_id)),
        )
        add_point_notice(conn, user_id, transaction_id, delta, note)
    return {'pointBalance': row['point_balance'], 'planTier': row['plan_tier']}


def set_admin(admin_id, user_id, body):
    value = body.get('isAdmin')
    if not isinstance(value, bool):
        raise ValueError('資料格式不正確。')
    if user_id == UUID(admin_id) and not value:
        raise ValueError('不能移除自己的管理者權限。')
    with pg.connect() as conn:
        if conn.execute('UPDATE public.users SET is_admin=%s WHERE id=%s', (value, user_id)).rowcount != 1:
            raise LookupError
    return {'isAdmin': value}


async def admin_endpoint(request):
    try:
        admin = await run_in_threadpool(require_admin, request.cookies.get(COOKIE, ''))
        if admin is None:
            return response({'error': '請先登入。'}, 401)
        target = request.path_params.get('user_id')
        if target is None:
            return response({'users': await run_in_threadpool(user_rows)})
        user_id = UUID(target)
        action = request.path_params.get('action')
        if action == 'points' and request.method == 'GET':
            return response({'history': await run_in_threadpool(point_history, user_id)})
        if action == 'interviews' and request.method == 'GET':
            return response({'interviews': await run_in_threadpool(user_interviews, user_id)})
        # web_deletions imports this module, so its functions are imported here.
        from web_deletions import admin_delete, user_portfolios
        if action == 'portfolios' and request.method == 'GET':
            return response({'portfolios': await run_in_threadpool(user_portfolios, user_id)})
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('資料格式不正確。')
        if action == 'portfolios' and request.method == 'POST':
            return response(await run_in_threadpool(admin_delete, admin['id'], user_id, body))
        if action == 'points' and request.method == 'POST':
            return response(await run_in_threadpool(adjust_points, admin['id'], user_id, body))
        if action == 'role' and request.method == 'POST':
            return response(await run_in_threadpool(set_admin, admin['id'], user_id, body))
        return response({'error': '找不到此操作。'}, 404)
    except Forbidden as error:
        return response({'error': str(error)}, 403)
    except LookupError:
        return response({'error': '找不到這個使用者或備審資料，請重新整理。'}, 404)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)


routes = [
    Route('/api/admin/users', admin_endpoint, methods=['GET']),
    Route('/api/admin/users/{user_id}/{action}', admin_endpoint, methods=['GET', 'POST']),
]

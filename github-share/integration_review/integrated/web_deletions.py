"""Portfolio deletion requests: students ask with a reason, administrators approve or reject (Neon only)."""
from datetime import datetime, timedelta, timezone
import gzip
from hashlib import sha256
import json
import re
import shutil
from threading import Lock
from uuid import UUID

from starlette.concurrency import run_in_threadpool
from starlette.routing import Route

import web_postgres as pg
from web_accounts import COOKIE, DATA, response
from web_admin import Forbidden, require_admin
from web_notifications import add_notice, ensure_schema as ensure_notifications, notify_admins

KEY = re.compile(r'[a-f0-9]{64}')
IN_PROGRESS = ('queued', 'parsing', 'analyzing')
# Another computer reports analysis progress every minute; after this long it counts as interrupted.
STALE_PROGRESS = timedelta(minutes=15)
# users.portfolio_self_delete_count counts approved deletions and is capped at this many by a CHECK.
DELETE_LIMIT = 3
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
            conn.execute('ALTER TABLE public.users ADD COLUMN IF NOT EXISTS portfolio_self_delete_count integer '
                         f'NOT NULL DEFAULT 0 CHECK (portfolio_self_delete_count BETWEEN 0 AND {DELETE_LIMIT})')
            conn.execute(
                'CREATE TABLE IF NOT EXISTS public.web_portfolio_deletion_requests ('
                ' id uuid PRIMARY KEY DEFAULT gen_random_uuid(),'
                ' user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,'
                " school_key text NOT NULL CHECK (school_key ~ '^[a-f0-9]{64}$'),"
                ' school text NOT NULL,'
                ' department text NOT NULL,'
                " reason text NOT NULL CHECK (length(btrim(reason)) > 0),"
                " status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),"
                ' admin_note text,'
                ' requested_at timestamptz NOT NULL DEFAULT now(),'
                ' handled_by uuid REFERENCES public.users(id) ON DELETE SET NULL,'
                ' handled_at timestamptz,'
                ' result jsonb,'
                " CHECK ((status = 'pending') = (handled_at IS NULL)))"
            )
            conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS web_portfolio_deletion_one_pending '
                         "ON public.web_portfolio_deletion_requests (user_id, school_key) WHERE status = 'pending'")
            if mirror_enabled(conn):
                widen_original_schema(conn)
                backfill_mirror(conn)
        schema_ready = True


# ---------- mirror into the originally designed tables ----------
# public.portfolio_deletion_requests and public.notifications predate this feature. Every web request is
# copied there under the same id, so either table can be queried. Their CHECKs only lacked a "rejected" outcome.

def mirror_enabled(conn):
    row = conn.execute("SELECT to_regclass('public.portfolio_deletion_requests') AS r, "
                       "to_regclass('public.notifications') AS n").fetchone()
    return bool(row['r'] and row['n'])


def widen_original_schema(conn):
    checks = {row['conname']: row['d'] for row in conn.execute(
        "SELECT conname, pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE contype='c' AND conname IN "
        "('portfolio_deletion_requests_status_check', 'notifications_type_check')").fetchall()}
    if 'rejected' not in checks.get('portfolio_deletion_requests_status_check', ''):
        conn.execute('ALTER TABLE public.portfolio_deletion_requests '
                     'DROP CONSTRAINT IF EXISTS portfolio_deletion_requests_status_check, '
                     'ADD CONSTRAINT portfolio_deletion_requests_status_check CHECK '
                     "(status IN ('pending', 'processing', 'completed', 'failed', 'rejected'))")
    if 'portfolio_deletion_rejected' not in checks.get('notifications_type_check', ''):
        conn.execute('ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_type_check, '
                     'ADD CONSTRAINT notifications_type_check CHECK '
                     "(type IN ('portfolio_deletion_completed', 'portfolio_deletion_rejected'))")


def ensure_application(conn, user_id, school, department):
    conn.execute('INSERT INTO public.departments (school_name, department_name) VALUES (%s, %s) '
                 'ON CONFLICT (school_name, department_name) DO NOTHING', (school, department))
    conn.execute('INSERT INTO public.applications (user_id, department_id) SELECT %s, id FROM public.departments '
                 'WHERE school_name=%s AND department_name=%s ON CONFLICT (user_id, department_id) DO NOTHING',
                 (user_id, school, department))
    return conn.execute(
        'SELECT a.id FROM public.applications a JOIN public.departments d ON d.id=a.department_id '
        'WHERE a.user_id=%s AND d.school_name=%s AND d.department_name=%s', (user_id, school, department),
    ).fetchone()['id']


def mirror_target(conn, user_id, key):
    """The analysed portfolio's id when this school has one and no other request holds it, else a stable per-school id."""
    record = manifest(conn, user_id, key)
    fingerprint = identity(conn, user_id, key, record) if record else None
    if fingerprint:
        portfolio_id = pg.portfolio_key(user_id, fingerprint)
        busy = conn.execute("SELECT 1 FROM public.portfolio_deletion_requests WHERE target_portfolio_id=%s "
                            "AND status IN ('pending', 'processing')", (portfolio_id,)).fetchone()
        if not busy and conn.execute('SELECT 1 FROM public.portfolios WHERE id=%s', (portfolio_id,)).fetchone():
            return portfolio_id
    return pg.portfolio_key(user_id, f'school:{key}')


def mirror_created(conn, row):
    conn.execute(
        'INSERT INTO public.portfolio_deletion_requests '
        '(id, user_id, application_id, target_portfolio_id, method, reason, status, requested_at) '
        "VALUES (%s, %s, %s, %s, 'self_service', %s, 'pending', %s) ON CONFLICT (id) DO NOTHING",
        (row['id'], row['user_id'], ensure_application(conn, row['user_id'], row['school'], row['department']),
         mirror_target(conn, row['user_id'], row['school_key']), row['reason'], row['requested_at']),
    )


def mirror_handled(conn, row):
    approved = row['status'] == 'approved'
    conn.execute(
        'UPDATE public.portfolio_deletion_requests SET status=%s, handled_by=%s, completed_at=%s WHERE id=%s',
        ('completed' if approved else 'rejected', row['handled_by'], row['handled_at'] if approved else None, row['id']),
    )
    conn.execute(
        'INSERT INTO public.notifications (user_id, deletion_request_id, type, created_at) VALUES (%s, %s, %s, %s) '
        'ON CONFLICT (deletion_request_id) DO NOTHING',
        (row['user_id'], row['id'], 'portfolio_deletion_completed' if approved else 'portfolio_deletion_rejected',
         row['handled_at']),
    )


def backfill_mirror(conn):
    for row in conn.execute(
        'SELECT w.* FROM public.web_portfolio_deletion_requests w WHERE NOT EXISTS '
        '(SELECT 1 FROM public.portfolio_deletion_requests p WHERE p.id=w.id) ORDER BY w.requested_at'
    ).fetchall():
        mirror_created(conn, row)
        if row['status'] != 'pending':
            mirror_handled(conn, row)


def namespaced(user_id, key):
    return f'{UUID(str(user_id))}:{key}'


def read_file(conn, portfolio_key, path):
    row = conn.execute('SELECT data, gzipped FROM public.web_portfolio_files WHERE portfolio_key=%s AND path=%s',
                       (portfolio_key, path)).fetchone()
    if row is None:
        return None
    return gzip.decompress(row['data']) if row['gzipped'] else bytes(row['data'])


def write_json_file(conn, user_id, portfolio_key, path, payload):
    data = json.dumps(payload, ensure_ascii=False).encode()
    compressed = gzip.compress(data, compresslevel=3)
    gzipped = len(compressed) < len(data)
    conn.execute(
        'UPDATE public.web_portfolio_files SET data=%s, gzipped=%s, size=%s, updated_at=clock_timestamp() '
        'WHERE portfolio_key=%s AND path=%s AND owner=%s',
        (compressed if gzipped else data, gzipped, len(data), portfolio_key, path, user_id),
    )


def manifest(conn, user_id, key):
    data = read_file(conn, namespaced(user_id, key), 'submission.json')
    return json.loads(data) if data is not None else None


def submissions(conn, user_id):
    rows = conn.execute("SELECT portfolio_key FROM public.web_portfolio_files WHERE owner=%s AND path='submission.json'",
                        (user_id,)).fetchall()
    keys = [row['portfolio_key'].rsplit(':', 1)[-1] for row in rows]
    return {key: manifest(conn, user_id, key) for key in keys if KEY.fullmatch(key)}


def identity(conn, user_id, key, record):
    """Same fingerprint as question_rotation.portfolio_identity, computed from the stored PDFs."""
    digests = set()
    for entry in record.get('files', []):
        source = entry.get('source') or {'portfolio': key, 'file': entry['id']}
        data = read_file(conn, namespaced(user_id, source['portfolio']), f"{source['file']}.pdf")
        if data is None:
            return None
        digests.add(sha256(data).hexdigest())
    return sha256('|'.join(sorted(digests)).encode()).hexdigest() if digests else None


def cache_dir(user_id, key):
    return DATA / 'postgres_cache' / str(UUID(str(user_id))).replace('-', '') / 'portfolios' / key


def analysis_running(conn, user_id, key):
    from web_portfolios import JOBS, LOCK

    with LOCK:
        job = JOBS.get(cache_dir(user_id, key))
        if job is not None and not job.done():
            return True
    row = conn.execute("SELECT data, gzipped, updated_at FROM public.web_portfolio_files "
                       "WHERE portfolio_key=%s AND path='status.json'", (namespaced(user_id, key),)).fetchone()
    if row is None:
        return False
    status = json.loads(gzip.decompress(row['data']) if row['gzipped'] else bytes(row['data'])).get('status')
    return status in IN_PROGRESS and datetime.now(timezone.utc) - row['updated_at'] < STALE_PROGRESS


def delete_analysis(conn, portfolio_id):
    """Delete parsed documents, events and retrieval chunks; keep them if anything else still refers to them."""
    from psycopg.errors import ForeignKeyViolation

    try:
        with conn.transaction():
            conn.execute('DELETE FROM public.retrieval_chunks WHERE portfolio_id=%s', (portfolio_id,))
            conn.execute('DELETE FROM public.event_sources WHERE event_id IN '
                         '(SELECT id FROM public.events WHERE portfolio_id=%s)', (portfolio_id,))
            conn.execute('DELETE FROM public.event_sources WHERE block_id IN (SELECT b.id FROM public.document_blocks b '
                         'JOIN public.documents d ON d.id=b.document_id WHERE d.portfolio_id=%s)', (portfolio_id,))
            conn.execute('DELETE FROM public.events WHERE portfolio_id=%s', (portfolio_id,))
            conn.execute('DELETE FROM public.document_blocks WHERE document_id IN '
                         '(SELECT id FROM public.documents WHERE portfolio_id=%s)', (portfolio_id,))
            conn.execute('DELETE FROM public.documents WHERE portfolio_id=%s', (portfolio_id,))
            conn.execute('DELETE FROM public.portfolios WHERE id=%s', (portfolio_id,))
        return 'deleted'
    except ForeignKeyViolation:
        return 'kept_referenced'


def delete_portfolio(conn, user_id, key):
    """Remove one school's submission. PDFs it lends to the owner's other schools are copied to them first."""
    target = namespaced(user_id, key)
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (target,))
    all_records = submissions(conn, user_id)
    record = all_records.pop(key, None)
    if record is None:
        return {'filesDeleted': 0, 'alreadyGone': True}
    if analysis_running(conn, user_id, key):
        raise ValueError('這份備審正在分析中，請等分析結束（或中斷超過 15 分鐘）後再核准。')
    own_identity = identity(conn, user_id, key, record)

    # 1. Give borrowed PDFs (and their parsed text) to the other schools that reuse them.
    moved = []
    for other_key, other in all_records.items():
        if not other:
            continue
        changed = False
        for entry in other.get('files', []):
            source = entry.get('source')
            if not source or source.get('portfolio') != key:
                continue
            old, new = source['file'], entry['id']
            rows = conn.execute(
                'SELECT path, data, gzipped, size FROM public.web_portfolio_files '
                "WHERE portfolio_key=%s AND (path=%s OR path LIKE %s)",
                (target, f'{old}.pdf', f'parsed-{old}/%'),
            ).fetchall()
            for row in rows:
                path = f'{new}.pdf' if row['path'] == f'{old}.pdf' else f'parsed-{new}/' + row['path'].split('/', 1)[1]
                conn.execute(
                    'INSERT INTO public.web_portfolio_files (portfolio_key, owner, path, data, gzipped, size) '
                    'VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (portfolio_key, path) DO UPDATE SET data=EXCLUDED.data, '
                    'gzipped=EXCLUDED.gzipped, size=EXCLUDED.size, updated_at=clock_timestamp()',
                    (namespaced(user_id, other_key), user_id, path, row['data'], row['gzipped'], row['size']),
                )
            entry.pop('source')
            changed = True
        if changed:
            write_json_file(conn, user_id, namespaced(user_id, other_key), 'submission.json', other)
            moved.append(f"{other.get('school', '')} {other.get('department', '')}".strip())

    # 2. Parsed events and retrieval data, unless another school has the same PDFs or an interview used them.
    analysis = 'none'
    if own_identity:
        shared = any(other and identity(conn, user_id, other_key, other) == own_identity
                     for other_key, other in all_records.items())
        portfolio_id = pg.portfolio_key(user_id, own_identity)
        exists = conn.execute('SELECT 1 FROM public.portfolios WHERE id=%s', (portfolio_id,)).fetchone()
        used = conn.execute('SELECT count(*) AS n FROM public.interview_sessions WHERE portfolio_id=%s',
                            (portfolio_id,)).fetchone()['n']
        if not exists:
            analysis = 'none'
        elif shared:
            analysis = 'kept_shared'
        elif used:
            analysis = f'kept_used_by_{used}_interviews'
        else:
            analysis = delete_analysis(conn, portfolio_id)

    # 3. The submission itself: original PDFs, parsed files, prepared question bank and status.
    deleted = conn.execute('DELETE FROM public.web_portfolio_files WHERE portfolio_key=%s', (target,)).rowcount
    return {'filesDeleted': deleted, 'movedTo': moved, 'analysis': analysis}


def clear_local_cache(user_id, key):
    directory = cache_dir(user_id, key)
    shutil.rmtree(directory, ignore_errors=True)
    for path in [path for path in pg.portfolio_versions if directory in path.parents]:
        pg.portfolio_versions.pop(path, None)


def request_row(row):
    return {
        'id': row['id'].hex, 'portfolio': row['school_key'], 'school': row['school'], 'department': row['department'],
        'reason': row['reason'], 'status': row['status'], 'adminNote': row['admin_note'],
        'requestedAt': row['requested_at'].isoformat(),
        'handledAt': row['handled_at'].isoformat() if row['handled_at'] else None,
    }


# ---------- student side ----------

def usage(conn, user_id):
    row = conn.execute(
        'SELECT u.portfolio_self_delete_count AS used, (SELECT count(*) FROM public.web_portfolio_deletion_requests r '
        "WHERE r.user_id=u.id AND r.status='pending') AS pending FROM public.users u WHERE u.id=%s", (user_id,),
    ).fetchone()
    return {'used': row['used'], 'pending': row['pending'], 'limit': DELETE_LIMIT}


def own_requests(user_id):
    ensure_schema()
    with pg.connect() as conn:
        rows = conn.execute(
            'SELECT DISTINCT ON (school_key) * FROM public.web_portfolio_deletion_requests WHERE user_id=%s '
            'ORDER BY school_key, requested_at DESC', (user_id,),
        ).fetchall()
        return {'requests': [request_row(row) for row in rows], **usage(conn, user_id)}


def create_request(user_id, body):
    ensure_schema()
    key, reason = str(body.get('portfolio', '')), str(body.get('reason', '')).strip()
    if not KEY.fullmatch(key):
        raise LookupError
    if not 2 <= len(reason) <= 500:
        raise ValueError('請填寫刪除原因（2 到 500 字）。')
    with pg.connect() as conn:
        record = manifest(conn, user_id, key)
        if record is None:
            raise LookupError
        user = conn.execute('SELECT display_name FROM public.users WHERE id=%s FOR UPDATE', (user_id,)).fetchone()
        counts = usage(conn, user_id)
        if counts['used'] >= DELETE_LIMIT:
            raise ValueError(f'你已刪除過 {DELETE_LIMIT} 次備審資料，已達上限，無法再申請刪除。如有需要請聯絡管理者。')
        if counts['used'] + counts['pending'] >= DELETE_LIMIT:
            raise ValueError(f"每個帳號最多可刪除 {DELETE_LIMIT} 次備審。你已刪除 {counts['used']} 次，"
                             f"另有 {counts['pending']} 筆申請審核中，請等審核結果出來後再申請。")
        row = conn.execute(
            'INSERT INTO public.web_portfolio_deletion_requests (user_id, school_key, school, department, reason) '
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (user_id, school_key) WHERE status = 'pending' DO NOTHING RETURNING *",
            (user_id, key, record['school'], record['department'], reason),
        ).fetchone()
        if row is None:
            raise FileExistsError
        if mirror_enabled(conn):
            mirror_created(conn, row)
        notify_admins(conn, 'deletion_request', f"{user['display_name']} 申請刪除備審資料",
                      f"{record['school']} {record['department']}｜原因：{reason}")
    return request_row(row)


async def student_endpoint(request):
    user = pg.owner.get()
    if user is None:
        return response({'error': '備審刪除申請需要連線到資料庫。'}, 503)
    user_id = UUID(str(user))
    try:
        if request.method == 'GET':
            return response(await run_in_threadpool(own_requests, user_id))
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('資料格式不正確。')
        return response(await run_in_threadpool(create_request, user_id, body), 201)
    except LookupError:
        return response({'error': '找不到這份備審資料。'}, 404)
    except FileExistsError:
        return response({'error': '這份備審已送出刪除申請，請等待管理者審核。'}, 409)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)


# ---------- administrator side ----------

def all_requests():
    ensure_schema()
    with pg.connect() as conn:
        rows = conn.execute(
            'SELECT r.*, u.display_name, u.email, u.portfolio_self_delete_count AS used, h.display_name AS handler, '
            '(SELECT count(*) FROM public.web_portfolio_files f WHERE f.portfolio_key = '
            "r.user_id::text || ':' || r.school_key AND f.path LIKE '%.pdf' AND f.path NOT LIKE '%/%') AS pdfs "
            'FROM public.web_portfolio_deletion_requests r JOIN public.users u ON u.id=r.user_id '
            'LEFT JOIN public.users h ON h.id=r.handled_by '
            "ORDER BY (r.status = 'pending') DESC, r.requested_at DESC LIMIT 200"
        ).fetchall()
    return [{**request_row(row), 'userId': row['user_id'].hex, 'userName': row['display_name'],
             'email': row['email'], 'handledBy': row['handler'], 'pdfs': row['pdfs'],
             'deleteCount': row['used'], 'deleteLimit': DELETE_LIMIT,
             'result': row['result']} for row in rows]


def handle_request(admin_id, request_id, body):
    ensure_schema()
    approve, note = body.get('approve'), str(body.get('note', '')).strip()
    if not isinstance(approve, bool):
        raise ValueError('資料格式不正確。')
    if len(note) > 500:
        raise ValueError('說明最多 500 字。')
    if not approve and not note:
        raise ValueError('不同意刪除時，請填寫說明讓使用者知道原因。')
    with pg.connect() as conn:
        row = conn.execute('SELECT * FROM public.web_portfolio_deletion_requests WHERE id=%s FOR UPDATE',
                           (request_id,)).fetchone()
        if row is None:
            raise LookupError
        if row['status'] != 'pending':
            raise ValueError('這筆申請已經處理過了。')
        if approve:
            used = conn.execute('SELECT portfolio_self_delete_count AS n FROM public.users WHERE id=%s FOR UPDATE',
                                (row['user_id'],)).fetchone()['n']
            if used >= DELETE_LIMIT:
                raise ValueError(f'這位使用者已刪除 {DELETE_LIMIT} 次備審，已達上限，無法再核准刪除。')
        result = delete_portfolio(conn, row['user_id'], row['school_key']) if approve else None
        if approve:
            conn.execute('UPDATE public.users SET portfolio_self_delete_count=portfolio_self_delete_count+1 '
                         'WHERE id=%s', (row['user_id'],))
        handled = conn.execute(
            'UPDATE public.web_portfolio_deletion_requests SET status=%s, admin_note=%s, handled_by=%s, '
            'handled_at=now(), result=%s WHERE id=%s RETURNING *',
            ('approved' if approve else 'rejected', note or None, UUID(admin_id),
             pg.jsonb(result) if result is not None else None, request_id),
        ).fetchone()
        if mirror_enabled(conn):
            mirror_created(conn, row)
            mirror_handled(conn, handled)
        target = f"{row['school']} {row['department']}"
        if approve:
            left = DELETE_LIMIT - used - 1
            add_notice(conn, row['user_id'], 'deletion_approved', '你的備審刪除申請已通過',
                       f'{target} 的備審資料已刪除，可以重新上傳（還可再刪除 {left} 次）。'
                       + (f'管理者說明：{note}' if note else ''))
        else:
            add_notice(conn, row['user_id'], 'deletion_rejected', '你的備審刪除申請未通過',
                       f'{target}｜管理者說明：{note}')
    if approve:
        clear_local_cache(row['user_id'], row['school_key'])
    return {'status': 'approved' if approve else 'rejected', 'result': result}


async def admin_endpoint(request):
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


def approved_and_gone(user_id, present_keys):
    """School keys whose deletion was approved and that have not been uploaded again since."""
    if not schema_ready:
        try:
            ensure_schema()
        except Exception:
            return set()
    with pg.connect() as conn:
        rows = conn.execute("SELECT DISTINCT school_key FROM public.web_portfolio_deletion_requests "
                            "WHERE user_id=%s AND status='approved'", (user_id,)).fetchall()
    return {row['school_key'] for row in rows} - set(present_keys)


routes = [
    Route('/api/portfolio-deletions', student_endpoint, methods=['GET', 'POST']),
    Route('/api/admin/deletions', admin_endpoint, methods=['GET']),
    Route('/api/admin/deletions/{request_id}', admin_endpoint, methods=['POST']),
]

"""Self-service and administrator-assisted portfolio deletion (Neon only)."""
from datetime import datetime, timedelta, timezone
import gzip
from hashlib import sha256
import json
import logging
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
# Only successful self-service deletions consume the account-wide quota.
DELETE_LIMIT = 3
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
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('mainsu:deletion-schema', 0))")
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
            conn.execute(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name='web_portfolio_deletion_requests' "
                "AND column_name='self_service') THEN "
                "ALTER TABLE public.web_portfolio_deletion_requests ADD COLUMN self_service boolean NOT NULL DEFAULT false; "
                "UPDATE public.users SET portfolio_self_delete_count=0 WHERE portfolio_self_delete_count<>0; "
                "END IF; END $$"
            )
            conn.execute('ALTER TABLE public.web_portfolio_deletion_requests ADD COLUMN IF NOT EXISTS submission_at text')
            conn.execute('ALTER TABLE public.web_portfolio_deletion_requests ADD COLUMN IF NOT EXISTS remove_target boolean NOT NULL DEFAULT false')
        schema_ready = True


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
    from web_portfolios import JOBS

    # Queueing a job may hold its local lock while waiting for the account's database lock.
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
    """Purge portfolio evidence while keeping completed interview history readable."""
    events = 'SELECT id FROM public.events WHERE portfolio_id=%s'
    blocks = ('SELECT b.id FROM public.document_blocks b JOIN public.documents d ON d.id=b.document_id '
              'WHERE d.portfolio_id=%s')
    sources = f'SELECT id FROM public.event_sources WHERE event_id IN ({events}) OR block_id IN ({blocks})'
    conn.execute(f'UPDATE public.consistency_findings SET event_source_id=NULL WHERE event_source_id IN ({sources})',
                 (portfolio_id, portfolio_id))
    for table in ('interview_units', 'interview_questions', 'consistency_findings'):
        conn.execute(f'UPDATE public.{table} SET event_id=NULL WHERE event_id IN ({events})', (portfolio_id,))
    conn.execute('DELETE FROM public.retrieval_chunks WHERE portfolio_id=%s', (portfolio_id,))
    conn.execute(f'DELETE FROM public.event_sources WHERE id IN ({sources})', (portfolio_id, portfolio_id))
    conn.execute('DELETE FROM public.events WHERE portfolio_id=%s', (portfolio_id,))
    conn.execute(f'DELETE FROM public.document_blocks WHERE id IN ({blocks})', (portfolio_id,))
    conn.execute('DELETE FROM public.documents WHERE portfolio_id=%s', (portfolio_id,))
    # Personalized interview sessions can require a portfolio ID. Keep only their foreign-key target.
    history = conn.execute('SELECT 1 FROM public.interview_sessions WHERE portfolio_id=%s LIMIT 1',
                           (portfolio_id,)).fetchone()
    if history:
        conn.execute('UPDATE public.portfolios SET candidate_skill_tree=NULL WHERE id=%s', (portfolio_id,))
    else:
        conn.execute('DELETE FROM public.portfolios WHERE id=%s', (portfolio_id,))
    return 'deleted'


def delete_portfolio(conn, user_id, key, submitted_at):
    """Remove one school's submission. PDFs it lends to the owner's other schools are copied to them first."""
    target = namespaced(user_id, key)
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (target,))
    all_records = submissions(conn, user_id)
    record = all_records.pop(key, None)
    if record is None:
        raise LookupError
    if submitted_at is not None and submitted_at != record.get('submittedAt'):
        raise ValueError('這個校系的備審已更新。請重新載入後再操作。')
    if analysis_running(conn, user_id, key):
        raise ValueError('這份備審正在分析中，請等分析結束（或中斷超過 15 分鐘）後再刪除。')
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
            if not changed and analysis_running(conn, user_id, other_key):
                raise ValueError('其他校系正在分析這份共用 PDF，請等分析結束後再刪除。')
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
            conn.execute('UPDATE public.documents SET storage_key=%s WHERE storage_key=%s',
                         (f'{namespaced(user_id, other_key)}/{new}.pdf', f'{target}/{old}.pdf'))
            changed = True
        if changed:
            write_json_file(conn, user_id, namespaced(user_id, other_key), 'submission.json', other)
            moved.append(f"{other.get('school', '')} {other.get('department', '')}".strip())

    # 2. Remove evidence unless another school uses the same portfolio fingerprint.
    analysis = 'none'
    own_identities = set(record.get('priorAnalysisIdentities', []))
    if own_identity:
        own_identities.add(own_identity)
    shared = set()
    if own_identities:
        for other_key, other in all_records.items():
            if other:
                shared.update(other.get('priorAnalysisIdentities', []))
                shared.add(identity(conn, user_id, other_key, other))
    for version_identity in sorted(own_identities):
        portfolio_id = pg.portfolio_key(user_id, version_identity)
        exists = conn.execute('SELECT 1 FROM public.portfolios WHERE id=%s', (portfolio_id,)).fetchone()
        if not exists:
            continue
        if version_identity in shared:
            if analysis == 'none':
                analysis = 'kept_shared'
        else:
            analysis = delete_analysis(conn, portfolio_id)

    # 3. The submission itself: original PDFs, parsed files, prepared question bank and status.
    deleted = conn.execute('DELETE FROM public.web_portfolio_files WHERE portfolio_key=%s', (target,)).rowcount
    return {'filesDeleted': deleted, 'movedTo': moved, 'analysis': analysis}


def clear_local_cache(user_id, key):
    directory = cache_dir(user_id, key)
    with pg.portfolio_lock, pg.connect() as conn:
        if manifest(conn, user_id, key) is not None:
            return
        shutil.rmtree(directory, ignore_errors=True)
        for path in [path for path in pg.portfolio_versions if directory in path.parents]:
            pg.portfolio_versions.pop(path, None)


def refresh_cache_after_deletion(user_id, key):
    try:
        clear_local_cache(user_id, key)
    except Exception:
        # The committed deletion receipt also invalidates stale caches on the next request.
        log.exception('Could not invalidate the local portfolio cache after deletion')


def request_row(row):
    return {
        'id': row['id'].hex, 'portfolio': row['school_key'], 'school': row['school'], 'department': row['department'],
        'reason': row['reason'], 'status': row['status'], 'adminNote': row['admin_note'],
        'removeTarget': row.get('remove_target', False),
        'deleteError': (row['result'] or {}).get('error') if row['status'] == 'pending' else None,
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
    key, submitted_at = submission_target(body)
    reason = body.get('reason')
    reason = reason.strip() if isinstance(reason, str) else ''
    if not 2 <= len(reason) <= 500:
        raise ValueError('請填寫刪除原因（2 到 500 字）。')
    with pg.connect() as conn:
        user = conn.execute('SELECT display_name, portfolio_self_delete_count AS used '
                            'FROM public.users WHERE id=%s FOR NO KEY UPDATE', (user_id,)).fetchone()
        record = manifest(conn, user_id, key)
        if record is None:
            raise LookupError
        if record.get('submittedAt') != submitted_at:
            raise ValueError('這個校系的備審已更新。請重新載入後再操作。')
        if user['used'] < DELETE_LIMIT:
            raise ValueError('帳號尚有自助刪除次數，請重新載入後使用自助刪除。')
        row = conn.execute(
            'INSERT INTO public.web_portfolio_deletion_requests (user_id, school_key, school, department, reason, submission_at, remove_target) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (user_id, school_key) WHERE status = 'pending' DO NOTHING RETURNING *",
            (user_id, key, record['school'], record['department'], reason, submitted_at, body.get('removeTarget') is True),
        ).fetchone()
        if row is None:
            raise FileExistsError
        notify_admins(conn, 'deletion_request', f"{user['display_name']} 申請刪除備審資料",
                      f"{record['school']} {record['department']}｜原因：{reason}")
    return request_row(row)


def submission_target(body):
    key, submitted_at = body.get('portfolio'), body.get('submittedAt')
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise LookupError
    if not isinstance(submitted_at, str) or not submitted_at or len(submitted_at) > 64:
        raise ValueError('請重新載入備審資料，再確認要刪除的資料組。')
    return key, submitted_at


def self_delete(user_id, body):
    ensure_schema()
    key, submitted_at = submission_target(body)
    with pg.connect() as conn:
        # Serialize requests, quota changes and deletions across every school for this account.
        conn.execute('SELECT id FROM public.users WHERE id=%s FOR NO KEY UPDATE', (user_id,))
        receipt = conn.execute(
            'SELECT result FROM public.web_portfolio_deletion_requests '
            'WHERE user_id=%s AND school_key=%s AND submission_at=%s AND self_service',
            (user_id, key, submitted_at),
        ).fetchone()
        if receipt:
            return {'result': receipt['result'], **usage(conn, user_id)}
        if usage(conn, user_id)['used'] >= DELETE_LIMIT:
            raise ValueError('自助刪除次數已用完，請重新載入並填寫原因，向管理員申請。')
        if conn.execute('SELECT 1 FROM public.web_portfolio_deletion_requests '
                        "WHERE user_id=%s AND school_key=%s AND status='pending'", (user_id, key)).fetchone():
            raise FileExistsError
        record = manifest(conn, user_id, key)
        if record is None:
            raise LookupError
        result = delete_portfolio(conn, user_id, key, submitted_at)
        if body.get('removeTarget') is True:
            pg.remove_target(conn, user_id, record['school'], record['department'])
        conn.execute(
            'INSERT INTO public.web_portfolio_deletion_requests '
            '(user_id, school_key, school, department, reason, status, handled_at, result, self_service, submission_at) '
            "VALUES (%s,%s,%s,%s,'自助刪除','approved',now(),%s,true,%s)",
            (user_id, key, record['school'], record['department'], pg.jsonb(result), submitted_at),
        )
        conn.execute('UPDATE public.users SET portfolio_self_delete_count=portfolio_self_delete_count+1 WHERE id=%s',
                     (user_id,))
        outcome = {'result': result, **usage(conn, user_id)}
    refresh_cache_after_deletion(user_id, key)
    return outcome


async def student_endpoint(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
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
        if request.method == 'DELETE':
            return response(await run_in_threadpool(self_delete, user_id, body))
        return response(await run_in_threadpool(create_request, user_id, body), 201)
    except LookupError:
        return response({'error': '找不到這份備審資料。'}, 404)
    except FileExistsError:
        return response({'error': '這份備審已送出刪除申請，請等待管理者審核。'}, 409)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)
    except Exception:
        log.exception('Could not complete the student portfolio deletion operation')
        return response({'error': '備審刪除操作失敗，請稍後再試。'}, 500)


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
            'WHERE NOT r.self_service '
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
        owner = conn.execute('SELECT user_id FROM public.web_portfolio_deletion_requests WHERE id=%s AND NOT self_service',
                             (request_id,)).fetchone()
        if owner is None:
            raise LookupError
        conn.execute('SELECT id FROM public.users WHERE id=%s FOR NO KEY UPDATE', (owner['user_id'],))
        row = conn.execute('SELECT * FROM public.web_portfolio_deletion_requests WHERE id=%s AND NOT self_service FOR UPDATE',
                           (request_id,)).fetchone()
        if row is None:
            raise LookupError
        if row['status'] != 'pending':
            raise ValueError('這筆申請已經處理過了。')
        result = None
        if approve:
            try:
                with conn.transaction():
                    result = delete_portfolio(conn, row['user_id'], row['school_key'], row['submission_at'])
                    if row['remove_target']:
                        pg.remove_target(conn, row['user_id'], row['school'], row['department'])
            except Exception as error:
                if type(error) is ValueError:
                    message = str(error)
                elif type(error) is LookupError:
                    message = '找不到對應的備審資料。'
                else:
                    log.exception('Could not delete the requested portfolio')
                    message = '備審資料刪除失敗，請稍後再試。'
                conn.execute('UPDATE public.web_portfolio_deletion_requests SET result=%s WHERE id=%s',
                             (pg.jsonb({'error': message}), request_id))
                return {'error': message}
        conn.execute(
            'UPDATE public.web_portfolio_deletion_requests SET status=%s, admin_note=%s, handled_by=%s, '
            'handled_at=now(), result=%s WHERE id=%s',
            ('approved' if approve else 'rejected', note or None, UUID(admin_id),
             pg.jsonb(result) if result is not None else None, request_id),
        )
        target = f"{row['school']} {row['department']}"
        if approve:
            add_notice(conn, row['user_id'], 'deletion_approved', '備審資料已刪除',
                       f'管理員已刪除你在{target}的備審資料，現在可以重新上傳。')
        else:
            add_notice(conn, row['user_id'], 'deletion_rejected', '你的備審刪除申請未通過',
                       f'{target}｜管理者說明：{note}')
    if approve:
        refresh_cache_after_deletion(row['user_id'], row['school_key'])
    return {'status': 'approved' if approve else 'rejected', 'result': result}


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
        outcome = await run_in_threadpool(handle_request, admin['id'], request_id, body)
        return response(outcome, 409 if 'error' in outcome else 200)
    except Forbidden as error:
        return response({'error': str(error)}, 403)
    except LookupError:
        return response({'error': '找不到這筆申請。'}, 404)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)
    except Exception:
        log.exception('Could not complete the administrator portfolio deletion operation')
        return response({'error': '備審刪除操作失敗，請稍後再試。'}, 500)


def user_portfolios(user_id):
    """Every school submission of one account, for the administrator's direct deletion."""
    ensure_schema()
    with pg.connect() as conn:
        pending = {row['school_key'] for row in conn.execute(
            "SELECT school_key FROM public.web_portfolio_deletion_requests WHERE user_id=%s AND status='pending'",
            (user_id,)).fetchall()}
        items = [{
            'portfolio': key, 'school': record.get('school', ''), 'department': record.get('department', ''),
            'submittedAt': record.get('submittedAt'), 'files': len(record.get('files', [])),
            'pendingRequest': key in pending,
        } for key, record in submissions(conn, user_id).items() if record]
    return sorted(items, key=lambda item: item['submittedAt'] or '', reverse=True)


def admin_delete(admin_id, user_id, body):
    """An administrator deletes a user's portfolio directly; it does not use the user's self-service quota."""
    ensure_schema()
    key, submitted_at = submission_target(body)
    reason = body.get('reason')
    reason = reason.strip() if isinstance(reason, str) else ''
    if not 2 <= len(reason) <= 500:
        raise ValueError('請填寫刪除原因（2 到 500 字），使用者會在通知中看到。')
    with pg.connect() as conn:
        conn.execute('SELECT id FROM public.users WHERE id=%s FOR NO KEY UPDATE', (user_id,))
        record = manifest(conn, user_id, key)
        if record is None:
            raise LookupError
        result = delete_portfolio(conn, user_id, key, submitted_at)
        # A pending request for the same school is answered by this deletion.
        updated = conn.execute(
            "UPDATE public.web_portfolio_deletion_requests SET status='approved', admin_note=%s, handled_by=%s, "
            "handled_at=now(), result=%s WHERE user_id=%s AND school_key=%s AND status='pending' RETURNING id",
            (reason, UUID(admin_id), pg.jsonb(result), user_id, key),
        ).fetchone()
        if updated is None:
            conn.execute(
                'INSERT INTO public.web_portfolio_deletion_requests (user_id, school_key, school, department, reason, '
                "status, admin_note, handled_by, handled_at, result, submission_at) "
                "VALUES (%s,%s,%s,%s,'管理者直接刪除','approved',%s,%s,now(),%s,%s)",
                (user_id, key, record['school'], record['department'], reason, UUID(admin_id),
                 pg.jsonb(result), submitted_at),
            )
        target = f"{record['school']} {record['department']}"
        add_notice(conn, user_id, 'deletion_approved', '備審資料已刪除',
                   f'管理員已刪除你在{target}的備審資料，現在可以重新上傳。｜說明：{reason}')
    refresh_cache_after_deletion(user_id, key)
    return {'result': result}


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
    Route('/api/portfolio-deletions', student_endpoint, methods=['GET', 'POST', 'DELETE']),
    Route('/api/admin/deletions', admin_endpoint, methods=['GET']),
    Route('/api/admin/deletions/{request_id}', admin_endpoint, methods=['POST']),
]

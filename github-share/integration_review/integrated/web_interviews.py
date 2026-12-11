"""Web adapter for the existing interview state machine; separate durable session files."""
import math
import re
import web_postgres as pg
from datetime import datetime, timezone
from interview_gap_detection.answer_content import no_content_reason
from interview_gap_detection.api_retry import TemporaryServiceError, retry_progress
from uuid import UUID, uuid4
from threading import Lock
from contextlib import contextmanager
from starlette.routing import Route
from starlette.concurrency import run_in_threadpool
from web_accounts import workspace
from web_portfolios import path_for, school_id, clean_target, read_json, write_json, response, portfolio_record, prepared_directory
from interview_session import InterviewSession
from evidence import EvidenceIndex, SentenceEmbedder
from ai_services import LiveServices
from report_review import REVIEW_VERSION, question_details, evaluate
from golden_circle import golden_circle_advice
from question_rotation import portfolio_identity, recent_sessions, rotate_questions
from common_questions import intro_topic, pick_common_topics, practice_question_key

LOCK = Lock()
PROGRESS = {}


class UnfinishedInterview(ValueError):
    pass


@contextmanager
def start_lock():
    user = pg.owner.get()
    with LOCK:
        if user is None:
            yield
        else:
            with pg.connect() as conn:
                conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                             (f'mainsu:interview-start:{user}',))
                yield


def unfinished_interviews():
    return [info for info in saved_sessions(False) if not info.get('noPortfolio')]


def session_root():
    return workspace.get() / 'voice_sessions'

def file_for(key):
    return session_root() / (str(UUID(key)) + '.json')


def load_session(key):
    user = pg.owner.get()
    if user is not None:
        return pg.load_interview(user, key)['record']
    return read_json(file_for(key))


def save_session(record):
    user = pg.owner.get()
    if user is not None:
        with pg.connect() as conn:
            pg.save_interview(conn, user, record)
        return
    session_root().mkdir(parents=True, exist_ok=True)
    write_json(file_for(record['id']), record)


def session_records(finished=None):
    user = pg.owner.get()
    if user is not None:
        for row in pg.interviews(user, finished):
            yield row['record'], row['updated_at'].timestamp()
        return
    for path in session_root().glob('*.json'):
        try:
            record = read_json(path)
            if finished is None or bool(record['snapshot']['runtime']['finished']) == finished:
                yield record, path.stat().st_mtime
        except (OSError, ValueError, KeyError, TypeError):
            continue

class WebSession(InterviewSession):
    # The web clock advances only during the recorded answer; retry waits are already excluded.
    def exclude_time(self, seconds):
        pass

def services(folder, identity=None):
    if folder is None:
        class EmptyEvidence:
            def search(self, *args):
                return []
        return LiveServices(EmptyEvidence(), {'pdf_name': '無備審資料'})
    meta = read_json(folder / 'evidence.index.json')
    embedder = SentenceEmbedder(meta['model'])
    index = None
    user_id = pg.owner.get()
    if user_id is not None:
        from postgres_portfolio import PostgresEvidence

        if identity:
            portfolio_id = pg.portfolio_key(user_id, identity)
            with pg.connect() as conn:
                has_chunks = conn.execute(
                    'SELECT 1 FROM public.retrieval_chunks WHERE portfolio_id=%s LIMIT 1', (portfolio_id,),
                ).fetchone()
            if has_chunks:
                index = PostgresEvidence(pg.connect, portfolio_id, embedder)
    if index is None:
        index = EvidenceIndex.load(folder / 'evidence.index.json', embedder)
    return LiveServices(index, {'pdf_name': '、'.join(dict.fromkeys(c['source_file'] for c in meta['chunks']))})

def practice_plan(record):
    if not record.get('practice'):
        return None
    if record.get('practicePlan') in ('free', 'paid'):
        return record['practicePlan']
    # Older account sessions stored the plan choice in their common-question follow-up mode.
    common = [topic for topic in record['snapshot']['topics'] if topic.get('type') == '常見問題']
    if common and all(topic.get('keyword_followups') is False for topic in common):
        return 'paid'
    if common and all(topic.get('keyword_followups') is True for topic in common):
        return 'free'
    return None


def view(record):
    runtime = record['snapshot']['runtime']
    pending = runtime['pending']
    remaining = 0
    if pending:
        elapsed = pending.get('elapsed', 0)
        duration_left = (900 if record.get('practice') else 1200) - runtime['elapsed']
        if 'answer_limit' in pending:
            remaining = max(0, pending['answer_limit'] - elapsed)
        else:
            intro = 0 <= runtime['index'] < len(record['snapshot']['topics']) and record['snapshot']['topics'][runtime['index']].get('type') == '自我介紹'
            remaining = max(0, min((90 if intro else 120) - elapsed,
                                   240 - runtime['active']['elapsed'], duration_left))
    topics = record['snapshot']['topics']
    index = runtime['index']
    topic = topics[index] if 0 <= index < len(topics) else {}
    plan = practice_plan(record)
    advice_only = record.get('practice') and plan != 'paid'
    summary = record['snapshot']['summary']
    review = record.get('report_review')
    rows = question_details(record)
    detail_keys = ('topicIndex', 'kind')
    if not advice_only:
        detail_keys += ('gaps', 'analysisScores', 'analysisDetails', 'gapItems', 'liveRelevance', 'targetGap', 'followupReason')
    answers = [{**answer, **{k: rows[i][k] for k in detail_keys if k in rows[i]}}
               if i < len(rows) else answer for i, answer in enumerate(record['answers'])]
    if advice_only:
        if summary is not None:
            summary = {**{k: summary[k] for k in ('elapsed_seconds', 'total_questions', 'termination_reason') if k in summary},
                       'topics': [{k: item[k] for k in ('title', 'type') if k in item} for item in summary.get('topics', [])]}
        if review is not None:
            advice_by_question = {item['number']: item.get('advice', '') for item in review.get('questions', [])}
            review = {'version': review['version'], 'complete': review.get('complete', False),
                      'questions': [{'number': number, 'advice': advice}
                                    for number in range(1, len(answers) + 1)
                                    if (advice := advice_by_question.get(number, '')).strip()]}
    completed_at = record.get('completedAt')
    estimated = bool(record.get('estimatedCompletedAt'))
    completed_at = completed_at or record.get('estimatedCompletedAt')
    if runtime['finished'] and not completed_at:
        path = file_for(record['id'])
        if path.is_file():
            completed_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            estimated = True
    return {'completedAt': completed_at, 'dateEstimated': estimated, 'id': record['id'], 'target': record['target'], 'mode': record.get('mode'), 'noPortfolio': record.get('noPortfolio', False), 'pending': pending,
            'remaining': remaining, 'finished': runtime['finished'], 'practice': bool(record.get('practice')), 'practicePlan': plan,
            'topicIndex': index, 'topicCount': len(topics), 'topicType': topic.get('type'),
            'topicTypes': [t.get('type') for t in topics],
            'topicTitle': topic.get('title') or (topic.get('event') if topic.get('type') != '自我介紹' else None), 'questionNumber': runtime['total_questions'],
            'awaitingRetry': runtime['pending_answer'] is not None,
            'answers': answers, 'error': record.get('error'), 'summary': summary, 'reportReview': review}


def saved_sessions(finished):
    records = []
    for record, modified in session_records(finished):
        try:
            if 'snapshot' in record:
                records.append((modified, view(record)))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return [info for _, info in sorted(records, key=lambda row: row[0], reverse=True)]


def resume_or_start(payload):
    target = {'school': clean_target(payload.get('school')), 'department': clean_target(payload.get('department'))}
    with start_lock():
        active = unfinished_interviews()
        for info in active:
            if info['target'] == target and info.get('mode') in (None, payload.get('mode', 'voice')):
                return info
        if active:
            raise UnfinishedInterview('請先接續或放棄上一場面試。')
        return start_practice(payload) if payload.get('practice') is True else start(payload)


def abandon(key):
    """Give up an unfinished interview: its record is deleted. The point charged when it started is not
    returned, and that charge stays in point_transactions."""
    with LOCK:
        record = load_session(key)
        if record['snapshot']['runtime']['finished']:
            raise ValueError('這場面試已經完成，不能放棄。')
        user = pg.owner.get()
        questions = practice_questions_asked(record) if record.get('practice') and practice_plan(record) != 'paid' else []
        if user is not None:
            if questions:
                ensure_practice_schema()
            pg.delete_interview(user, key, practice_questions=questions)
        else:
            if questions:
                path = abandoned_practice_file()
                path.parent.mkdir(parents=True, exist_ok=True)
                history = read_json(path) if path.is_file() else []
                write_json(path, [[datetime.now(timezone.utc).timestamp(), questions], *history[:PRACTICE_ROTATION_SESSIONS - 1]])
            file_for(key).unlink(missing_ok=True)
        return {'id': record['id'], 'deleted': True}


def start_new(payload):
    """Start a session only after any previous session has been resolved.

    The request carries a one-time requestId; sending it again (a remount or a retry) returns the same
    session instead of charging again.
    """
    request_id = payload.get('requestId')
    if not isinstance(request_id, str) or not 8 <= len(request_id) <= 64:
        raise ValueError('請重新按「開始新的模擬面試」。')
    with start_lock():
        for record, _ in session_records(None):
            if record.get('startRequestId') == request_id and 'snapshot' in record:
                return view(record)
        if unfinished_interviews():
            raise UnfinishedInterview('請先接續或放棄上一場面試。')
        return start_practice(payload) if payload.get('practice') is True else start(payload)

NEW_INTERVIEW_TOPICS = {'自我介紹': 1, '學習歷程': 2, '常見問題': 2}


def check_new_interview_topics(topics):
    """A new interview is exactly 1 self-introduction + 2 portfolio topics + 2 common questions.

    Checked before the point is charged. Interviews started earlier keep their own topics and can still resume.
    """
    counts = {kind: sum(t.get('type') == kind for t in topics) for kind in NEW_INTERVIEW_TOPICS}
    if counts['學習歷程'] < NEW_INTERVIEW_TOPICS['學習歷程']:
        raise ValueError(f"這份備審只找到 {counts['學習歷程']} 個可以提問的主題，新的面試需要 2 個備審主題。"
                         '請按「重新分析原檔」或補充備審資料後再試。本次沒有扣點。')
    if counts != NEW_INTERVIEW_TOPICS or len(topics) != sum(NEW_INTERVIEW_TOPICS.values()):
        raise ValueError('面試題目準備不完整（需要自我介紹 1 題、備審主題 2 個、常見題庫 2 題），請稍後再試。本次沒有扣點。')


PRACTICE_QUESTIONS = 3
FREE_PRACTICE_PER_DAY = 3
PRACTICE_ROTATION_SESSIONS = 5
practice_schema_ready = False


def ensure_practice_schema():
    """public.practice_starts: one row per question bank practice started. Rows stay when a practice is
    given up, so an abandoned practice still counts toward the free plan's daily limit."""
    global practice_schema_ready
    if practice_schema_ready:
        return
    with pg.connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('mainsu:practice-starts-schema', 0))")
        conn.execute('CREATE TABLE IF NOT EXISTS public.practice_starts ('
                     ' id uuid PRIMARY KEY DEFAULT gen_random_uuid(),'
                     ' user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,'
                     ' session_key text NOT NULL,'
                     ' started_at timestamptz NOT NULL DEFAULT now())')
        conn.execute('CREATE INDEX IF NOT EXISTS practice_starts_user_day ON public.practice_starts (user_id, started_at)')
        conn.execute('ALTER TABLE public.practice_starts ADD COLUMN IF NOT EXISTS rotation_questions jsonb')
    practice_schema_ready = True


def practice_quota():
    """Question bank practice: free plan 3 sessions a day (Taiwan time), paid plan unlimited; never costs points."""
    user = pg.owner.get()
    if user is None:
        return {'limit': None, 'used': 0, 'remaining': None}
    ensure_practice_schema()
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT u.plan_tier, u.is_admin, (SELECT count(*) FROM public.practice_starts p WHERE p.user_id=u.id "
            "AND p.started_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Taipei') AT TIME ZONE 'Asia/Taipei')) AS used "
            'FROM public.users u WHERE u.id=%s', (UUID(str(user)),)).fetchone()
    if row['plan_tier'] == 'paid' or row['is_admin']:
        return {'limit': None, 'used': row['used'], 'remaining': None}
    return {'limit': FREE_PRACTICE_PER_DAY, 'used': row['used'],
            'remaining': max(0, FREE_PRACTICE_PER_DAY - row['used'])}


def abandoned_practice_file():
    return session_root() / 'practice_rotation' / 'abandoned.json'


def practice_questions_asked(record):
    return [practice_question_key(event['text']) for event in reversed(record['snapshot'].get('log', []))
            if event['kind'] == 'question' and (event.get('question_kind') == 'followup'
                                               or event.get('question_kind') == 'main' and event.get('topic_index') != 0)]


def recent_practice_questions(records, user):
    history = []
    for record, modified in sorted(records, key=lambda row: row[1], reverse=True):
        if record.get('practice') and 'snapshot' in record and practice_plan(record) != 'paid':
            questions = practice_questions_asked(record)
            if questions:
                history.append((modified, questions))
            if len(history) == PRACTICE_ROTATION_SESSIONS:
                break
    if user is None:
        path = abandoned_practice_file()
        if path.is_file():
            history.extend(read_json(path))
    else:
        with pg.connect() as conn:
            rows = conn.execute('SELECT started_at, rotation_questions FROM public.practice_starts '
                                'WHERE user_id=%s AND rotation_questions IS NOT NULL ORDER BY started_at DESC LIMIT %s',
                                (user, PRACTICE_ROTATION_SESSIONS)).fetchall()
        history.extend((row['started_at'].timestamp(), row['rotation_questions']) for row in rows)
    recent = sorted(history, key=lambda row: row[0], reverse=True)
    return [question for _, questions in recent[:PRACTICE_ROTATION_SESSIONS] for question in questions]


def start_practice(payload):
    """Question bank practice: self-introduction + 3 common questions for the chosen school; no portfolio, no points."""
    target = {'school': clean_target(payload.get('school')), 'department': clean_target(payload.get('department'))}
    mode = payload.get('mode', 'voice')
    if mode not in ('voice', 'text'):
        raise ValueError('面試模式不正確。')
    quota = practice_quota()
    if quota['remaining'] == 0:
        raise ValueError(f"免費版每天可以練習 {FREE_PRACTICE_PER_DAY} 次題庫，今天的次數已經用完，明天再來練習吧。")
    user = pg.owner.get()
    plan = 'paid' if user is not None and quota['limit'] is None else 'free'
    records = list(session_records(None))
    recent = [record for record, _ in records if record.get('practice')][:PRACTICE_ROTATION_SESSIONS]
    recent_questions = recent_practice_questions(records, user) if plan == 'free' else None
    # Self-introduction first, as in the full interview, then the common questions.
    topics = [intro_topic(target['department'])] + pick_common_topics(
        target['department'], recent, count=PRACTICE_QUESTIONS, recent_questions=recent_questions)
    for topic in topics:
        topic['keyword_followups'] = plan == 'free'
    session = InterviewSession(topics, None)
    session.start()
    request_id = payload.get('requestId') if isinstance(payload.get('requestId'), str) else None
    record = {'id': str(uuid4()), 'startRequestId': request_id, 'practice': True, 'practicePlan': plan, 'target': target, 'mode': mode,
              'noPortfolio': False, 'portfolioIdentity': None, 'createdAt': datetime.now(timezone.utc).isoformat(),
              'answers': [], 'recentPracticeQuestions': recent_questions or [], 'snapshot': session.snapshot()}
    if user is None:
        save_session(record)
        return view(record)
    # The start is recorded with the session, in one transaction; giving the practice up later keeps the row.
    with pg.connect() as conn:
        conn.execute('INSERT INTO public.practice_starts (user_id, session_key) VALUES (%s,%s)',
                     (UUID(str(user)), record['id']))
        pg.save_interview(conn, user, record)
    return view(record)


def start(payload):
    target = {'school': clean_target(payload.get('school')), 'department': clean_target(payload.get('department'))}
    directory = path_for(school_id(**target))
    no_portfolio = not (directory / 'submission.json').is_file()
    mode = payload.get('mode', 'voice')
    if mode not in ('voice', 'text'):
        raise ValueError('面試模式不正確。')
    if no_portfolio:
        raise ValueError('此校系尚未上傳備審資料。請先上傳並完成分析，再開始模擬面試。')
    submission = portfolio_record(directory)
    revision = submission.get('analysisRevision')
    folder = prepared_directory(directory, revision)
    if submission['status'] != 'ready' or not (folder / 'topics.json').is_file():
        raise ValueError('此校系尚未完成備審分析，請先完成備審分析。')
    topics = read_json(folder / 'topics.json')
    identity = portfolio_identity(directory, submission)
    recent = recent_sessions(session_records(), target, identity, lambda t: path_for(school_id(**t)))
    topics = rotate_questions(topics, recent, target['department'])
    # Paid flow: self-introduction, the portfolio topics, then two common question bank topics.
    topics = topics + pick_common_topics(target['department'], recent)
    check_new_interview_topics(topics)
    session = InterviewSession(topics, None)
    session.start()
    request_id = payload.get('requestId') if isinstance(payload.get('requestId'), str) else None
    record = {'id': str(uuid4()), 'startRequestId': request_id, 'target': target, 'mode': mode,
              'noPortfolio': no_portfolio, 'portfolioIdentity': identity, 'portfolioRevision': revision,
              'createdAt': datetime.now(timezone.utc).isoformat(), 'answers': [], 'snapshot': session.snapshot()}
    user = pg.owner.get()
    if user is None:
        save_session(record)
        return view(record)
    # Each new interview costs one point; the charge and the new session commit together or not at all.
    with pg.connect() as conn:
        charge_interview(conn, user, record)
        pg.save_interview(conn, user, record)
    return view(record)


INTERVIEW_COST = 1


def charge_interview(conn, user, record):
    balance = conn.execute(
        'UPDATE public.users SET point_balance=point_balance-%s WHERE id=%s AND point_balance>=%s '
        'RETURNING point_balance', (INTERVIEW_COST, UUID(str(user)), INTERVIEW_COST),
    ).fetchone()
    if balance is None:
        raise ValueError(f'點數不足，無法開始模擬面試。每場面試使用 {INTERVIEW_COST} 點，'
                         '請到「購買方案」查看剩餘點數，或聯絡管理者。')
    target = record['target']
    conn.execute(
        'INSERT INTO public.point_transactions (user_id, delta, balance_after, reason, reference_key) '
        'VALUES (%s, %s, %s, %s, %s)',
        (UUID(str(user)), -INTERVIEW_COST, balance['point_balance'],
         f"模擬面試：{target['school']} {target['department']}", f"interview:{record['id']}"),
    )

def turn(key, payload):
    with LOCK:
        path = file_for(key)
        record = load_session(key)
        if record.get('noPortfolio') and not record['snapshot']['runtime']['finished']:
            raise ValueError('未上傳備審的練習已關閉。請先完成備審分析再開始模擬面試。')
        snapshot = record['snapshot']
        runtime = snapshot['runtime']
        if payload.get('retryOnly') and runtime['pending_answer'] is None:
            return view(record)
        if payload.get('requestId') and any(a.get('requestId') == payload['requestId'] for a in record['answers']) and runtime['pending_answer'] is None:
            return view(record)
        if runtime['finished']:
            return view(record)
        folder = prepared_directory(path_for(school_id(**record['target'])), record.get('portfolioRevision'))
        # Restore clocks from the persisted question; count actual answer time, not HTTP idle time.
        clock = [0.0]
        session = WebSession.restore(snapshot, None, clock=lambda: clock[0])
        keyword_practice = record.get('practice') and practice_plan(record) != 'paid'
        if keyword_practice:
            record['practicePlan'] = 'free'
            session.recent_practice_questions = record.get('recentPracticeQuestions', ())
            for topic in session.topics:
                topic['keyword_followups'] = True
        if session.pending_answer is None:
            if record.get('mode') and payload.get('mode') != record['mode']:
                raise ValueError('本場作答方式已確定，無法在面試中切換。')
            text = payload.get('text')
            duration = payload.get('duration')
            if not isinstance(text, str) or len(text) > 20000 or not isinstance(duration, (float, int)) or not math.isfinite(duration) or duration < 0:
                raise ValueError('回答格式不正確')
            duration = min(duration, session.remaining_answer_seconds())
            clock[0] += duration
            session.queue_answer(text, timed_out=bool(payload.get('timedOut')))
            record['answers'].append({'question': session.pending['text'], 'text': text,
                'duration': duration, 'timedOut': session.pending_answer['timed_out'],
                'metrics': payload.get('metrics'), 'mode': payload.get('mode'), 'requestId': payload.get('requestId')})
            record['snapshot'] = session.snapshot()
            save_session(record)
        try:
            PROGRESS[path] = {'state': 'preparing'}
            with retry_progress(lambda event: PROGRESS.__setitem__(path, event)):
                # Silence and placeholders can be handled without loading the model or evidence index.
                if not keyword_practice and not no_content_reason(session.pending_answer['answer']):
                    session.services = (services(None) if record.get('noPortfolio') or record.get('practice')
                                        else services(folder, record.get('portfolioIdentity')))
                session.process_answer()
        except Exception as exc:
            record['snapshot'] = session.snapshot()
            code = getattr(exc, 'status_code', None)
            if isinstance(exc, TemporaryServiceError):
                message = str(exc)
            else:
                detail = f'HTTP {code}' if isinstance(code, int) else type(exc).__name__
                message = f'分析失敗（{detail}）。回答已保存，請重新連線或重試。'
            record['error'] = message
            print(f'Interview analysis failed: {type(exc).__name__}, HTTP {code}', flush=True)
            save_session(record)
            PROGRESS[path] = {'state': 'paused'}
            return view(record)
        record.pop('error', None)
        if session.snapshot()['runtime']['finished'] and not record.get('completedAt'):
            record['completedAt'] = datetime.now(timezone.utc).isoformat()
        record['snapshot'] = session.snapshot()
        save_session(record)
        PROGRESS.pop(path, None)
        return view(record)

async def endpoint(request):
    try:
        if request.method == 'GET':
            record = await run_in_threadpool(load_session, request.path_params['session_id'])
            return response(view(record))
        payload = await request.json()
        if 'session_id' in request.path_params:
            if request.url.path.rstrip('/').endswith('/abandon'):
                return response(await run_in_threadpool(abandon, request.path_params['session_id']))
            return response(await run_in_threadpool(turn, request.path_params['session_id'], payload))
        if not isinstance(payload, dict):
            raise ValueError('面試設定格式不正確。')
        if payload.get('practice') is not True and getattr(request.state, 'plan_tier', None) != 'paid':
            return response({'error': '完整面試為付費版功能。'}, 403)
        if payload.get('new') is True:
            return response(await run_in_threadpool(start_new, payload))
        return response(await run_in_threadpool(resume_or_start, payload))
    except UnfinishedInterview as exc:
        return response({'error': str(exc)}, 409)
    except (ValueError, FileNotFoundError) as exc:
        return response({'error': str(exc)}, 400)
    except Exception:
        return response({'error': '面試服務暫時無法使用，請重試。'}, 503)

async def active_endpoint(request):
    sessions = await run_in_threadpool(saved_sessions, False)
    return response([{k: info[k] for k in ('id','target','mode','practice','topicIndex','topicCount','topicType','questionNumber','awaitingRetry')}
                     for info in sessions if not info.get('noPortfolio')])


async def progress_endpoint(request):
    try:
        path = file_for(request.path_params['session_id'])
        await run_in_threadpool(load_session, request.path_params['session_id'])
    except (ValueError, FileNotFoundError):
        return response({'error': '找不到面試紀錄。'}, 404)
    return response(PROGRESS.get(path, {'state': 'idle'}))


async def history_endpoint(request):
    user = pg.owner.get()
    if user is not None:
        rows = await run_in_threadpool(pg.interviews, user, True)
        return response([view(row['record']) if 'snapshot' in row['record'] else row['record'] for row in rows])
    reports = await run_in_threadpool(saved_sessions, True)
    for path in (request.state.workspace / 'free_reports').glob('*.json'):
        try:
            reports.append(read_json(path))
        except (OSError, ValueError):
            continue
    return response(reports)


async def free_report_endpoint(request):
    try:
        raw = await request.body()
        if len(raw) > 400_000:
            return response({'error': '面試紀錄超過儲存上限。'}, 413)
        report = await request.json()
        if not isinstance(report, dict):
            raise ValueError
        key = report.get('id', '')
        answers = report.get('answers')
        if (not isinstance(key, str) or not re.fullmatch(r'free-[\da-f-]{36}', key)
                or report.get('finished') is not True or not isinstance(answers, list) or len(answers) > 15
                or not all(isinstance(a, dict) and isinstance(a.get('question'), str)
                           and isinstance(a.get('text'), str) and isinstance(a.get('duration'), (int, float))
                           and math.isfinite(a['duration']) for a in answers)):
            raise ValueError
        if pg.owner.get() is not None:
            await run_in_threadpool(save_session, report)
        else:
            directory = request.state.workspace / 'free_reports'
            directory.mkdir(parents=True, exist_ok=True)
            write_json(directory / f'{key}.json', report)
        return response({'ok': True})
    except (ValueError, TypeError):
        return response({'error': '免費面試紀錄格式不正確。'}, 400)


REPORT_LOCK = Lock()


def review_report(key):
    with REPORT_LOCK:
        record = load_session(key)
        if not record['snapshot']['finished']:
            raise ValueError('Interview not finished')
        prior = record.get('report_review')
        if not prior or not prior.get('complete'):
            def checkpoint(partial):
                record['report_review'] = partial
                save_session(record)
            record['report_review'] = evaluate(record, prior if prior and prior.get('version') == REVIEW_VERSION else None, checkpoint)
            save_session(record)
        return view(record)


async def review_endpoint(request):
    try:
        return response(await run_in_threadpool(review_report, request.path_params['session_id']))
    except (ValueError, FileNotFoundError):
        return response({'error': '尚無可用的完整面試評分資料。'}, 400)
    except Exception as exc:
        code = getattr(exc, 'status_code', None)
        detail = f'HTTP {code}' if isinstance(code, int) else type(exc).__name__
        print(f'Report evaluation failed: {detail}', flush=True)
        return response({'error': f'AI 評分尚未完成（{detail}），已保留原始報告及成功評分的題目。'}, 503)


def golden_circle_report(key):
    with REPORT_LOCK:
        record = load_session(key)
        review = record.get('report_review') or {}
        if (not record['snapshot']['finished'] or not review.get('complete')
                or (record.get('practice') and practice_plan(record) != 'paid')):
            raise ValueError('Report review is not available')
        if 'goldenCircle' not in review:
            review['goldenCircle'] = golden_circle_advice(record)
            save_session(record)
        return review['goldenCircle']


async def golden_circle_endpoint(request):
    try:
        return response(await run_in_threadpool(golden_circle_report, request.path_params['session_id']))
    except Exception as exc:
        code = getattr(exc, 'status_code', None)
        print(f'Golden circle advice failed: {f"HTTP {code}" if isinstance(code, int) else type(exc).__name__}', flush=True)
        return response({'error': '建議暫時無法產生，請稍後再試。'}, 503)


async def practice_quota_endpoint(request):
    return response(await run_in_threadpool(practice_quota))


routes = [Route('/api/voice-interviews', endpoint, methods=['POST']),
          Route('/api/practice-quota', practice_quota_endpoint, methods=['GET']),
          Route('/api/voice-interviews/history', history_endpoint, methods=['GET']),
          Route('/api/voice-interviews/free-report', free_report_endpoint, methods=['POST']),
          Route('/api/voice-interviews/active', active_endpoint, methods=['GET']),
          Route('/api/voice-interviews/{session_id}/review', review_endpoint, methods=['POST']),
          Route('/api/voice-interviews/{session_id}/golden-circle', golden_circle_endpoint, methods=['POST']),
          Route('/api/voice-interviews/{session_id}/abandon', endpoint, methods=['POST']),
          Route('/api/voice-interviews/{session_id}/progress', progress_endpoint, methods=['GET']),
          Route('/api/voice-interviews/{session_id}', endpoint, methods=['GET', 'POST'])]

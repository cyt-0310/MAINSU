"""Durable, one-time portfolio submissions for the local MAINSU web app."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4
import json
import logging
from pathlib import Path
import re
from shutil import copyfile, copytree
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock, RLock
import unicodedata

import pypdfium2 as pdfium
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from ai_services import prepare
from bridge import load_portfolio_events
from evidence import NoUsableEvents, SentenceEmbedder
from interview_gap_detection.llm_client import get_client, get_model
from web_accounts import workspace
import web_postgres as pg

ROOT = Path(__file__).resolve().parents[2]
LIMIT = 5 * 1024 * 1024
LIBRARY_LIMITS = {'activities': 60, 'coursework': 18, 'other': 18}
SLOTS = {'statement': 1, **LIBRARY_LIMITS}
MAX_FILES = sum(SLOTS.values())
POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='portfolio')
JOBS = {}
LOCK = RLock()
PDF_LOCK = Lock()
STATUS_LOCK = Lock()
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def embedding_model():
    return SentenceEmbedder('shibing624/text2vec-base-chinese')


def response(payload, status=200):
    return JSONResponse(payload, status_code=status, headers={'Cache-Control': 'no-store'})


def clean_target(value):
    if not isinstance(value, str):
        raise ValueError('請填寫學校及科系。')
    value = ' '.join(unicodedata.normalize('NFKC', value).split())
    if not value or len(value) > 100 or any(unicodedata.category(c).startswith('C') for c in value):
        raise ValueError('請輸入有效的學校及科系名稱（各 100 字以內）。')
    return value


def school_id(school, department):
    names = [''.join(value.casefold().replace('臺', '台').split()) for value in (school, department)]
    return sha256(json.dumps(names, ensure_ascii=False).encode()).hexdigest()


def path_for(key):
    if not re.fullmatch(r'[a-f0-9]{64}', key):
        raise FileNotFoundError(key)
    return workspace.get() / 'portfolios' / key


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, payload):
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        json.dump(payload, stream, ensure_ascii=False)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def portfolio_record(directory):
    with LOCK:
        record = read_json(directory / 'submission.json')
        job = JOBS.get(directory)
        running = job is not None and not job.done()
        status = get_status(directory)
        if status['status'] in ('queued', 'parsing', 'analyzing') and not running:
            status = {'status': 'failed', 'message': '分析已中斷，請用原本的檔案重試。'}
    return {**record, **status}


def document_path(directory, document):
    source = document.get('source')
    if source:
        return directory.parent / source['portfolio'] / (source['file'] + '.pdf')
    return directory / (document['id'] + '.pdf')


def prepared_directory(directory, revision=None):
    return directory / (f'prepared-{UUID(revision).hex}' if revision else 'prepared')


def validate_pdf(name, data):
    try:
        with PDF_LOCK:
            with pdfium.PdfDocument(BytesIO(data)) as pdf:
                if len(pdf) == 0:
                    raise ValueError('Empty PDF')
    except (pdfium.PdfiumError, ValueError) as error:
        raise ValueError(f'「{name}」無法開啟，請確認 PDF 未損毀且未加密。') from error


def save_submission(school, department, documents):
    key = school_id(school, department)
    directory = path_for(key)
    if directory.exists():
        raise FileExistsError(directory)
    # Existing immutable submissions can share the original PDF, even if the
    # student chooses to upload the same bytes rather than selecting a reference.
    known = {}
    for manifest_path in directory.parent.glob('*/submission.json'):
        for entry in read_json(manifest_path).get('files', []):
            original = document_path(manifest_path.parent, entry)
            if original.is_file():
                known.setdefault(sha256(original.read_bytes()).digest(),
                                 {'portfolio': original.parent.name, 'file': original.stem})
    documents = [(category, name, data, source or known.get(sha256(data).digest()))
                 for category, name, data, source in documents]
    for _, name, data, _ in documents:
        validate_pdf(name, data)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.upload-', dir=directory.parent) as temp:
        staged = Path(temp) / 'submission'
        staged.mkdir()
        manifest = []
        for number, (category, name, data, source) in enumerate(documents, 1):
            file_id = str(number)
            entry = {'id': file_id, 'category': category, 'name': name, 'size': len(data)}
            digest = sha256(data).digest()
            source = source or known.get(digest)
            if source:
                entry['source'] = source
            else:
                (staged / f'{file_id}.pdf').write_bytes(data)
                known[digest] = {'portfolio': key, 'file': file_id}
            manifest.append(entry)
        write_json(staged / 'submission.json', {
            'id': key, 'school': school, 'department': department, 'files': manifest,
            'submittedAt': datetime.now(timezone.utc).isoformat(),
        })
        set_status(staged, 'queued', '等待分析')
        pg.persist_portfolio(staged, school_key=key, create=True)
        try:
            staged.rename(directory)
        except OSError:
            if not directory.exists():
                raise
            if pg.owner.get() is None:
                raise FileExistsError(directory) from None
    queue_analysis(directory)
    return portfolio_record(directory)


def set_status(directory, status, message, user_id=None):
    path = directory / 'status.json'
    status_data = {'status': status, 'message': message}
    with STATUS_LOCK:
        write_json(path, status_data)
        if user_id is not None:
            pg.persist_portfolio(directory, [path], user_id)


def get_status(directory):
    with STATUS_LOCK:
        return read_json(directory / 'status.json')


def queue_analysis(directory):
    user_id = pg.owner.get()
    with LOCK:
        current = JOBS.get(directory)
        if current is not None and not current.done():
            return
        if get_status(directory)['status'] == 'ready':
            return
        set_status(directory, 'queued', '等待分析', user_id)
        JOBS[directory] = POOL.submit(analyze, directory, user_id)


def supplement_documents(directory, category, file_ids):
    from question_rotation import portfolio_identity

    if category not in LIBRARY_LIMITS:
        raise ValueError('只能補選多元表現、課程學習成果或其他備審文件。')
    uploads = [(file_id, *library_document(file_id)) for file_id in dict.fromkeys(file_ids)]
    if any(file_category != category for _, file_category, _, _ in uploads):
        raise ValueError('勾選的文件類型與目前的區塊不符。')
    with LOCK:
        record = read_json(directory / 'submission.json')
        job = JOBS.get(directory)
        if job is not None and not job.done():
            raise FileExistsError('請等這組備審分析完成後再補選。')
        known = {sha256(document_path(directory, item).read_bytes()).digest() for item in record['files']}
        additions = []
        for library_id, _, name, data in uploads:
            digest = sha256(data).digest()
            if digest not in known:
                validate_pdf(name, data)
                additions.append((library_id, name, data))
                known.add(digest)
        if not additions:
            return portfolio_record(directory)
        used = sum(item['category'] == category for item in record['files'])
        limit = LIBRARY_LIMITS[category]
        if used + len(additions) > limit:
            raise ValueError(f'這類備審文件最多可選 {limit} 份。')
        previous = portfolio_identity(directory, record)
        history = list(dict.fromkeys([*record.get('priorAnalysisIdentities', []), previous])) if previous else record.get('priorAnalysisIdentities', [])
        updated = {**record, 'files': list(record['files']), 'analysisRevision': uuid4().hex,
                   'priorAnalysisIdentities': history}
        with TemporaryDirectory(prefix='.supplement-', dir=directory) as temp:
            staged = Path(temp)
            pdfs = []
            for library_id, name, data in additions:
                file_id = uuid4().hex
                pdf = staged / f'{file_id}.pdf'
                pdf.write_bytes(data)
                pdfs.append(pdf)
                updated['files'].append({'id': file_id, 'category': category, 'name': name,
                                         'size': len(data), 'libraryId': library_id})
            write_json(staged / 'submission.json', updated)
            set_status(staged, 'queued', '等待重新分析')
            files = [*pdfs, staged / 'status.json', staged / 'submission.json']
            pg.persist_portfolio(staged, files, school_key=directory.name, expected_submission=record)
            for file in files:
                file.replace(directory / file.name)
        queue_analysis(directory)
        return portfolio_record(directory)


def parse_document(original, destination):
    # Windows workspace paths can exceed the limits of native PDF and OCR libraries.
    with TemporaryDirectory(prefix='mainsu-parse-') as temp:
        staging = Path(temp)
        input_pdf = staging / 'input.pdf'
        output = staging / 'output'
        copyfile(original, input_pdf)
        # The backend may add pgAdmin's packages to PYTHONPATH for psycopg.
        # The parser needs the Pillow and Docling versions in this virtual environment.
        result = subprocess.run([
            sys.executable, '-E', '-X', 'utf8', str(ROOT / 'docling_pdf' / 'parse_pdf.py'),
            input_pdf.name, '--output', output.name,
        ], cwd=staging, timeout=600, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            encoding='utf-8', errors='replace')
        if result.returncode:
            lines = result.stderr.strip().splitlines()
            detail = lines[-1][:500] if lines else 'no diagnostic output'
            raise RuntimeError(f'PDF parser exited with status {result.returncode}: {detail}')
        load_portfolio_events(next(output.glob('*.events.json')))
        # Publish atomically even if the Windows temporary directory is on a different drive.
        with TemporaryDirectory(prefix='.parse-', dir=destination.parent) as cache:
            ready = Path(cache) / 'parsed'
            copytree(output, ready)
            ready.rename(destination)


def analyze(directory, user_id=None):
    record = read_json(directory / 'submission.json')
    parsed = []
    try:
        for number, document in enumerate(record['files'], 1):
            name = document['name']
            set_status(directory, 'parsing', f'解析 PDF（{number}/{len(record["files"])}）', user_id)
            original = document_path(directory, document)
            destination = original.parent / f'parsed-{original.stem}'
            if not destination.exists():
                parse_document(original, destination)
            if user_id is not None:
                pg.persist_portfolio(original.parent, pg.files_in(destination), user_id)
            portfolio = load_portfolio_events(next(destination.glob('*.events.json')))
            portfolio['pdf_name'] = f'{document["id"]} · {name}' if sum(
                entry['name'] == name for entry in record['files']
            ) > 1 else name
            parsed.append(portfolio)
    except Exception:
        log.exception('Portfolio PDF parsing failed')
        set_status(directory, 'failed', f'無法解析「{name}」。請確認這份 PDF 有可辨識的文字，再試一次。', user_id)
        return
    set_status(directory, 'analyzing', '整理事件、建立檢索資料與面試題目', user_id)
    try:
        get_model()
        get_client()
    except RuntimeError as error:
        set_status(directory, 'failed', f'PDF 已解析。{error}', user_id)
        return
    try:
        prepared = prepared_directory(directory, record.get('analysisRevision'))
        if not prepared.exists():
            with TemporaryDirectory(prefix='.analysis-', dir=directory) as temp:
                output = Path(temp) / 'prepared'
                prepare(parsed, embedding_model(), output, department=record['department'])
                output.rename(prepared)
        if user_id is not None:
            pg.persist_portfolio(directory, pg.files_in(prepared), user_id)
            from question_rotation import portfolio_identity
            from postgres_portfolio import save_parsed_portfolio

            identity = portfolio_identity(directory, record)
            if not identity:
                raise ValueError('Unable to identify the parsed portfolio')
            with pg.connect() as conn:
                portfolio_id = pg.ensure_portfolio(conn, user_id, record, identity)
                save_parsed_portfolio(conn, user_id, portfolio_id, record, parsed, prepared, pg.jsonb)
    except NoUsableEvents:
        set_status(directory, 'failed', '這組備審未找到可用的學習事件。請確認是否上傳了正確的校系備審 PDF。若需要換檔，請先刪除這組備審再重新上傳。', user_id)
        return
    except Exception:
        log.exception('Portfolio event analysis failed')
        set_status(directory, 'failed', 'PDF 已解析，無法完成事件整理或出題。請確認 AI 服務及模型設定後重試。', user_id)
        return
    set_status(directory, 'ready', '分析完成', user_id)


@lru_cache(maxsize=1)
def ensure_library_schema():
    with pg.connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('mainsu:library-schema', 0))")
        conn.execute("""CREATE TABLE IF NOT EXISTS public.web_portfolio_library (
            id uuid PRIMARY KEY,
            owner uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
            category text NOT NULL,
            name text NOT NULL,
            size integer NOT NULL,
            digest text NOT NULL,
            pdf bytea NOT NULL,
            UNIQUE(owner, category, digest)
        )""")


def library_records():
    user = pg.owner.get()
    if user is not None:
        ensure_library_schema()
        with pg.connect() as conn:
            rows = conn.execute('SELECT id, category, name, size FROM public.web_portfolio_library '
                                'WHERE owner=%s ORDER BY name, id', (user,)).fetchall()
        return [{**row, 'id': row['id'].hex} for row in rows]
    return sorted((read_json(path) for path in (workspace.get() / 'portfolio_library').glob('*/meta.json')),
                  key=lambda row: (row['name'], row['id']))


def add_library_document(category, name, data):
    validate_pdf(name, data)
    user = pg.owner.get()
    digest = sha256(data).hexdigest()
    key = uuid4()
    file = {'id': key.hex, 'category': category, 'name': name, 'size': len(data)}
    if user is not None:
        ensure_library_schema()
        with pg.connect() as conn:
            conn.execute('SELECT id FROM public.users WHERE id=%s FOR NO KEY UPDATE', (user,))
            existing = conn.execute('SELECT id, category, name, size FROM public.web_portfolio_library '
                                    'WHERE owner=%s AND category=%s AND digest=%s',
                                    (user, category, digest)).fetchone()
            if existing:
                return {**existing, 'id': existing['id'].hex}
            count = conn.execute('SELECT count(*) AS total FROM public.web_portfolio_library WHERE owner=%s AND category=%s',
                                 (user, category)).fetchone()['total']
            if count >= LIBRARY_LIMITS[category]:
                raise ValueError(f'此類文件最多 {LIBRARY_LIMITS[category]} 份。')
            conn.execute('INSERT INTO public.web_portfolio_library (id,owner,category,name,size,digest,pdf) '
                         'VALUES (%s,%s,%s,%s,%s,%s,%s)', (key, user, category, name, len(data), digest, data))
    else:
        parent = workspace.get() / 'portfolio_library'
        with LOCK:
            files = [row for row in library_records() if row['category'] == category]
            for row in files:
                if (parent / row['id'] / 'original.pdf').read_bytes() == data:
                    return row
            if len(files) >= LIBRARY_LIMITS[category]:
                raise ValueError(f'此類文件最多 {LIBRARY_LIMITS[category]} 份。')
            parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix='.upload-', dir=parent) as temp:
                staged = Path(temp) / 'file'
                staged.mkdir()
                (staged / 'original.pdf').write_bytes(data)
                write_json(staged / 'meta.json', file)
                staged.rename(parent / key.hex)
    return file


def library_document(file_id, delete=False):
    if not isinstance(file_id, str) or not re.fullmatch(r'[a-f0-9]{32}', file_id):
        raise FileNotFoundError('找不到選用的備審檔案。')
    user = pg.owner.get()
    if user is not None:
        ensure_library_schema()
        with pg.connect() as conn:
            sql = ('DELETE FROM public.web_portfolio_library WHERE owner=%s AND id=%s RETURNING id' if delete else
                   'SELECT category, name, pdf FROM public.web_portfolio_library WHERE owner=%s AND id=%s')
            row = conn.execute(sql, (user, UUID(file_id))).fetchone()
        if row is None:
            raise FileNotFoundError('找不到選用的備審檔案。')
        return None if delete else (row['category'], row['name'], bytes(row['pdf']))
    directory = workspace.get() / 'portfolio_library' / file_id
    with LOCK:
        meta = read_json(directory / 'meta.json')
        if delete:
            (directory / 'meta.json').unlink()
            (directory / 'original.pdf').unlink()
            directory.rmdir()
            return None
        return meta['category'], meta['name'], (directory / 'original.pdf').read_bytes()


async def pdf_from_upload(upload):
    if not isinstance(upload, UploadFile):
        raise ValueError('備審需為 PDF。')
    name = Path((upload.filename or '').replace(chr(92), '/')).name.strip()
    data = await upload.read(LIMIT + 1)
    if not name.lower().endswith('.pdf') or len(name) > 200 or not data.startswith(b'%PDF-') or len(data) > LIMIT:
        raise ValueError('每份備審必須是有效 PDF，大小上限為 5 MB。')
    return name, data


async def library_endpoint(request):
    try:
        if request.method == 'GET':
            return response(await run_in_threadpool(library_records))
        if request.method == 'DELETE':
            await run_in_threadpool(library_document, request.path_params['file_id'], True)
            return response({'ok': True})
        if int(request.headers.get('content-length', '0')) > LIMIT + 8192:
            return response({'error': '每份 PDF 大小上限為 5 MB。'}, 413)
        async with request.form(max_files=1, max_fields=1) as form:
            category = form.get('category')
            if not isinstance(category, str) or category not in LIBRARY_LIMITS:
                raise ValueError('請選擇多元表現、課程學習成果或其他備審文件。')
            name, data = await pdf_from_upload(form.get('file'))
            return response(await run_in_threadpool(add_library_document, category, name, data), 201)
    except FileNotFoundError:
        return response({'error': '找不到這份文件。'}, 404)
    except (ValueError, HTTPException) as error:
        return response({'error': error.detail if isinstance(error, HTTPException) else str(error)}, 400)


async def portfolios(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
    if request.method in ('GET', 'HEAD'):
        records = [portfolio_record(path.parent) for path in (workspace.get() / 'portfolios').glob('*/submission.json')]
        return response(sorted(records, key=lambda record: record['submittedAt'], reverse=True))
    try:
        if int(request.headers.get('content-length', '0')) > MAX_FILES * LIMIT + 65536:
            return response({'error': '備審檔案超過總大小限制。'}, 413)
        async with request.form(max_files=MAX_FILES, max_fields=3) as form:
            school = clean_target(form.get('school'))
            department = clean_target(form.get('department'))
            if any(key not in {*SLOTS, 'school', 'department', 'reuse'} for key in form):
                raise ValueError('備審資料有未支援的欄位。')
            documents = []
            references = json.loads(form.get('reuse', '[]'))
            if (not isinstance(references, list) or len(references) > MAX_FILES
                    or any(not isinstance(ref, dict) or not isinstance(ref.get('category'), str)
                           or ref['category'] not in SLOTS for ref in references)):
                raise ValueError('選用的檔案資料不正確。')
            if any(ref['category'] == 'statement' for ref in references):
                raise ValueError('學習歷程自述須為該校系另行上傳，不可選用已上傳的檔案。')
            for slot, maximum in SLOTS.items():
                uploads = form.getlist(slot)
                selected = [r for r in references if isinstance(r, dict) and r.get('category') == slot]
                if len(uploads) + len(selected) > maximum or (slot == 'statement' and len(uploads) != 1):
                    raise ValueError('學習歷程自述須上傳 1 份，選用文件數不得超過各類上限。')
                for upload in uploads:
                    name, data = await pdf_from_upload(upload)
                    documents.append((slot, name, data, None))
                for ref in selected:
                    if ref.get('library') is True and slot != 'statement':
                        category, name, data = await run_in_threadpool(library_document, ref.get('file'))
                        if category != slot:
                            raise ValueError('選用的備審檔案類型不正確。')
                        documents.append((category, name, data, None))
                        continue
                    origin = path_for(ref.get('portfolio', ''))
                    original = next((f for f in read_json(origin / 'submission.json')['files']
                                     if f['id'] == ref.get('file') and f['category'] == slot), None)
                    if original is None:
                        raise ValueError('找不到選用的備審檔案。')
                    source = original.get('source') or {'portfolio': origin.name, 'file': original['id']}
                    documents.append((slot, original['name'], document_path(origin, original).read_bytes(), source))
        return response(await run_in_threadpool(save_submission, school, department, documents), 201)
    except FileExistsError:
        return response({'error': '此校系已提交備審，可在校系列表查看。'}, 409)
    except (ValueError, HTTPException, FileNotFoundError) as error:
        return response({'error': error.detail if isinstance(error, HTTPException) else str(error)}, 400)


async def portfolio_action(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
    try:
        directory = path_for(request.path_params['portfolio_id'])
        record = portfolio_record(directory)
    except FileNotFoundError:
        return response({'error': '找不到此校系的備審。'}, 404)
    if request.method == 'POST':
        await run_in_threadpool(queue_analysis, directory)
        return response(portfolio_record(directory), 202)
    file_id = request.path_params.get('file_id')
    file = next((file for file in record['files'] if file['id'] == file_id), None)
    if file is None:
        return response({'error': '找不到此檔案。'}, 404)
    return FileResponse(document_path(directory, file), filename=file['name'], media_type='application/pdf',
                        headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


async def supplement_endpoint(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
    try:
        directory = path_for(request.path_params['portfolio_id'])
        category = request.path_params['category']
        if category not in LIBRARY_LIMITS:
            raise ValueError('只能補選多元表現、課程學習成果或其他備審文件。')
        body = await request.json()
        file_ids = body.get('fileIds') if isinstance(body, dict) else None
        if (not isinstance(file_ids, list) or not 1 <= len(file_ids) <= LIBRARY_LIMITS[category]
                or any(not isinstance(file_id, str) or not re.fullmatch(r'[a-f0-9]{32}', file_id) for file_id in file_ids)):
            raise ValueError('請勾選要補上的備審文件。')
        return response(await run_in_threadpool(supplement_documents, directory, category, file_ids), 202)
    except FileNotFoundError:
        return response({'error': '找不到這組備審或勾選的文件，請重新載入。'}, 404)
    except FileExistsError as error:
        return response({'error': str(error)}, 409)
    except ValueError as error:
        return response({'error': str(error)}, 400)


routes = [
    Route('/api/portfolio-library', library_endpoint, methods=['GET', 'POST']),
    Route('/api/portfolio-library/{file_id}', library_endpoint, methods=['DELETE']),
    Route('/api/portfolios', portfolios, methods=['GET', 'POST']),
    Route('/api/portfolios/{portfolio_id}/retry', portfolio_action, methods=['POST']),
    Route('/api/portfolios/{portfolio_id}/{category}', supplement_endpoint, methods=['POST']),
    Route('/api/portfolios/{portfolio_id}/files/{file_id}', portfolio_action),
]

"""Site text that administrators edit in the web app (Neon only).

Each document is one JSON row in public.site_content:
- 'user_guide': the user guide shown on the 使用說明 page.
- 'plans': the point packages and plan description on the landing and 購買方案 pages.
When a row does not exist, the web app shows its built-in default content.
"""
from threading import Lock
from uuid import UUID

from starlette.concurrency import run_in_threadpool
from starlette.routing import Route

import web_postgres as pg
from web_accounts import COOKIE, response
from web_admin import Forbidden, require_admin

AUDIENCES = ('all', 'free', 'paid', 'admin')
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
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('mainsu:site-content-schema', 0))")
            conn.execute(
                'CREATE TABLE IF NOT EXISTS public.site_content ('
                ' key text PRIMARY KEY,'
                ' content jsonb NOT NULL,'
                ' updated_at timestamptz NOT NULL DEFAULT now(),'
                ' updated_by uuid REFERENCES public.users(id) ON DELETE SET NULL)'
            )
        schema_ready = True


def text(value, name, limit, required=True):
    if not isinstance(value, str):
        raise ValueError(f'{name}格式不正確。')
    value = value.replace('\r\n', '\n').strip()
    if required and not value:
        raise ValueError(f'請填寫{name}。')
    if len(value) > limit:
        raise ValueError(f'{name}最多 {limit} 字。')
    return value


def whole(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{name}請填 {low} 到 {high} 之間的整數。')
    return value


def clean_guide(body):
    sections, faqs = body.get('sections'), body.get('faqs')
    if not isinstance(sections, list) or not isinstance(faqs, list):
        raise ValueError('資料格式不正確。')
    if not sections:
        raise ValueError('使用說明至少要有一個段落。')
    if len(sections) > 40 or len(faqs) > 60:
        raise ValueError('段落最多 40 個，常見問題最多 60 題。')
    seen = set()
    clean_sections = []
    for number, item in enumerate(sections, 1):
        if not isinstance(item, dict):
            raise ValueError('資料格式不正確。')
        section_id = text(item.get('id'), '段落代號', 40)
        if section_id in seen:
            raise ValueError('段落代號重複，請重新整理後再編輯。')
        seen.add(section_id)
        audience = item.get('audience', 'all')
        if audience not in AUDIENCES:
            raise ValueError('段落的顯示對象不正確。')
        clean_sections.append({
            'id': section_id,
            'title': text(item.get('title'), f'第 {number} 段的標題', 60),
            'summary': text(item.get('summary', ''), f'第 {number} 段的摘要', 200, required=False),
            'body': text(item.get('body', ''), f'第 {number} 段的內容', 6000, required=False),
            'audience': audience,
        })
    clean_faqs = []
    for number, item in enumerate(faqs, 1):
        if not isinstance(item, dict):
            raise ValueError('資料格式不正確。')
        audience = item.get('audience', 'all')
        if audience not in AUDIENCES:
            raise ValueError('常見問題的顯示對象不正確。')
        clean_faqs.append({
            'q': text(item.get('q'), f'第 {number} 題常見問題的問題', 120),
            'a': text(item.get('a'), f'第 {number} 題常見問題的回答', 1000),
            'audience': audience,
        })
    return {'sections': clean_sections, 'faqs': clean_faqs}


def clean_plans(body):
    packages, features = body.get('packages'), body.get('features')
    if not isinstance(packages, list) or not isinstance(features, list):
        raise ValueError('資料格式不正確。')
    if not 1 <= len(packages) <= 6:
        raise ValueError('方案要有 1 到 6 個。')
    if len(features) > 12:
        raise ValueError('方案特色最多 12 項。')
    clean_packages = []
    for number, item in enumerate(packages, 1):
        if not isinstance(item, dict):
            raise ValueError('資料格式不正確。')
        clean_packages.append({
            'name': text(item.get('name'), f'第 {number} 個方案的名稱', 30),
            'points': whole(item.get('points'), f'第 {number} 個方案的點數', 1, 1000),
            'bonus': whole(item.get('bonus'), f'第 {number} 個方案的贈點', 0, 1000),
            'price': whole(item.get('price'), f'第 {number} 個方案的價格', 0, 1000000),
            'note': text(item.get('note', ''), f'第 {number} 個方案的說明', 200, required=False),
        })
    return {
        'title': text(body.get('title'), '方案標題', 60),
        'subtitle': text(body.get('subtitle', ''), '方案副標題', 100, required=False),
        'description': text(body.get('description', ''), '購買方案頁說明', 200, required=False),
        'packages': clean_packages,
        'features': [text(item, f'第 {number} 項方案特色', 150) for number, item in enumerate(features, 1)],
    }


DOCUMENTS = {'guide': ('user_guide', clean_guide), 'plans': ('plans', clean_plans)}


def load(name):
    key = DOCUMENTS[name][0]
    ensure_schema()
    with pg.connect() as conn:
        row = conn.execute(
            'SELECT c.content, c.updated_at, u.display_name FROM public.site_content c '
            'LEFT JOIN public.users u ON u.id=c.updated_by WHERE c.key=%s', (key,),
        ).fetchone()
    if row is None:
        return {'content': None, 'updatedAt': None, 'updatedBy': None}
    return {'content': row['content'], 'updatedAt': row['updated_at'].isoformat(), 'updatedBy': row['display_name']}


def save(name, admin_id, body):
    key, clean = DOCUMENTS[name]
    content = clean(body)
    ensure_schema()
    with pg.connect() as conn:
        conn.execute(
            'INSERT INTO public.site_content (key, content, updated_at, updated_by) VALUES (%s,%s,now(),%s) '
            'ON CONFLICT (key) DO UPDATE SET content=EXCLUDED.content, updated_at=now(), updated_by=EXCLUDED.updated_by',
            (key, pg.jsonb(content), UUID(admin_id)),
        )
    return load(name)


def reset(name):
    ensure_schema()
    with pg.connect() as conn:
        conn.execute('DELETE FROM public.site_content WHERE key=%s', (DOCUMENTS[name][0],))
    return load(name)


async def read_endpoint(request):
    """The guide needs a signed-in account (checked in protect_workspaces); plans are public."""
    if not pg.enabled():
        return response({'content': None, 'updatedAt': None, 'updatedBy': None})
    return response(await run_in_threadpool(load, request.url.path.rstrip('/').rsplit('/', 1)[-1]))


async def admin_endpoint(request):
    if request.headers.get('sec-fetch-site') == 'cross-site':
        return response({'error': '請從 MAINSU 網頁操作。'}, 403)
    name = request.url.path.rstrip('/').rsplit('/', 1)[-1]
    try:
        admin = await run_in_threadpool(require_admin, request.cookies.get(COOKIE, ''))
        if admin is None:
            return response({'error': '請先登入。'}, 401)
        if request.method == 'DELETE':
            return response(await run_in_threadpool(reset, name))
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('資料格式不正確。')
        return response(await run_in_threadpool(save, name, admin['id'], body))
    except Forbidden as error:
        return response({'error': str(error)}, 403)
    except (ValueError, TypeError) as error:
        return response({'error': str(error) if type(error) is ValueError else '資料格式不正確。'}, 400)


routes = [route for name in DOCUMENTS for route in (
    Route(f'/api/{name}', read_endpoint, methods=['GET']),
    Route(f'/api/admin/{name}', admin_endpoint, methods=['PUT', 'DELETE']),
)]

"""Common question bank topics added after the portfolio topics of a paid interview.

Questions come from public.question_bank (seeded from config/common_questions.json the first time).
Departments without a bank get the generic fallback questions with the department name filled in.
"""
import json
import random
import re
from hashlib import sha256
from pathlib import Path
from threading import Lock

import web_postgres as pg
from question_rotation import norm

CONFIG = Path(__file__).parent / 'interview_gap_detection' / 'config' / 'common_questions.json'
COMMON_TYPE = '常見問題'
QUESTIONS_PER_INTERVIEW = 2
# One question always looks ahead (future and careers); the other is a different kind.
FIRST_KINDS = ('未來展望', '職涯規劃')
seed_lock = Lock()
seeded = set()


def config():
    return json.loads(CONFIG.read_text(encoding='utf-8'))


def group_for(department):
    return next((group for group in config()['groups']
                 if any(word in (department or '') for word in group['match'])), None)


def seed(group):
    """Copy the bank in the repository into Neon once, so every computer uses the same question IDs."""
    name = group['discipline_group']
    if name in seeded:
        return
    with seed_lock, pg.connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('mainsu:question-bank-seed', 0))")
        exists = conn.execute('SELECT 1 FROM public.question_bank WHERE discipline_group=%s LIMIT 1', (name,)).fetchone()
        if not exists:
            for item in group['questions']:
                conn.execute(
                    'INSERT INTO public.question_bank (question_text, discipline_group, question_type, '
                    'evaluation_focus, source, source_year) VALUES (%s,%s,%s,%s,%s,%s)',
                    (item['text'], name, item['type'], pg.jsonb(item['focus']), group['source'], group['source_year']),
                )
        seeded.add(name)


def bank(department):
    group = group_for(department)
    if group is None:
        return [{'id': None, 'type': item['type'], 'text': item['text'].format(department=department),
                 'focus': item['focus']} for item in config()['fallback']]
    if pg.enabled():
        seed(group)
        active_texts = [item['text'] for item in group['questions']]
        with pg.connect() as conn:
            # Retired built-in questions can still be referenced by earlier interviews.
            rows = conn.execute('SELECT id, question_type, question_text, evaluation_focus FROM public.question_bank '
                                'WHERE discipline_group=%s '
                                'AND (source IS DISTINCT FROM %s OR question_text = ANY(%s))',
                                (group['discipline_group'], group['source'], active_texts)).fetchall()
        if rows:
            return [{'id': str(row['id']), 'type': row['question_type'], 'text': row['question_text'],
                     'focus': row['evaluation_focus'] or []} for row in rows]
    return [{'id': None, 'type': item['type'], 'text': item['text'], 'focus': item['focus']}
            for item in group['questions']]


def asked_recently(records):
    asked = set()
    for record in records:
        for topic in (record.get('snapshot') or {}).get('topics', []):
            if topic.get('type') == COMMON_TYPE:
                asked.add(norm(topic.get('question')))
    return asked


def intro_topic(department):
    """The fixed self-introduction, the same one the full interview starts with."""
    from interview_gap_detection.config import QUESTION_BANK_CONFIG

    intro = dict(QUESTION_BANK_CONFIG['intro'])
    intro.update(question=intro['question'].format(department=department),
                 answer_limit=90, max_followups=1, event_id=None)
    return intro


def _rotate_practice_questions(pool, recent, rng, count):
    last_seen = _question_recency(recent)
    remaining = {practice_question_key(q['text']): q for q in pool}
    picked = []
    while remaining and len(picked) < count:
        oldest = max(last_seen.get(key, len(recent)) for key in remaining)
        candidates = [q for key, q in remaining.items() if last_seen.get(key, len(recent)) == oldest]
        preferred = ([q for q in candidates if q['type'] in FIRST_KINDS] if not picked
                     else [q for q in candidates if q['type'] not in {prior['type'] for prior in picked}])
        chosen = rng.choice(preferred or candidates)
        picked.append(chosen)
        del remaining[practice_question_key(chosen['text'])]
    return picked


def pick_common_topics(department, recent_records, rng=random, count=QUESTIONS_PER_INTERVIEW, *, recent_questions=None):
    pool = bank(department)
    if recent_questions is not None:
        picked = _rotate_practice_questions(pool, recent_questions, rng, count)
    else:
        asked = asked_recently(recent_records)
        fresh = [q for q in pool if norm(q['text']) not in asked] or pool
        first_choices = [q for q in fresh if q['type'] in FIRST_KINDS] or fresh
        picked = [rng.choice(first_choices)]
        while len(picked) < count:
            # Each further question is of a kind not asked yet in this session, when possible.
            rest = ([q for q in fresh if q not in picked and q['type'] not in {p['type'] for p in picked}]
                    or [q for q in fresh if q not in picked] or [q for q in pool if q not in picked])
            if not rest:
                break
            picked.append(rng.choice(rest))
    return [{
        'type': COMMON_TYPE, 'event': f"常見題庫・{q['type']}", 'event_id': None, 'question_bank_id': q['id'],
        'source': '常見題庫（不對照備審）', 'portfolio_role': '不適用（常見題庫題目沒有對應的備審內容）',
        'question': q['text'], 'check_aspects': list(q['focus']), 'max_followups': 2, 'answer_limit': 120,
    } for q in picked[:count]]

KEYWORD_PROMPTS = (
    (('人工智慧', '生成式 AI', '機器學習', 'AI'), (
        ('假如 AI 給的答案和課本不同，你會先去哪裡查？', '你會怎麼驗證它提供的結果可不可靠？'),
        ('做分組報告時，你會請 AI 幫忙哪一步？', '哪些工作你會交給它，哪些會保留人工判斷？為什麼？'),
        ('交作業時，你會怎麼告訴老師哪個部分用了 AI？', '如果把作品交給別人，你會怎麼交代自己在哪些部分用了這個工具？'))),
    (('資料庫', 'SQL', '試算表', 'Excel', '出席表', '班費', '社費'), (
        ('要做一張班級出席表，你會先記下哪一項資料？', '你會怎麼規劃資料欄位，又如何檢查資料有沒有錯誤？'),
        ('表格裡同一個名字出現兩次，你會先確認什麼？', '如果資料量增加十倍，你會先改善哪個處理步驟？'),
        ('把社費表交給下一位總務時，你會先提醒他哪一件事？', '如果需要把資料交接給下一位使用者，你會先準備哪些說明？'))),
    (('存取權限', '權限', '個資', '隱私', '資安'), (
        ('班上要分享出席表。你覺得哪些人需要看到同學的姓名？', '你會怎麼降低這方面的風險？'),
        ('分組名單不小心貼到公開群組，你會先做什麼？', '如果時間只夠做一項預防措施，你會優先做什麼？為什麼？'),
        ('要確認只有組員看得到分組資料，你會怎麼檢查？', '你會用什麼方法確認你提出的防範措施確實有作用？'))),
    (('程式設計', 'Python', '程式', '網站', '系統'), (
        ('學校有哪一件小事，你想用程式或網站做得更方便？', '可以舉個例子，說明你會怎麼著手嗎？'),
        ('做出第一版後，你會先請誰幫忙試用？', '你會請誰試用？想從他們的回饋確認什麼？'),
        ('只能先做好一個功能的話，你會選哪一個？', '如果第一版只能做一項功能，你會先做哪一項？為什麼？'))),
    (('專題', '比賽', '社團', '實習', '團隊', '分工'), (
        ('在這樣的小組活動裡，你最想負責哪一件事？', '你自己具體負責了什麼，又怎麼確認成果？'),
        ('下一次分組時，你會想試哪一種不同的分工方式？', '如果能重來一次，你會優先調整哪個環節？為什麼？'),
        ('隊友和你意見不同時，你會先怎麼開口？', '這段經驗中最需要和其他人協調的是哪件事？你是怎麼處理的？'))),
    (('自學', '證照', '研究', '課程', '就業', '升學'), (
        ('這個星期，你想先做哪件小事來試試看？', '你下一步會先做什麼？你會怎麼知道自己有達到目標？'),
        ('放學後只有半小時的話，你會從計畫的哪一部分開始？', '如果進度落後，你會先調整哪一部分計畫？'),
        ('遇到卡住的地方，你會先找誰請教？', '你會找誰請教？最想先從對方身上了解什麼？'))),
    (('作業', '筆記', '複習', '閱讀'), (
        ('遇到一份看不懂的作業，你會怎麼找出自己卡在哪裡？', None),
        ('下次複習時，你會怎麼知道自己真的懂了？', None),
        ('同學借看你的筆記時，你會先跟他說明哪個部分？', None))),
    (('備份', '還原', '副本'), (
        ('報告前一晚發現檔案不見了，你會先去哪裡找備份？', None),
        ('小組的報告還在修改，你會怎麼讓大家找得到最新版？', None),
        ('存了一份備份之後，你會怎麼確認它打得開？', None))),
)
ASPECT_PROMPTS = (
    (('理由', '動機', '考量', '興趣'), '哪一件小事讓你有這個想法？'),
    (('方法', '做法', '作法', '步驟', '行動'), '真的要試一次的話，你會先做哪一步？'),
    (('成果', '結果', '影響', '效益'), '你會看哪一個小變化，確認你的做法有幫助？'),
    (('例子', '經驗', '情境'), '能分享一個在學校遇過的例子嗎？'),
)

# Preserve rotation keys when a student resumes a session with the older wording.
_preset_aliases = {
    norm(text): norm(legacy or prompt)
    for _, prompts in KEYWORD_PROMPTS for prompt, legacy in prompts
    for text in (prompt, legacy) if text is not None
}


def practice_question_key(question):
    text = norm(question)
    if question.startswith('你剛才提到「'):
        prompt = norm(question.partition('」，')[2])
        if prompt in _preset_aliases:
            text = prompt
    return sha256(_preset_aliases.get(text, text).encode()).hexdigest()


def _question_recency(questions):
    return {key: index for index, key in reversed(list(enumerate(questions)))}


def _keyword_match(term, text):
    pattern = rf'(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])' if term.isascii() else re.escape(term)
    return re.search(pattern, text, re.IGNORECASE)


def keyword_followup(topic, answer, asked_questions, recent_questions=()):
    previous = {practice_question_key(question) for question in asked_questions}
    current_question = topic.get('question', '')
    last_seen = _question_recency(recent_questions)
    relevant, other = [], []
    for terms, variants in KEYWORD_PROMPTS:
        prompts = [prompt for prompt, _ in variants]
        if any(practice_question_key(prompt) in previous for prompt in prompts):
            continue
        prompt = max(prompts, key=lambda text: last_seen.get(practice_question_key(text), len(recent_questions)))
        matches_topic = any(_keyword_match(term, current_question) for term in terms)
        candidates = relevant if matches_topic else other
        candidates.extend((term, prompt) for term in terms)
    aspects = []
    for focus in topic.get('check_aspects', []):
        if isinstance(focus, str) and len(focus) >= 2:
            prompt = next((text for terms, text in ASPECT_PROMPTS if any(term in focus for term in terms)),
                          '能用一個身邊的例子說明你的想法嗎？')
            if practice_question_key(prompt) not in last_seen:
                aspects.append((focus, prompt))
    for term, prompt in relevant + other + aspects:
        match = _keyword_match(term, answer)
        if match and practice_question_key(prompt) not in previous:
            return {'follow_up_question': prompt, 'targets_outside_portfolio': False,
                    'follow_up_reason': f'針對回答中的關鍵字「{match[0]}」追問'}
    return None

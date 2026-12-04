"""Common question bank topics added after the portfolio topics of a paid interview.

Questions come from public.question_bank (seeded from config/common_questions.json the first time).
Departments without a bank get the generic fallback questions with the department name filled in.
"""
import json
import random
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
    if not pg.enabled():
        return [{'id': None, 'type': item['type'], 'text': item['text'], 'focus': item['focus']}
                for item in group['questions']]
    seed(group)
    with pg.connect() as conn:
        rows = conn.execute('SELECT id, question_type, question_text, evaluation_focus FROM public.question_bank '
                            'WHERE discipline_group=%s', (group['discipline_group'],)).fetchall()
    return [{'id': str(row['id']), 'type': row['question_type'], 'text': row['question_text'],
             'focus': row['evaluation_focus'] or []} for row in rows]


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


def pick_common_topics(department, recent_records, rng=random, count=QUESTIONS_PER_INTERVIEW):
    pool = bank(department)
    asked = asked_recently(recent_records)
    fresh = [q for q in pool if norm(q['text']) not in asked] or pool
    first_choices = [q for q in fresh if q['type'] in FIRST_KINDS] or fresh
    first = rng.choice(first_choices)
    picked = [first]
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

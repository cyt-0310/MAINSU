"""Text interview state machine for steps 6-12. Services are injected for testing."""
import math
import time
import copy
from datetime import datetime, timezone
from interview_gap_detection.api_retry import retry_clock
from interview_gap_detection.answer_content import no_content_reason
from bridge import validate_details
from interview_gap_detection.gap_detection import detect_gap
from interview_gap_detection.config import MIN_FOLLOWUP_REMAINING_SECONDS


class InterviewSession:
    def __init__(self, topics, services, clock=time.monotonic):
        # Full interview: self-introduction, 1-2 portfolio topics, then up to 2 common question bank topics.
        # Question bank practice: self-introduction, then 1-3 common question bank topics.
        practice = (len(topics) >= 2 and topics[0]['type'] == '自我介紹'
                    and all(t['type'] == '常見問題' for t in topics[1:]))
        if practice:
            if len(topics) > 4:
                raise ValueError('Practice has a self-introduction and at most 3 common questions')
        else:
            kinds = [t['type'] for t in topics[1:]]
            portfolio = kinds.count('學習歷程')
            if not topics or topics[0]['type'] != '自我介紹' or any(k not in ('學習歷程', '常見問題') for k in kinds):
                raise ValueError('Only intro, portfolio events and common questions are allowed')
            if not 1 <= portfolio <= 2 or len(kinds) - portfolio > 2 or kinds[:portfolio] != ['學習歷程'] * portfolio:
                raise ValueError('Require intro, 1-2 portfolio event topics, then up to 2 common questions')
        self.practice = practice
        self.duration_limit = 900 if practice else 1200
        self.topics, self.services, self.clock = topics, services, clock
        self.started = clock()
        self.index = -1
        self.total_questions = 0
        self.outside_followups = 0
        self.finished = False
        self.log = []
        self.active = None
        self.pending = None
        self.pending_answer = None
        self._queued_at = None
        self.recent_practice_questions = ()

    def exclude_time(self, seconds):
        self.started += seconds
        if self.active is not None:
            self.active['started'] += seconds
        if self.pending is not None:
            self.pending['asked_at'] += seconds

    def queue_answer(self, answer, timed_out=False):
        """Persist this buffer before doing any model work."""
        if self.pending_answer is not None:
            raise RuntimeError('上一份回答尚待分析，請先重試或保存離開')
        if self.finished or self.pending is None:
            raise RuntimeError('No pending question')
        if not isinstance(answer, str):
            raise ValueError('請輸入文字回答')
        age = self.clock() - self.pending['asked_at']
        self.pending_answer = {'answer': answer, 'timed_out': timed_out or age >= (90 if self._intro_topic() else 120),
                               'answer_elapsed': age}
        self._queued_at = self.clock()

    def process_answer(self):
        """Commit a whole turn, or restore it with the submitted answer intact."""
        if self.pending_answer is None:
            raise RuntimeError('No submitted answer to process')
        self.exclude_time(self.clock() - self._queued_at)
        self._queued_at = None
        fields = ('started', 'index', 'total_questions', 'outside_followups', 'finished',
                  'active', 'pending', 'log', 'pending_answer')
        before = {name: copy.deepcopy(getattr(self, name)) for name in fields}
        started = self.clock()
        try:
            with retry_clock(self.exclude_time):
                result = self._submit_queued()
        except BaseException:
            for name, value in before.items():
                setattr(self, name, value)
            self.exclude_time(self.clock() - started)
            self._queued_at = self.clock()
            raise
        self.pending_answer = None
        return result

    def runtime_state(self):
        now = self.clock() if self._queued_at is None else self._queued_at
        state = {name: copy.deepcopy(getattr(self, name)) for name in
                 ('index', 'total_questions', 'outside_followups', 'finished', 'active', 'pending', 'pending_answer')}
        state.update(version=1, elapsed=max(0, now - self.started))
        if state['active'] is not None:
            state['active']['elapsed'] = max(0, now - state['active'].pop('started'))
        if state['pending'] is not None:
            state['pending']['elapsed'] = max(0, now - state['pending'].pop('asked_at'))
        return state

    @classmethod
    def restore(cls, snapshot, services, clock=time.monotonic):
        state = copy.deepcopy(snapshot.get('runtime'))
        if not state or state.get('version') != 1:
            raise RuntimeError('這份舊紀錄沒有恢復狀態，無法接續；請使用新版重新開始一次面試')
        session = cls(snapshot['topics'], services, clock)
        now = clock()
        session.started = now - state['elapsed']
        for name in ('index', 'total_questions', 'outside_followups', 'finished', 'active', 'pending', 'pending_answer'):
            setattr(session, name, state[name])
        if session.active is not None:
            session.active['started'] = now - session.active.pop('elapsed')
        if session.pending is not None:
            session.pending['asked_at'] = now - session.pending.pop('elapsed')
        session.log = copy.deepcopy(snapshot['log'])
        session._queued_at = now if session.pending_answer is not None else None
        return session

    def elapsed(self):
        return max(0, self.clock() - self.started)

    def topic_elapsed(self):
        return max(0, self.clock() - self.active['started'])

    def _log(self, kind, **values):
        self.log.append({'kind': kind, 'elapsed': round(self.elapsed(), 3), **values})

    def _finish(self, reason):
        self.finished = True
        self.pending = None
        self._log('interview_end', reason=reason, total_questions=self.total_questions)
        return {'kind': 'finished', 'reason': reason}

    def _end_topic(self, reason):
        self._log('topic_end', topic_index=self.index, reason=reason,
                  followups=self.active['followups'], topic_elapsed=round(self.topic_elapsed(), 3),
                  details=self.active['details'])
        self.pending = None
        return self._next_topic()

    def _next_topic(self):
        if self.duration_limit - self.elapsed() < MIN_FOLLOWUP_REMAINING_SECONDS or self.total_questions >= 15:
            return self._finish('全場剩餘時間不足或題數達上限')
        self.index += 1
        if self.index >= len(self.topics):
            return self._finish('所有主題已完成')
        self.active = {'started': self.clock(), 'followups': 0, 'rephrased': False,
                       'qa_history': [], 'details': None}
        return self._ask(self.topics[self.index]['question'], 'main')

    def _ask(self, text, kind):
        if kind != 'restate':
            self.total_questions += 1
        answer_limit = 90 if self._intro_topic() else 120
        final = self.total_questions >= 15 or self.duration_limit - self.elapsed() < answer_limit
        self.pending = {'kind': 'question', 'question_kind': kind, 'text': text,
                        'topic_index': self.index, 'asked_at': self.clock(),
                        'answer_limit': answer_limit, 'final': final}
        self._log('question', question_kind=kind, text=text, topic_index=self.index,
                  total_questions=self.total_questions, asked_at=datetime.now(timezone.utc).isoformat())
        return self.pending

    def _intro_topic(self):
        return 0 <= self.index < len(self.topics) and self.topics[self.index]['type'] == '自我介紹'

    def start(self):
        if self.active is not None or self.finished:
            raise RuntimeError('Interview has already started')
        return self._next_topic()

    def remaining_answer_seconds(self):
        if self.finished or self.pending is None:
            return 0
        if 'answer_limit' in self.pending:
            remaining = self.pending['answer_limit'] - (self.clock() - self.pending['asked_at'])
            return max(0, remaining)
        limit = 90 if self._intro_topic() else 120
        return max(0, min(limit - (self.clock()-self.pending['asked_at']),
                          240-self.topic_elapsed(), self.duration_limit-self.elapsed()))

    def _followup_time_guard(self):
        """Reserve an answer window before generation and again before asking."""
        minimum = MIN_FOLLOWUP_REMAINING_SECONDS
        if self.duration_limit - self.elapsed() < minimum:
            reason = f'全場剩餘時間不足 {minimum} 秒，不再追問'
            self._log('topic_end', topic_index=self.index, reason=reason,
                      followups=self.active['followups'], details=self.active['details'])
            return self._finish(reason)
        if 240 - self.topic_elapsed() < minimum:
            return self._end_topic(f'本主題剩餘時間不足 {minimum} 秒，不再追問')
        return None

    def submit(self, answer, timed_out=False):
        self.queue_answer(answer, timed_out)
        return self.process_answer()

    def _restate(self, reason):
        if any(event.get('question_kind') == 'restate' for event in self.log):
            return self._end_topic(reason)
        time_end = self._followup_time_guard()
        if time_end is not None:
            return time_end
        self.active['rephrased'] = True
        return self._ask(self.pending['text'], 'restate')

    def _intro(self, topic):
        if self.active['followups']:
            return self._end_topic('自我介紹追問已完成')
        time_end = self._followup_time_guard()
        if time_end is not None:
            return time_end
        followup = self.services.intro_followup(topic, self.active['qa_history'])
        if not followup:
            return self._end_topic('自介沒有可追問的備審外重要內容')
        return self._ask_followup(followup)

    def _asked_questions(self):
        return [event['text'] for event in self.log if event['kind'] == 'question']

    def _ask_followup(self, followup):
        time_end = self._followup_time_guard()
        if time_end is not None:
            return time_end
        if self.practice:
            from question_rotation import norm

            if norm(followup['follow_up_question']) in {norm(question) for question in self._asked_questions()}:
                return self._end_topic('追問內容已在本場詢問')
        self.active['followups'] += 1
        self.outside_followups += int(followup['targets_outside_portfolio'])
        self._log('followup_reason', topic_index=self.index, **followup)
        return self._ask(followup['follow_up_question'], 'followup')

    def _keyword_practice_turn(self, topic, answer, final):
        from common_questions import keyword_followup

        if final:
            return self._finish('最後一題作答已完成')
        if self.topic_elapsed() >= 240:
            return self._end_topic('本主題時間達 4 分鐘')
        if self.active['followups'] >= topic['max_followups']:
            return self._end_topic('本主題追問已完成')
        history = self.active['qa_history']
        history.append((self.pending['text'], answer))
        followup = keyword_followup(topic, answer, self._asked_questions(), self.recent_practice_questions)
        if not followup:
            return self._end_topic('回答中沒有新的關鍵字可供追問')
        return self._ask_followup(followup)

    def _submit_queued(self):
        answer = self.pending_answer['answer']
        timed_out = self.pending_answer['timed_out']
        topic = self.topics[self.index]
        answer_elapsed = self.pending_answer['answer_elapsed']
        self._log('answer', topic_index=self.index, question=self.pending['text'],
                  answer=answer, answer_elapsed=round(answer_elapsed, 3), timed_out=timed_out,
                  submitted_by='timeout' if timed_out else 'enter')
        final = (self.pending.get('final') or self.total_questions >= 15 or self.elapsed() >= self.duration_limit)
        no_content = no_content_reason(answer)
        if no_content:
            self._log('answer_check', topic_index=self.index, has_content=False,
                      reason=no_content, relevance_computed=False,
                      live_relevance=0 if timed_out and not answer.strip() else None)
            if final:
                return self._finish('最後一題作答已完成')
            return self._restate('未實質作答，且本場重述機會已用完')
        if topic.get('keyword_followups'):
            return self._keyword_practice_turn(topic, answer, final)
        if self._intro_topic() and final:
            return self._finish('最後一題作答已完成')
        relevance = self.services.relevance(self.pending['text'], answer)
        score = relevance['relevance_score']
        if not isinstance(score, (int, float)) or not math.isfinite(score):
            raise ValueError('Invalid relevance score')
        relevance_status = '切題' if score >= .6 else ('可能離題' if score >= .4 else '離題')
        if self._intro_topic():
            self._log('analysis', topic_index=self.index, relevance=relevance,
                      relevance_scope='current_question', relevance_status=relevance_status)
            if score < .4:
                return self._restate('回答相關度低於 0.4，且本場重述機會已用完')
            self.active['qa_history'].append((self.pending['text'], answer))
            return self._intro(topic)
        self.active['qa_history'].append((self.pending['text'], answer))
        assessment = self.services.assess(topic, self.active['qa_history'])
        validate_details(assessment['details'])
        gap = detect_gap(assessment['details'], self.active['details'],
                         self.active['followups'], 2,
                         self.total_questions, self.elapsed(), self.topic_elapsed())
        self.active['details'] = gap['details']
        self._log('analysis', topic_index=self.index, relevance=relevance, relevance_scope='current_question',
                  relevance_status=relevance_status,
                  assessment=assessment, gap=gap)
        # Overall/time limits precede relevance and completeness decisions.
        if final or gap['decision'] == 'end_interview':
            reason = gap['reason'] if gap['decision'] == 'end_interview' else '最後一題已完成檢核'
            self._log('topic_end', topic_index=self.index, reason=reason)
            return self._finish(reason)
        if self.topic_elapsed() >= 240:
            return self._end_topic('本主題時間達 4 分鐘')
        if score < .4:
            return self._restate('回答相關度低於 0.4，且本場重述機會已用完')
        if gap['decision'] == 'switch_topic':
            return self._end_topic(gap['reason'])
        time_end = self._followup_time_guard()
        if time_end is not None:
            return time_end
        followup = self.services.followup(topic, self.active['qa_history'], gap, False)
        if followup['targets_outside_portfolio'] and topic['type'] != '常見問題':
            return self._end_topic('生成追問不符合備審外內容限制')
        # Model latency counts toward topic and overall clocks.
        if self.elapsed() >= self.duration_limit:
            return self._finish(f'全場時間達 {self.duration_limit // 60} 分鐘')
        if self.topic_elapsed() >= 240:
            return self._end_topic('本主題時間達 4 分鐘')
        return self._ask_followup({**followup, 'gap_items': gap['gap_items']})

    def snapshot(self):
        from results_summary import build_summary
        runtime = self.runtime_state()
        snapshot = {'schema_version': 1, 'scope': 'steps_2_to_12_text_only',
                'finished': self.finished, 'elapsed': round(runtime['elapsed'], 3),
                'runtime': runtime,
                'total_questions': self.total_questions, 'topics': self.topics, 'log': self.log}
        snapshot['summary'] = build_summary(snapshot)
        return snapshot

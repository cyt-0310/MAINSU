import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import web_interviews as web
from question_rotation import rotate_questions, portfolio_identity, ANGLES
from test_text_pipeline import topics

class RotationTests(unittest.TestCase):
    def test_four_consecutive_plans_and_resume(self):
        with TemporaryDirectory() as temp:
            directory=Path(temp)
            (directory/'prepared').mkdir()
            web.write_json(directory/'prepared'/'topics.json', topics())
            web.write_json(directory/'submission.json', {})
            with patch.object(web,'session_root',return_value=directory/'sessions'), patch.object(web,'path_for',return_value=directory), patch.object(web,'portfolio_record',return_value={'status':'ready'}):
                payload={'school':'Test','department':'Test','mode':'text'}
                plans=[]
                for _ in range(5):
                    result=web.start(payload)
                    record=web.read_json(web.file_for(result['id']))
                    plan=record['snapshot']['topics']
                    # Two common question bank topics follow the portfolio topics.
                    self.assertEqual([t['type'] for t in plan[-2:]], ['常見問題', '常見問題'])
                    portfolio=[t for t in plan if t['type']=='學習歷程']
                    for previous in plans[-3:]:
                        self.assertEqual(plan[0]['question'], previous[0]['question'])
                        for new,old in zip(portfolio,[t for t in previous if t['type']=='學習歷程']):
                            self.assertNotEqual(new['question'],old['question'])
                            self.assertNotEqual(new['question_angle'],old['question_angle'])
                    plans.append(plan)
                    self.assertEqual(web.resume_or_start(payload)['id'],result['id'])
                    record['snapshot']['log'].extend(
                        {'kind':'question','question_kind':'main','topic_index':i,'text':topic['question']}
                        for i, topic in enumerate(plan) if i > 0)
                    web.save_session(record)
                self.assertEqual(plans[0][1]['question_angle'],plans[4][1]['question_angle'])

    def test_start_new_requires_the_previous_interview_to_be_resolved(self):
        with TemporaryDirectory() as temp:
            directory=Path(temp)
            (directory/'prepared').mkdir()
            web.write_json(directory/'prepared'/'topics.json', topics())
            web.write_json(directory/'submission.json', {})
            with patch.object(web,'session_root',return_value=directory/'sessions'), patch.object(web,'path_for',return_value=directory), patch.object(web,'portfolio_record',return_value={'status':'ready'}):
                payload={'school':'Test','department':'Test','mode':'text'}
                first=web.resume_or_start(payload)
                request = {**payload, 'new': True, 'requestId': 'request-0001'}
                with self.assertRaises(web.UnfinishedInterview):
                    web.start_new(request)
                self.assertEqual(web.resume_or_start(payload)['id'], first['id'])
                self.assertTrue(web.abandon(first['id'])['deleted'])
                second = web.start_new(request)
                self.assertNotEqual(second['id'], first['id'])
                self.assertEqual(web.start_new(request)['id'], second['id'])
                self.assertEqual([item['id'] for item in web.saved_sessions(False)], [second['id']])
                with self.assertRaises(ValueError):
                    web.start_new({**payload, 'new': True})
                record=web.read_json(web.file_for(second['id']))
                record['snapshot']['runtime']['finished']=True
                web.save_session(record)
                with self.assertRaises(ValueError):
                    web.abandon(second['id'])

    def test_question_bank_practice_needs_no_portfolio(self):
        from test_text_pipeline import Clock
        from interview_session import InterviewSession
        with TemporaryDirectory() as temp:
            with patch.object(web, 'session_root', return_value=Path(temp)/'sessions'), \
                    patch.object(web.pg, 'enabled', return_value=False):
                info=web.start_new({'school':'輔仁大學','department':'資訊管理學系','mode':'text','new':True,
                                    'practice':True,'requestId':'practice-0001'})
                record=web.read_json(web.file_for(info['id']))
        self.assertTrue(record['practice'])
        self.assertEqual(record['practicePlan'], 'free')
        self.assertEqual(info['practicePlan'], 'free')
        self.assertEqual([t['type'] for t in record['snapshot']['topics']], ['自我介紹']+['常見問題']*3)
        self.assertEqual(info['topicTypes'], ['自我介紹']+['常見問題']*3)
        # Self-introduction first (90 seconds), then common questions (120 seconds) with follow-ups.
        clock=Clock()
        session=InterviewSession(record['snapshot']['topics'], None, clock)
        first=session.start()
        self.assertEqual(first['answer_limit'], 90)
        kinds=[]
        event=first
        while event.get('kind')!='finished':
            kinds.append((event['topic_index'], event['question_kind']))
            clock.advance(30)
            event=session.submit('這是一段測試用的完整回答內容，我運用資料庫完成了專題。')
        self.assertEqual({i for i,_ in kinds}, {0,1,2,3})
        self.assertEqual(kinds.count((0, 'followup')), 1)
        self.assertIn((1,'followup'), kinds)
        followups = [item for item in session.log if item['kind'] == 'followup_reason']
        self.assertTrue(all('關鍵字' in item['follow_up_reason'] for item in followups))
        self.assertFalse(any(item['kind'] == 'analysis' for item in session.log))

    def test_free_practice_advances_without_a_keyword(self):
        from common_questions import intro_topic, pick_common_topics
        from interview_session import InterviewSession

        plan = [intro_topic('統計資訊學系'), *pick_common_topics('統計資訊學系', [], count=3)]
        for topic in plan:
            topic['keyword_followups'] = True
        session = InterviewSession(plan, None)
        session.start()
        next_question = session.submit('我最喜歡觀察身邊的事情，遇到不懂的地方會主動問老師。')
        self.assertEqual(next_question['topic_index'], 1)
        self.assertEqual(next_question['question_kind'], 'main')

    def test_free_practice_reuses_the_least_recent_question_when_the_pool_is_exhausted(self):
        from common_questions import pick_common_topics, practice_question_key

        bank = [{'id': None, 'text': f'練習題目 {number}', 'type': '職涯規劃' if number == 1 else '學習規劃', 'focus': []}
                for number in range(1, 5)]
        seen = [practice_question_key(question['text']) for question in bank]
        with patch('common_questions.bank', return_value=bank):
            picked = pick_common_topics('管理', [], count=3, recent_questions=seen)
        self.assertEqual([topic['question'] for topic in picked], [q['text'] for q in reversed(bank[1:])])

    def test_practice_report_follows_the_saved_plan(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        from uuid import uuid4

        request = {'school': '輔仁大學', 'department': '統計資訊學系', 'mode': 'text'}
        for starting_plan, limit in (('free', 3), ('paid', None)):
            with self.subTest(starting_plan=starting_plan):
                owner = web.pg.owner.set(str(uuid4()))
                try:
                    connection = Mock()
                    connection.execute.return_value.fetchall.return_value = []
                    with patch.object(web, 'practice_quota', return_value={'limit': limit, 'remaining': limit}), \
                            patch.object(web, 'session_records', return_value=[]), \
                            patch.object(web.pg, 'connect', return_value=nullcontext(connection)), \
                            patch.object(web.pg, 'save_interview') as save:
                        web.start_practice(request)
                    record = save.call_args.args[2]
                    self.assertEqual(record['practicePlan'], starting_plan)
                    record['answers'] = [{'text': '一次回答'}, {'text': '補充回答'}]
                    record['snapshot']['summary']['topics'][1]['scores'] = {'trait': 80}
                    record['report_review'] = {'version': 4, 'complete': True, 'questions': [
                        {'number': 1, 'advice': '第一則建議', 'relevance': 60},
                        {'number': 2, 'advice': '第二則建議', 'relevance': 90},
                    ]}
                    rows = [{'topicIndex': 1, 'analysisScores': {'trait': 80}}] * 2
                    with patch.object(web, 'question_details', return_value=rows), \
                            patch.object(web, 'practice_quota', side_effect=AssertionError('Current plan must not be queried')):
                        info = web.view(record)
                        record.pop('practicePlan')
                        self.assertEqual(web.view(record), info)
                        for topic in record['snapshot']['topics']:
                            topic.pop('keyword_followups', None)
                        unknown = web.view(record)
                    self.assertIsNone(unknown['practicePlan'])
                    self.assertNotIn('scores', unknown['summary']['topics'][1])
                    self.assertEqual(info['practicePlan'], starting_plan)
                    if starting_plan == 'free':
                        self.assertEqual(info['reportReview']['questions'], [
                            {'number': 1, 'advice': '第一則建議'},
                            {'number': 2, 'advice': '第二則建議'},
                        ])
                        self.assertNotIn('scores', info['summary']['topics'][1])
                        self.assertNotIn('analysisScores', info['answers'][0])
                    else:
                        self.assertEqual(info['summary']['topics'][1]['scores']['trait'], 80)
                        self.assertEqual(info['reportReview']['questions'][1]['relevance'], 90)
                finally:
                    web.pg.owner.reset(owner)

    def test_new_interview_needs_one_two_two(self):
        intro = {'type': '自我介紹'}
        portfolio = {'type': '學習歷程'}
        common = {'type': '常見問題'}
        web.check_new_interview_topics([intro, portfolio, portfolio, common, common])
        for plan in ([intro, portfolio, common, common], [intro, portfolio, portfolio, common],
                     [intro, portfolio, portfolio], [intro, portfolio, portfolio, portfolio, common, common]):
            with self.subTest(plan=[t['type'] for t in plan]):
                with self.assertRaises(ValueError) as raised:
                    web.check_new_interview_topics(plan)
                self.assertIn('沒有扣點', str(raised.exception))

    def test_legacy_question_angle_not_repeated(self):
        original=topics()
        original[1]['question']='請說明曾遇到什麼困難，以及如何克服？'
        history=[{'snapshot':{'topics':original,'log':[
            {'kind':'question','question_kind':'main','topic_index':1,'text':original[1]['question']}
        ]}}]
        selected=rotate_questions(original,history,'Test')
        self.assertNotEqual(selected[1]['question_angle'],'challenge')
        self.assertEqual(selected[0],original[0])

    def test_unasked_planned_topic_does_not_exclude_its_angle(self):
        original = topics()
        original[1]['question_angle'] = 'action'
        history = [{'snapshot': {'topics': original, 'log': [
            {'kind': 'question', 'question_kind': 'main', 'topic_index': 0},
            {'kind': 'question', 'question_kind': 'followup', 'topic_index': 1},
        ]}}]
        self.assertEqual(rotate_questions(original, history, 'Test')[1]['question_angle'], 'action')

if __name__=='__main__':
    unittest.main()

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

    def test_start_new_opens_another_session_once_per_request(self):
        with TemporaryDirectory() as temp:
            directory=Path(temp)
            (directory/'prepared').mkdir()
            web.write_json(directory/'prepared'/'topics.json', topics())
            web.write_json(directory/'submission.json', {})
            with patch.object(web,'session_root',return_value=directory/'sessions'), patch.object(web,'path_for',return_value=directory), patch.object(web,'portfolio_record',return_value={'status':'ready'}):
                payload={'school':'Test','department':'Test','mode':'text'}
                first=web.resume_or_start(payload)
                # The start button opens a new session even though the first one is unfinished.
                second=web.start_new({**payload,'new':True,'requestId':'request-0001'})
                self.assertNotEqual(second['id'], first['id'])
                # Sending the same request again returns the same session instead of starting (and charging) again.
                self.assertEqual(web.start_new({**payload,'new':True,'requestId':'request-0001'})['id'], second['id'])
                self.assertEqual(len(web.saved_sessions(False)), 2)
                with self.assertRaises(ValueError):
                    web.start_new({**payload,'new':True})
                # Giving up deletes the unfinished record; the other one stays.
                self.assertTrue(web.abandon(second['id'])['deleted'])
                self.assertEqual([s['id'] for s in web.saved_sessions(False)], [first['id']])
                record=web.read_json(web.file_for(first['id']))
                record['snapshot']['runtime']['finished']=True
                web.save_session(record)
                with self.assertRaises(ValueError):
                    web.abandon(first['id'])

    def test_question_bank_practice_needs_no_portfolio(self):
        from test_text_pipeline import Clock, Services
        from interview_session import InterviewSession
        with TemporaryDirectory() as temp:
            with patch.object(web,'session_root',return_value=Path(temp)/'sessions'):
                info=web.start_new({'school':'輔仁大學','department':'資訊管理學系','mode':'text','new':True,
                                    'practice':True,'requestId':'practice-0001'})
                record=web.read_json(web.file_for(info['id']))
        self.assertTrue(record['practice'])
        self.assertEqual([t['type'] for t in record['snapshot']['topics']], ['自我介紹']+['常見問題']*3)
        self.assertEqual(info['topicTypes'], ['自我介紹']+['常見問題']*3)
        # Self-introduction first (90 seconds), then common questions (120 seconds) with follow-ups.
        clock=Clock()
        session=InterviewSession(record['snapshot']['topics'], Services(outside=True), clock)
        first=session.start()
        self.assertEqual(first['answer_limit'], 90)
        kinds=[]
        event=first
        while event.get('kind')!='finished':
            kinds.append((event['topic_index'], event['question_kind']))
            clock.advance(30)
            event=session.submit('這是一段測試用的完整回答內容，說明我的做法與結果。')
        self.assertEqual({i for i,_ in kinds}, {0,1,2,3})
        self.assertIn((1,'followup'), kinds)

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

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import web_interviews as web
from test_text_pipeline import topics, Services

class VoiceWebTests(unittest.TestCase):
    def test_silence_timeout_and_saved_retry_do_not_load_analysis_services(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'prepared'
            folder.mkdir()
            web.write_json(folder / 'topics.json', topics())
            web.write_json(root / 'submission.json', {})
            with patch.object(web, 'session_root', return_value=root / 'sessions'), patch.object(web, 'path_for', return_value=root), patch.object(web, 'portfolio_record', return_value={'status':'ready'}):
                first = web.start({'school':'Test','department':'Test'})
                blank = {'requestId':'silence-1','text':'','duration':90,'mode':'voice','timedOut':True}
                with patch.object(web, 'services') as analysis:
                    response = web.turn(first['id'], blank)
                    self.assertFalse(response['awaitingRetry'])
                    self.assertEqual(response['pending']['question_kind'], 'restate')
                    self.assertEqual(response['answers'][0]['text'], '')
                    self.assertTrue(response['answers'][0]['timedOut'])
                    analysis.assert_not_called()

                failure = UnicodeEncodeError('ascii', '測', 0, 1, 'cannot encode')
                with patch.object(web.WebSession, 'process_answer', side_effect=failure):
                    paused = web.turn(first['id'], {**blank, 'requestId':'silence-2'})
                self.assertTrue(paused['awaitingRetry'])
                with patch.object(web, 'services') as analysis:
                    resumed = web.turn(first['id'], {'retryOnly':True})
                    self.assertFalse(resumed['awaitingRetry'])
                    self.assertIsNone(resumed['error'])
                    self.assertEqual(resumed['topicIndex'], 1)
                    self.assertEqual(len(resumed['answers']), 2)
                    analysis.assert_not_called()

    def test_saved_before_analysis_and_idempotent_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'prepared'
            folder.mkdir()
            web.write_json(folder / 'topics.json', topics())
            web.write_json(root / 'submission.json', {})
            with patch.object(web, 'session_root', return_value=root / 'sessions'), patch.object(web, 'path_for', return_value=root), patch.object(web, 'portfolio_record', return_value={'status':'ready'}):
                first = web.start({'school':'Test','department':'Test'})
                payload = {'requestId':'test-1','text':'a meaningful answer','duration':10,'mode':'voice','metrics':{'rate':120}}
                with patch.object(web, 'services', side_effect=RuntimeError('offline')):
                    retry = web.turn(first['id'], payload)
                self.assertTrue(retry['awaitingRetry'])
                self.assertEqual(len(retry['answers']), 1)
                self.assertEqual(web.saved_sessions(False)[0]['id'], first['id'])
                self.assertEqual(web.resume_or_start({'school':'Test','department':'Test'})['id'], first['id'])
                with patch.object(web, 'services', return_value=Services(outside=True)):
                    result = web.turn(first['id'], {})
                    duplicate = web.turn(first['id'], payload)
                    stale_retry = web.turn(first['id'], {'retryOnly': True})
                self.assertFalse(result['awaitingRetry'])
                self.assertEqual(len(duplicate['answers']), 1)
                self.assertEqual(stale_retry['pending'], result['pending'])
                self.assertAlmostEqual(duplicate['summary']['elapsed_seconds'], 10, delta=.1)

    def test_no_portfolio_cannot_start_even_with_legacy_override(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(web, 'session_root', return_value=root / 'sessions'), patch.object(web, 'path_for', return_value=root):
                payload = {'school':'Test','department':'資訊管理','mode':'text'}
                with self.assertRaises(ValueError):
                    web.start(payload)
                with self.assertRaises(ValueError):
                    web.start({**payload, 'noPortfolio':True})
                self.assertFalse((root / 'sessions').exists())
                web.write_json(root / 'submission.json', {})
                with patch.object(web, 'portfolio_record', return_value={'status':'parsing'}):
                    with self.assertRaises(ValueError):
                        web.start({**payload, 'noPortfolio':True})

    def test_practice_blocks_new_sessions_until_abandoned(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(web, 'session_root', return_value=Path(temp)), \
                patch.object(web.pg, 'enabled', return_value=False):
            request = {'school': 'A', 'department': '資訊管理', 'mode': 'text',
                       'practice': True, 'requestId': 'request-one'}
            first = web.start_new(request)
            self.assertEqual(web.start_new(request)['id'], first['id'])
            with self.assertRaises(web.UnfinishedInterview):
                web.start_new({**request, 'school': 'B', 'requestId': 'request-two'})
            web.abandon(first['id'])
            second = web.start_new({**request, 'school': 'B', 'requestId': 'request-two'})
            self.assertNotEqual(first['id'], second['id'])

    def test_a_new_free_practice_rotates_questions_after_abandoning(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(web, 'session_root', return_value=Path(temp)), \
                patch.object(web, 'path_for', return_value=Path(temp)), patch.object(web.pg, 'enabled', return_value=False):
            request = {'school': 'A', 'department': '資訊管理', 'mode': 'text', 'practice': True}
            first = web.start_new({**request, 'requestId': 'request-one'})
            introduction = {'text': '我對資料庫有興趣，希望未來能把它用在日常工作。', 'duration': 10, 'mode': 'text'}
            followup = web.turn(first['id'], introduction)['pending']
            self.assertIn('班級出席表', followup['text'])
            main = web.turn(first['id'], {'text': '我會先確認查找方式，再逐筆核對內容。',
                                          'duration': 10, 'mode': 'text'})['pending']
            self.assertEqual(main['question_kind'], 'main')
            web.abandon(first['id'])
            self.assertFalse(web.file_for(first['id']).exists())
            history = web.read_json(web.abandoned_practice_file())
            self.assertEqual(len(history[0][1]), 2)
            self.assertTrue(all(len(key) == 64 for key in history[0][1]))

            second = web.start_new({**request, 'requestId': 'request-two'})
            self.assertEqual(second['pending']['text'], first['pending']['text'])
            planned = web.load_session(second['id'])['snapshot']['topics']
            self.assertNotIn(main['text'], [topic['question'] for topic in planned])
            next_followup = web.turn(second['id'], introduction)['pending']
            self.assertIn('同一個名字出現兩次', next_followup['text'])

    def test_practice_last_question_keeps_the_full_answer_window(self):
        from uuid import uuid4

        for plan in ('free', 'paid'):
            with self.subTest(plan=plan), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                services = Services(value=1)
                practice_topics = [web.intro_topic('管理'), *web.pick_common_topics('管理', [], count=3)]
                for topic in practice_topics:
                    topic['keyword_followups'] = plan == 'free'
                session = web.InterviewSession(practice_topics, services, clock=lambda: 0)
                session.start()
                session.started = -840
                question = session.submit('我喜歡觀察身邊的事情，也會用自己的話說明想法。')
                self.assertTrue(question['final'])
                self.assertEqual(session.remaining_answer_seconds(), 120)

                record = {'id': str(uuid4()), 'target': {'school': 'A', 'department': '管理'},
                          'mode': 'text', 'practice': True, 'practicePlan': plan,
                          'answers': [], 'snapshot': session.snapshot()}
                with patch.object(web, 'session_root', return_value=root), \
                        patch.object(web, 'path_for', return_value=root), \
                        patch.object(web, 'services', return_value=services):
                    web.save_session(record)
                    self.assertEqual(web.view(web.load_session(record['id']))['remaining'], 120)
                    result = web.turn(record['id'], {'text': '我會比較結果並說明自己的選擇。',
                                                   'duration': 120, 'mode': 'text'})
                self.assertTrue(result['finished'])
                self.assertEqual(result['answers'][-1]['duration'], 120)
                self.assertEqual(result['summary']['elapsed_seconds'], 960)
                self.assertEqual(result['summary']['total_questions'], 2)
                if plan == 'paid':
                    self.assertEqual(len(services.histories), 1)

    def test_practice_stops_asking_when_less_than_one_minute_remains(self):
        practice_topics = [web.intro_topic('管理'), *web.pick_common_topics('管理', [], count=3)]
        session = web.InterviewSession(practice_topics, Services(), clock=lambda: 0)
        session.start()
        session.started = -841
        self.assertEqual(session.submit('這是我的自我介紹。')['kind'], 'finished')
        self.assertEqual(session.total_questions, 1)

    def test_keyword_followup_uses_a_phrase_from_the_answer(self):
        from common_questions import keyword_followup

        followup = keyword_followup({}, '我會用 SQL 管理資料。', [])
        self.assertIn('「SQL」', followup['follow_up_reason'])
        self.assertIn('班級出席表', followup['follow_up_question'])
        asked = [followup['follow_up_question']]
        self.assertIsNone(keyword_followup({}, '我會用 SQL 管理資料。', asked))
        self.assertIsNone(keyword_followup({}, '我會先學資料庫。', asked))
        security = {'question': '如果未來想從事資安相關工作，你認為要從大學開始做哪些準備？'}
        next_followup = keyword_followup(security, '我會先學資料庫，再練習設計存取權限。', [])
        self.assertIn('「存取權限」', next_followup['follow_up_reason'])
        self.assertIn('哪些人需要看到同學的姓名', next_followup['follow_up_question'])
        self.assertIsNone(keyword_followup({}, '我會先仔細思考。', []))

    def test_free_practice_avoids_prior_keyword_prompts_after_resume(self):
        intro = web.intro_topic('管理')
        common = {'type': '常見問題', 'max_followups': 2, 'keyword_followups': True}
        security = {**common, 'question': '如果未來想從事資安相關工作，你認為要從大學開始做哪些準備？'}
        intro['keyword_followups'] = True
        session = web.InterviewSession([intro, security], None, clock=lambda: 0)
        session.start()
        self.assertIn('班級出席表', session.submit('我希望未來能學習資料庫的規劃與管理。')['text'])
        self.assertEqual(session.submit('我會先整理欄位，再核對每一筆金額。')['text'], security['question'])

        restored = web.InterviewSession.restore(session.snapshot(), None, clock=lambda: 0)
        self.assertIn('哪些人需要看到同學的姓名', restored.submit('我會從資料庫開始，並練習設計存取權限。')['text'])
        self.assertEqual(restored.submit('我還想持續使用試算表練習。')['kind'], 'finished')

    def test_keyword_followups_are_varied_and_keep_legacy_rotation(self):
        from common_questions import keyword_followup, practice_question_key

        legacy = '你剛才提到「資料庫」，你會怎麼規劃資料欄位，又如何檢查資料有沒有錯誤？'
        data_answer = '我是總務，會用試算表。'
        self.assertIsNone(keyword_followup({}, data_answer, [legacy]))
        rotated = keyword_followup({}, data_answer, [], [practice_question_key(legacy)])
        self.assertIn('同一個名字出現兩次', rotated['follow_up_question'])

        answers = [data_answer, '我參加了社團。', '我會留意隱私。', '我想學程式設計。', '我會先備份。']
        prompts = [keyword_followup({}, answer, [])['follow_up_question'] for answer in answers]
        self.assertTrue(all(prompt.count('？') == 1 for prompt in prompts))
        self.assertTrue(all(not prompt.startswith('你剛才提到') for prompt in prompts))
        self.assertEqual(len({prompt[:3] for prompt in prompts}), len(prompts))
        self.assertIn('報告前一晚', prompts[-1])

    def test_paid_practice_skips_a_repeated_generated_followup(self):
        bank = {'type': '常見問題', 'max_followups': 2, 'keyword_followups': False}
        topics = [web.intro_topic('管理'), {**bank, 'question': '你對資料分析有興趣嗎？'},
                  {**bank, 'question': '你想如何準備資安工作？'}]
        session = web.InterviewSession(topics, Services(), clock=lambda: 0)
        session.start()
        session.submit('我希望能把資料整理後用在日常工作上。')
        followup = session.submit('我有興趣，也想在大學累積實作經驗。')
        self.assertEqual(followup['question_kind'], 'followup')
        self.assertEqual(session.submit('我會找一份公開資料來練習。')['text'], topics[2]['question'])
        self.assertEqual(session.submit('我會先了解不同人員能查閱哪些資料。')['kind'], 'finished')
        self.assertEqual(session._asked_questions().count(followup['text']), 1)

    def test_progress_events_are_real_and_scoped(self):
        from interview_gap_detection.api_retry import retry_progress, retry_transient, TemporaryServiceError
        events = []
        with retry_progress(events.append), patch('interview_gap_detection.api_retry.time.sleep'), \
             patch('builtins.print'):
            from unittest.mock import Mock
            operation = Mock(side_effect=[TemporaryServiceError('busy'), 'ok'])
            self.assertEqual(retry_transient(operation, provider='gemini'), 'ok')
        self.assertEqual([e['state'] for e in events], ['requesting','retrying','requesting'])
        self.assertEqual(events[1]['delay'], 2)

if __name__ == '__main__':
    unittest.main()

import unittest
from unittest.mock import Mock

from interview_gap_detection.answer_content import no_content_reason
from interview_session import InterviewSession
from test_text_pipeline import Clock, Services, topics


class AnswerContentTests(unittest.TestCase):
    def test_standalone_labels_placeholders_and_symbols(self):
        for answer in ('', '  ', '……！？', '測試回答範例：', '**測試回答範例：**',
                       '以下是我的回答：', '以下是測試用回答：', '參考回答：',
                       '請在此輸入回答', '（待補）', 'sample answer:', '嗯，呃……'):
            with self.subTest(answer=answer):
                self.assertIsNotNone(no_content_reason(answer))

    def test_one_or_two_characters_and_microphone_checks(self):
        # Real replies that the relevance models scored as on-topic.
        for answer in ('嗨', '1', '對啊', '忘了', 'ok', '喂喂喂，我聽到嗎？有聽到嗎？ Doha Dou。 你知道我是誰嗎？',
                       '老師聽得到我嗎？', '有聲音嗎', '麥克風有開嗎？', '收得到音嗎'):
            with self.subTest(answer=answer):
                self.assertIsNotNone(no_content_reason(answer))

    def test_short_real_answers_and_microphone_statements_are_kept(self):
        for answer in ('如何讓幹部能更快速的核對名單', '我負責音控和麥克風', '我聽到同學的建議後調整排練時間',
                       '聽得到嗎？我是王小明，我想就讀資訊管理學系，因為高中時我做過社團報名系統。'):
            with self.subTest(answer=answer):
                self.assertIsNone(no_content_reason(answer))

    def test_short_honest_or_off_topic_answers_go_to_relevance(self):
        for answer in ('SUM', '我負責收社費', '不知道', '我不會使用公式',
                       '今天晚餐吃麵', '測試回答範例：我使用 SUM 加總社費。',
                       '我先測試，再核對結果。', '我會先嗯一聲，再說明原因。'):
            with self.subTest(answer=answer):
                self.assertIsNone(no_content_reason(answer))

    def make(self):
        clock = Clock()
        services = Mock(wraps=Services(outside=True))
        session = InterviewSession(topics(), services, clock)
        session.start()
        return session, services, clock

    def test_label_reasks_without_models_or_question_count_then_recovers(self):
        session, services, clock = self.make()
        clock.advance(10)
        event = session.submit('測試回答範例：')
        self.assertEqual(event['question_kind'], 'restate')
        self.assertEqual(event['text'], '問題0')
        self.assertEqual(session.total_questions, 1)
        self.assertEqual(session.active['qa_history'], [])
        services.relevance.assert_not_called()
        services.assess.assert_not_called()
        services.followup.assert_not_called()
        self.assertFalse(any(row['kind'] == 'analysis' for row in session.log))
        self.assertEqual(session.log[-2]['relevance_computed'], False)
        session.submit('我主動協調團員並整理排練時間')
        services.relevance.assert_called_once_with('問題0', '我主動協調團員並整理排練時間')
        services.assess.assert_not_called()
        services.intro_followup.assert_called_once()
        history = services.intro_followup.call_args.args[1]
        self.assertNotIn('測試回答範例', history[0][1])
        self.assertEqual(len(history), 1)
        self.assertEqual(len([e for e in session.log if e['kind'] == 'answer']), 2)

    def test_intro_checks_relevance_before_generating_followup(self):
        clock = Clock()
        services = Mock(wraps=Services(scores=(0, .4), outside=True))
        session = InterviewSession(topics(), services, clock)
        session.start()
        clock.advance(71)

        event = session.submit('今天晚餐吃麵')
        self.assertEqual((event['question_kind'], event['text']), ('restate', '問題0'))
        self.assertEqual(session.total_questions, 1)
        services.relevance.assert_called_once_with('問題0', '今天晚餐吃麵')
        services.intro_followup.assert_not_called()

        answer = '我曾主動帶領團隊'
        self.assertEqual(session.submit(answer)['question_kind'], 'followup')
        services.intro_followup.assert_called_once_with(topics()[0], [('問題0', answer)])

    def test_second_placeholder_switches_with_shared_restate_limit(self):
        session, services, clock = self.make()
        session.submit('測試回答範例：')
        self.assertEqual(session.submit('待補')['topic_index'], 1)
        end = next(row for row in session.log if row['kind'] == 'topic_end')
        self.assertIn('本場重述機會已用完', end['reason'])
        self.assertEqual(end['followups'], 0)
        services.assess.assert_not_called()

    def test_placeholder_on_followup_not_masked_by_previous_good_answer(self):
        session, services, clock = self.make()
        session.submit('我曾主動帶領團隊')
        services.reset_mock()
        event = session.submit('測試回答範例：')
        self.assertEqual(event['question_kind'], 'restate')
        self.assertEqual(session.active['followups'], 1)
        self.assertEqual(session.total_questions, 2)
        services.relevance.assert_not_called()
        services.followup.assert_not_called()

    def test_no_content_still_respects_time_and_question_limits(self):
        session, services, clock = self.make()
        clock.advance(181)
        self.assertEqual(session.submit('待補')['topic_index'], 1)
        services.relevance.assert_not_called()
        session, services, clock = self.make()
        session.total_questions = 15
        self.assertEqual(session.submit('待補')['kind'], 'finished')
        self.assertEqual(session.total_questions, 15)

    def test_empty_timeout_uses_same_restate_once(self):
        session, services, clock = self.make()
        clock.advance(90)
        self.assertEqual(session.submit('', timed_out=True)['question_kind'], 'restate')
        self.assertEqual(session.total_questions, 1)
        services.relevance.assert_not_called()


if __name__ == '__main__':
    unittest.main()

import unittest
from unittest.mock import patch

from golden_circle import GoldenCircleAdvice, golden_circle_advice
import web_interviews as web


def record():
    def analysis(why, how, what):
        return {'kind': 'analysis', 'gap': {'details': {'star': {'why_score': why, 'how_score': how, 'what_score': what}}}}
    return {'answers': [{'question': '自介', 'text': '我是小明'}, {'question': '專題', 'text': '我負責整理訂單資料'},
                        {'question': '成果', 'text': '最後做出查詢網頁'}],
            'snapshot': {'finished': True, 'topics': [{'type': '自我介紹'}, {'type': '學習歷程', 'event': '訂單專題'}], 'log': [
                {'kind': 'question', 'question_kind': 'main', 'topic_index': 0}, {'kind': 'answer', 'topic_index': 0},
                {'kind': 'question', 'question_kind': 'main', 'topic_index': 1}, {'kind': 'answer', 'topic_index': 1},
                analysis(.25, .5, None),
                {'kind': 'question', 'question_kind': 'followup', 'topic_index': 1}, {'kind': 'answer', 'topic_index': 1},
                analysis(.5, .75, None)]}}


def reply(*circles):
    return GoldenCircleAdvice(circles=[{'circle': name, 'example': '示範', 'suggestions': [
        {'number': number, 'quote': quote, 'advice': '建議＿＿補充'} for number, quote in quotes]} for name, quotes in circles])


class GoldenCircleTests(unittest.TestCase):
    def test_only_assessed_circles_and_real_quotes_are_kept(self):
        answer = reply(('why', [(2, '整理訂單資料'), (2, '捏造的話'), (9, '整理訂單資料')]),
                       ('how', [(3, '做出查詢網頁')]), ('what', [(3, '做出查詢網頁')]))
        with patch('golden_circle.call_llm', return_value=answer) as llm:
            advice = golden_circle_advice(record())
        self.assertEqual(set(advice), {'why', 'how'})
        self.assertEqual([s['quote'] for s in advice['why']['suggestions']], ['整理訂單資料'])
        prompt = llm.call_args.args[0]
        self.assertIn('2 到 3 則', prompt)
        self.assertEqual(advice['why']['suggestions'][0]['advice'], '建議補充')
        self.assertNotIn('我是小明', prompt)

    def test_unverified_advice_is_rejected(self):
        with patch('golden_circle.call_llm', return_value=reply(('why', [(2, '捏造')]), ('how', [(3, '查詢網頁')]))):
            with self.assertRaises(ValueError):
                golden_circle_advice(record())

    def test_interview_without_scores_does_not_call_model(self):
        empty = record()
        empty['snapshot']['log'] = [e for e in empty['snapshot']['log'] if e['kind'] != 'analysis']
        with patch('golden_circle.call_llm') as llm:
            self.assertEqual(golden_circle_advice(empty), {})
        llm.assert_not_called()

    def test_advice_is_saved_once_and_only_after_the_review(self):
        saved = record()
        with patch.object(web, 'load_session', return_value=saved), patch.object(web, 'save_session') as save, \
                patch.object(web, 'golden_circle_advice', return_value={'why': {}}) as create:
            with self.assertRaises(ValueError):
                web.golden_circle_report('x')
            saved['report_review'] = {'version': 4, 'complete': True, 'questions': []}
            self.assertEqual(web.golden_circle_report('x'), {'why': {}})
            self.assertEqual(web.golden_circle_report('x'), {'why': {}})
        create.assert_called_once()
        save.assert_called_once()


if __name__ == '__main__':
    unittest.main()

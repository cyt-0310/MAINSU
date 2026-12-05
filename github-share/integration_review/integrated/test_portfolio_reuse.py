import tempfile
import unittest
from pathlib import Path
from contextlib import asynccontextmanager
from types import SimpleNamespace
from starlette.datastructures import FormData
from unittest.mock import patch
from uuid import uuid4
import web_portfolios as web


class StatementUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_statement_cannot_be_reused_from_an_existing_upload(self):
        @asynccontextmanager
        async def form(**kwargs):
            yield FormData({
                'school': 'A', 'department': 'Dept',
                'reuse': '[{"category":"statement","portfolio":"old","file":"1"}]',
            })

        request = SimpleNamespace(method='POST', headers={}, form=form)
        with patch.object(web, 'save_submission') as save:
            result = await web.portfolios(request)
        self.assertEqual(result.status_code, 400)
        self.assertIn('學習歷程自述須為該校系另行上傳', result.body.decode())
        save.assert_not_called()


class PortfolioReuseTests(unittest.TestCase):
    def test_can_append_library_activities_without_replacing_an_existing_submission(self):
        from question_rotation import portfolio_identity

        with tempfile.TemporaryDirectory() as temp:
            self.addCleanup(web.workspace.reset, web.workspace.set(Path(temp)))
            with patch.object(web, 'queue_analysis') as queue, patch.object(web, 'validate_pdf'):
                initial = web.save_submission('A', 'Dept', [('statement', 'a.pdf', b'%PDF-A', None)])
                directory = web.path_for(initial['id'])
                original_identity = portfolio_identity(directory)
                original_analysis = web.prepared_directory(directory)
                original_analysis.mkdir()
                (original_analysis / 'topics.json').write_text('[]', encoding='utf-8')
                activity = web.add_library_document('activities', 'activity.pdf', b'%PDF-Activity')
                other = web.add_library_document('other', 'other.pdf', b'%PDF-Other')
                queue.reset_mock()

                updated = web.supplement_documents(directory, 'activities', [activity['id'], activity['id']])
                self.assertEqual(updated['submittedAt'], initial['submittedAt'])
                self.assertEqual(updated['files'][0], initial['files'][0])
                self.assertEqual(updated['files'][1]['libraryId'], activity['id'])
                self.assertEqual(updated['priorAnalysisIdentities'], [original_identity])
                self.assertNotEqual(portfolio_identity(directory), original_identity)
                self.assertTrue((original_analysis / 'topics.json').is_file())
                self.assertFalse(web.prepared_directory(directory, updated['analysisRevision']).exists())
                self.assertEqual(web.supplement_documents(directory, 'activities', [activity['id']]), updated)
                queue.assert_called_once_with(directory)
                with self.assertRaisesRegex(ValueError, '文件類型'):
                    web.supplement_documents(directory, 'activities', [other['id']])
                web.library_document(activity['id'], delete=True)
                self.assertEqual(web.document_path(directory, updated['files'][1]).read_bytes(), b'%PDF-Activity')

                coursework = web.add_library_document('coursework', 'coursework.pdf', b'%PDF-Coursework')
                for category, file in (('coursework', coursework), ('other', other)):
                    prior_files = updated['files']
                    updated = web.supplement_documents(directory, category, [file['id']])
                    self.assertEqual(updated['files'][:-1], prior_files)
                    self.assertEqual(updated['files'][-1]['category'], category)
                    self.assertEqual(updated['files'][-1]['libraryId'], file['id'])
                self.assertEqual(queue.call_count, 3)
                with self.assertRaisesRegex(ValueError, '只能補選'):
                    web.supplement_documents(directory, 'statement', [coursework['id']])

    def test_postgres_upload_persists_new_and_reused_documents(self):
        with tempfile.TemporaryDirectory() as temp:
            self.addCleanup(web.workspace.reset, web.workspace.set(Path(temp)))
            user_id = uuid4()
            self.addCleanup(web.pg.owner.reset, web.pg.owner.set(user_id))
            with patch.object(web.pg, 'connect') as connect, patch.object(web, 'queue_analysis'), \
                    patch.object(web.pdfium, 'PdfDocument') as pdf:
                conn = connect.return_value.__enter__.return_value
                conn.execute.return_value.fetchone.side_effect = [None, {'available': 1}, None]
                pdf.return_value.__enter__.return_value.__len__.return_value = 1
                data = b'%PDF-example'
                first = web.save_submission('A', 'Dept', [('statement', 'first.pdf', data, None)])
                second = web.save_submission('B', 'Dept', [('statement', 'second.pdf', data, None)])

                stored = [call.args[1] for call in conn.execute.call_args_list
                          if call.args[0].startswith('INSERT INTO public.web_portfolio_files')]
                uploads = [(key, path) for key, owner, path, *_ in stored if owner == user_id]
                self.assertIn((f"{user_id}:{first['id']}", '1.pdf'), uploads)
                self.assertIn((f"{user_id}:{second['id']}", 'submission.json'), uploads)
                self.assertNotIn((f"{user_id}:{second['id']}", '1.pdf'), uploads)
                self.assertEqual(second['files'][0]['source']['portfolio'], first['id'])

    def test_library_document_can_be_selected_by_two_schools_and_survives_independently(self):
        with tempfile.TemporaryDirectory() as temp:
            self.addCleanup(web.workspace.reset, web.workspace.set(Path(temp)))
            with patch.object(web, 'queue_analysis'), patch.object(web, 'validate_pdf'):
                optional = web.add_library_document('other', 'shared.pdf', b'%PDF-shared')
                self.assertEqual(web.add_library_document('other', 'copy.pdf', b'%PDF-shared')['id'], optional['id'])
                category, name, data = web.library_document(optional['id'])
                first = web.save_submission('A', 'Dept', [('statement', 'a.pdf', b'%PDF-A', None),
                                                         (category, name, data, None)])
                second = web.save_submission('B', 'Dept', [('statement', 'b.pdf', b'%PDF-B', None),
                                                          (category, name, data, None)])
                web.library_document(optional['id'], delete=True)
                self.assertEqual(web.library_records(), [])
                for record in (first, second):
                    self.assertEqual(web.document_path(web.path_for(record['id']), record['files'][1]).read_bytes(),
                                     b'%PDF-shared')

    def test_reuploads_reference_original_and_retry_does_not_delete(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = web.workspace.set(Path(temp))
            self.addCleanup(web.workspace.reset, workspace)
            with patch.object(web, 'queue_analysis'), patch.object(web.pdfium, 'PdfDocument') as pdf:
                pdf.return_value.__enter__.return_value.__len__.return_value = 1
                first = web.save_submission('A', 'Dept', [('statement', 'first.pdf', b'%PDF-example', None)])
                next_record = web.save_submission('B', 'Dept', [('statement', 'second.pdf', b'%PDF-example', None)])
                directory = web.path_for(next_record['id'])
                file = next_record['files'][0]
                self.assertEqual(file['source']['portfolio'], first['id'])
                self.assertFalse((directory / '1.pdf').exists())
                self.assertEqual(web.document_path(directory, file).read_bytes(), b'%PDF-example')
                self.assertEqual(web.portfolio_record(directory)['status'], 'failed')
                self.assertTrue(web.document_path(directory, file).exists())

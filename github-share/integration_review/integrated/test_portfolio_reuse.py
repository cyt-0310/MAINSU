import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import web_portfolios as web


class PortfolioReuseTests(unittest.TestCase):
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

"""外部获取失败不得静默折空：留 [WARN] 日志后回退。"""
import io
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import generate_index


class _ReqExc(Exception):
    pass


def _fake_requests(get=None, post=None):
    module = types.ModuleType('requests')
    module.RequestException = _ReqExc
    module.get = get
    module.post = post
    return module


class GenerateIndexWarnings(unittest.TestCase):
    def test_ollama_failure_logged_and_returns_none(self):
        def post(*args, **kwargs):
            raise _ReqExc('down')
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {'requests': _fake_requests(post=post)}):
            with redirect_stdout(out):
                self.assertIsNone(generate_index._ollama_translate('hello'))
        self.assertIn('[WARN] Ollama 翻译失败', out.getvalue())

    def test_paper_context_failures_logged_and_fall_back_to_abstract(self):
        def get(*args, **kwargs):
            raise _ReqExc('down')
        abstract = '摘要内容' * 40
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(generate_index, 'PAPER_CONTEXT_DIR', Path(tmp)), \
                mock.patch.dict(sys.modules, {'requests': _fake_requests(get=get)}):
            with redirect_stdout(out):
                self.assertEqual(generate_index._paper_context('2401.00001', abstract), abstract)
        self.assertIn('[WARN] arXiv HTML 上下文获取失败', out.getvalue())
        self.assertIn('[WARN] arXiv PDF 上下文获取失败', out.getvalue())


    def test_codegraph_failures_logged_and_marked_unavailable(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'code' / 'repo').mkdir(parents=True)
            with mock.patch.object(generate_index, 'WORKSPACE', Path(tmp)), \
                    mock.patch.object(generate_index.subprocess, 'run',
                                      side_effect=OSError('no codegraph')):
                with redirect_stdout(out):
                    result = generate_index.cg_query('repo')
        self.assertFalse(result['cg_available'])
        for marker in ('[WARN] CodeGraph query 失败', '[WARN] CodeGraph files 失败',
                       '[WARN] CodeGraph status 失败'):
            self.assertIn(marker, out.getvalue())


if __name__ == '__main__':
    unittest.main()

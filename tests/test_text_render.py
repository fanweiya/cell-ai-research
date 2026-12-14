import unittest
from text_render import render_prose


class TextRenderTests(unittest.TestCase):
    def test_arxiv_prose_symbols_and_inline_math(self):
        self.assertEqual(render_prose(r'5.0{\deg} and 0.16 {\AA}'), '5.0° and 0.16 Å')
        self.assertEqual(render_prose(r'{\em absolute performance-estimation error}'), 'absolute performance-estimation error')
        self.assertEqual(render_prose(r'H_\infty robust mechanical control'), r'$H_\infty$ robust mechanical control')
        self.assertEqual(render_prose(r'$H_\infty$ 鲁棒机械控制'), r'$H_\infty$ 鲁棒机械控制')

    def test_arxiv_url_and_revision(self):
        rendered = render_prose(r'\revision{源代码已公开，地址为 \url{https://github.com/mtanveer1/l2-med}。}')
        self.assertIn('href="https://github.com/mtanveer1/l2-med"', rendered)
        self.assertTrue(rendered.endswith('</a>。'))
        self.assertNotIn('\\', rendered)

    def test_trailing_punctuation_and_markdown(self):
        for source in ['https://github.com/NEXGEM/STP-Bench。', '[https://github.com/NEXGEM/STP-Bench。](https://github.com/NEXGEM/STP-Bench。)']:
            rendered = render_prose(source)
            self.assertIn('href="https://github.com/NEXGEM/STP-Bench"', rendered)
            self.assertTrue(rendered.endswith('</a>。'))

    def test_security_and_balanced_parentheses(self):
        rendered = render_prose('<script>alert(1)</script> https://example.org/Ab_(CD)。')
        self.assertNotIn('<script>', rendered)
        self.assertIn('href="https://example.org/Ab_(CD)"', rendered)
        self.assertNotIn('<a ', render_prose('[bad](javascript:alert(1))'))

    def test_math_preserved_and_code_escapes(self):
        self.assertEqual(render_prose(r'$\mathrm{\Phi}$'), r'$\mathrm{\Phi}$')
        self.assertIn('<code>plots.py</code>', render_prose(r'需要 \`plots.py\` 和 collate\_fn', code=True))

    def test_markdown_link_with_parentheses(self):
        rendered = render_prose('[Wikipedia](https://en.wikipedia.org/wiki/ResNet_(neural_network))')
        self.assertIn('href="https://en.wikipedia.org/wiki/ResNet_(neural_network)"', rendered)
        self.assertIn('>Wikipedia</a>', rendered)

    def test_nested_latex_commands(self):
        rendered = render_prose(r'We propose \textbf{\textsc{CellNet}} architecture.')
        self.assertIn('We propose CellNet architecture.', rendered)

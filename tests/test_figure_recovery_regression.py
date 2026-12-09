import base64
import inspect
import unittest
from pathlib import Path

from PIL import UnidentifiedImageError

import generate_index
from tools import add_paper_figures


ROOT = Path(__file__).resolve().parents[1]

# 取自 logs/cron-repair-figure-samples/2601.13021v1-1.bin，真实 HTTP 200 JPEG。
# 文件只有 1160 字节，但 PIL 完整解码为 80x80，不能按字节数判为网络失败。
REAL_SMALL_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCABQAFADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDfBzQeTSA9aXBPWnsMXHejGKQkIKqTXqqCFOTTUXLYaRaGBSggCsdr9ietIL5wSd351qqDHY29woz+VZceo5POD71einWQcH8KiVJxFqT0GkyCMA0dutZgRjrTy2Bk/jTFPIqK7lCRHnrTtd2CK1Kl5d5JUVmvIzdD1olYs5qMD/JrsjFRRTfQXr60EHOafxilK8dKOZiIskdCasQztG4Ibn2qLFN+6T3q07gdDBOJVHrU4J79KxbKfY4962VIK9a5KseVkjXBGKz9Qc4x7VpOeOayb8/Mfepp6yLiZ3Un9aeowajJy3epF6V1sljwBx/Ol2gDtR1Gfxoz8vHNQxjSo6j9KiYcVKemO1RsQe/Q9aqIEkGdw/zit+HBjBrAhGWHXFb8fEY4rKu9iXuSMBjms+/iyu7FXicpntUci702+tc6dnccXY5112sRT1P/ANep7m2ZWPFVcFTXYpKSG9CbIzS5wf8ACoww5oLc4osArHjv+NRBcmnkknHJFTwW5kYcGneyuwJLKAvID1A5rZAwMVHbwiJAO9TEcZrknPmZOxBDJuiGKevuKqWrqIwjNgt0NXYx8vOTVTVgGSQrIuCO1UJrEjO0ZFap9aO1ZJyjsVc5/wCxsCeuPpUiWLseR+NbRVewFLtGDV+2mK5mx6eR1Iq9FCsY4HNSYHNLUuUnuAdO9Ju4qOS4VO/I61Xa8UdOaqMJMdmf/9k="
)

# 取自 2609.03689v1 的真实 404 响应开头；HTTP 错误页不能写成图片。
REAL_404_HTML = b"""<!DOCTYPE html>
<html lang="en">
<head><script>document.documentElement.classList.add('js');</script><title></title>
<meta name="viewport" content="width=device-width, initial-scale=1">
</head><body><div class="flex-wrap-footer"></div></body></html>"""

# 下列标签和尺寸逐项取自真实 HTML 与 all.json。
REAL_PARENT_HTML_2609 = """
<figure id="S1.F1"><img src="2609.03689v1/../figures/xu1.png" width="286" height="309" alt="Refer to caption"></figure>
"""
REAL_PARENT_HTML_2610 = """
<figure id="S1.F1"><img src="2610.24602v1/../img/ProblemSettings_5.png" width="690" height="276" alt="Refer to caption"></figure>
"""
REAL_SCAN_ROWS = (
    ("2604.20615v3/interphase.png", 64, 64),
    ("2604.20615v3/prometaphase.png", 64, 64),
    ("2604.20615v3/metaphase.png", 64, 64),
    ("2604.20615v3/anaphase.png", 64, 64),
    ("2604.20615v3/apoptosis.png", 64, 64),
    ("2604.20615v3/SGAN_ARC_final_paper.png", 2027, 1140),
)


class FigureRecoveryRegressionTests(unittest.TestCase):
    def tearDown(self):
        (ROOT / "logs" / "test-figure-negative-cache.json").unlink(missing_ok=True)

    def test_small_real_image_is_valid_payload_but_not_eligible_figure(self):
        image_format, width, height = generate_index._decode_figure_payload(REAL_SMALL_JPEG)
        self.assertEqual((image_format, width, height), ("JPEG", 80, 80))
        self.assertFalse(generate_index._figure_dimensions_eligible(width, height))

    def test_real_404_html_is_rejected_as_image(self):
        with self.assertRaises(UnidentifiedImageError):
            generate_index._decode_figure_payload(REAL_404_HTML)

    def test_parent_references_select_same_version_source_archive(self):
        first = generate_index._figure_candidates(
            "2609.03689v1",
            "https://arxiv.org/html/2609.03689v1",
            REAL_PARENT_HTML_2609,
        )[0]
        second = generate_index._figure_candidates(
            "2610.24602",
            "https://arxiv.org/html/2610.24602",
            REAL_PARENT_HTML_2610,
        )[0]
        self.assertEqual(first["source_url"], "https://arxiv.org/src/2609.03689v1")
        self.assertEqual(first["source_member"], "figures/xu1.png")
        self.assertEqual(second["source_url"], "https://arxiv.org/src/2610.24602v1")
        self.assertEqual(second["source_member"], "img/ProblemSettings_5.png")

    def test_small_candidates_do_not_bound_scan_before_later_large_figure(self):
        eligible = [
            src
            for src, width, height in REAL_SCAN_ROWS
            if generate_index._figure_dimensions_eligible(width, height)
        ]
        self.assertEqual(eligible, ["2604.20615v3/SGAN_ARC_final_paper.png"])
        source = inspect.getsource(generate_index._extract_figures_for_paper)
        self.assertNotIn("fig_urls[:MAX_FIGURES_PER_PAPER]", source)

    def test_real_download_failures_do_not_write_negative_cache(self):
        cache = ROOT / "logs" / "test-figure-negative-cache.json"
        with self.assertRaises(RuntimeError):
            generate_index._finish_figure_extraction(
                cache,
                figures=[],
                candidate_count=6,
                download_failures=6,
                pid="2609.03689v1",
            )
        self.assertFalse(cache.exists())
        with self.assertRaises(RuntimeError):
            generate_index._finish_figure_extraction(
                cache,
                figures=[{"src": "data/figures/originals/2609.03689_1.png"}],
                candidate_count=6,
                download_failures=1,
                pid="2609.03689v1",
            )
        self.assertFalse(cache.exists())

    def test_archive_source_label_preserves_member(self):
        label = generate_index._figure_source_label(
            {
                "source_url": "https://arxiv.org/src/2609.03689v1",
                "source_member": "figures/xu1.png",
            }
        )
        self.assertIn("figures/xu1.png", label)

    def test_frontend_source_metadata_matches_filtered_preview(self):
        figure = add_paper_figures._figure_for_preview(
            [
                {
                    "preview_src": "data/figures/previews/2609.03689_2.jpg",
                    "source_url": "https://arxiv.org/src/2609.03689v1",
                    "source_member": "figures/xu2.png",
                }
            ],
            "2609.03689_2.jpg",
        )
        self.assertEqual(figure["source_member"], "figures/xu2.png")

    def test_archive_source_link_formats_without_missing_template_field(self):
        block = add_paper_figures._render_figure_block(
            caption="",
            preview_name="2609.03689_1.jpg",
            source_url="https://arxiv.org/src/2609.03689v1",
            source_member="figures/xu1.png",
        )
        self.assertIn("https://arxiv.org/src/2609.03689v1", block)
        self.assertIn("figures/xu1.png", block)


if __name__ == "__main__":
    unittest.main()

"""Review output must remain bounded and treat rendered content as plain text."""

import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("flate_review", Path(__file__).with_name("flate-review.py"))
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


class ReviewTests(unittest.TestCase):
    def test_empty_diff_does_not_post(self):
        self.assertEqual(review.format_comment("\n", "Diff", 10000), "")

    def test_unicode_truncation_respects_bytes(self):
        text = "\u03bb" * 10000
        result = review.format_comment(text, "Diff", 10000)
        self.assertLessEqual(len(result.encode()), 10000)
        self.assertIn("Diff truncated.", result)
        self.assertNotIn("\ufffd", result)

    def test_embedded_fences_cannot_close_code_block(self):
        text = "---\n```\npretend markdown\n````\nEOF\n"
        result = review.format_comment(text, "Diff", 10000)
        self.assertIn("`````diff\n" + text, result)
        self.assertTrue(result.endswith("\n`````\n"))


if __name__ == "__main__":
    unittest.main()

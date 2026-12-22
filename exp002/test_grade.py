import unittest
from collections import Counter

from verify import check, oracle, rows


class TestGrade(unittest.TestCase):
    def test_domain(self):
        self.assertEqual(len(set(rows)), 6912)
        self.assertEqual(
            Counter(oracle(*r) for r in rows),
            dict(enumerate([162, 4608, 1152, 432, 144, 72, 126, 216])),
        )

    def test_controls(self):
        for lang in ["smt", "tla"]:
            self.assertTrue(check(lang, "0").startswith("6750 mismatches"))
            self.assertIn("Invalid", check(lang, "unexpected"))
            self.assertIn("failed", check(lang, "("))

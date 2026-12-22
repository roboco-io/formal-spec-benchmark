import json
import unittest
from itertools import product

from generate import root
from loop import models


class TestDashboard(unittest.TestCase):
    def test_published_costs_and_pairs(self):
        source = (root.parent / "docs" / "data.js").read_text()
        rows = json.loads(
            source.removeprefix("const trials = ").strip().removesuffix(";")
        )
        expected = {
            f"{model}-{effort}-{lang}"
            for group in models.values()
            for model, effort, lang in product(group, ("low", "high"), ("smt", "tla"))
        }
        self.assertCountEqual([row["path"] for row in rows], expected)
        for row in rows:
            with self.subTest(trial=row["path"]):
                files = sorted((root / "runs" / row["path"]).glob("*.json"))
                attempts = [json.loads(f.read_text()) for f in files]
                self.assertEqual(
                    row["passes"], [a["result"] == "PASS" for a in attempts]
                )
                self.assertEqual(
                    row["attempts"],
                    [
                        {"seconds": a["seconds"], "tokens": a["usage"]["output_tokens"]}
                        for a in attempts
                    ],
                )
                self.assertEqual(row["firstSeconds"], attempts[0]["seconds"])
                self.assertEqual(
                    row["firstTokens"], attempts[0]["usage"]["output_tokens"]
                )
                self.assertAlmostEqual(
                    row["seconds"] - row["firstSeconds"],
                    sum(a["seconds"] for a in attempts[1:]),
                )
                self.assertEqual(
                    row["tokens"] - row["firstTokens"],
                    sum(a["usage"]["output_tokens"] for a in attempts[1:]),
                )

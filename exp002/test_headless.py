import unittest

from headless import clean


class TestHeadless(unittest.TestCase):
    def test_allowed_fields(self):
        for field in ("response", "result"):
            data = {
                field: "0",
                "conversation_id": "private",
                "num_turns": 1,
                "usage": {"output_tokens": 1, "account": "private"},
            }
            self.assertEqual(
                clean(data, 2),
                {"expression": "0", "seconds": 2, "usage": {"output_tokens": 1}},
            )

    def test_reject_failed_runs(self):
        for fields in [{"is_error": True}, {"status": "ERROR"}, {"num_turns": 2}]:
            with self.assertRaises(ValueError):
                clean({"num_turns": 1, **fields}, 2)

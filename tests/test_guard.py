import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stepguard import RunGuard, run_agent


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.g = RunGuard(self.dir, step_timeout=2.0, total_timeout=10.0)
        self.g.begin("unit test")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_success_returns_value(self):
        obs = self.g.step("add", lambda a, b: a + b, 2, 3)
        self.assertTrue(obs.ok)
        self.assertEqual(obs.value, 5)

    def test_tool_exception_is_recoverable(self):
        def boom(a, b):
            raise TypeError("bad type for b")

        obs = self.g.step("tool:boom", boom, 1, "x")
        self.assertFalse(obs.ok)
        self.assertEqual(obs.kind, "tool_call_error")
        self.assertTrue(obs.recoverable)
        self.assertIn("bad type", obs.error)

    def test_empty_string_is_rejected(self):
        obs = self.g.step("tool:empty", lambda: "")
        self.assertFalse(obs.ok)
        self.assertEqual(obs.kind, "empty_observation")
        self.assertTrue(obs.recoverable)

    def test_partial_json_is_rejected(self):
        obs = self.g.step("tool:partial", lambda: '{"a": 1')
        self.assertFalse(obs.ok)
        self.assertEqual(obs.kind, "partial_json")

    def test_step_deadline_marks_stalled(self):
        def slow():
            time.sleep(5)

        obs = self.g.step("tool:slow", slow)
        self.assertFalse(obs.ok)
        self.assertEqual(obs.kind, "stalled")
        self.assertFalse(obs.recoverable)

    def test_loop_recovers_invalid_tool_call(self):
        calls = {"n": 0}

        def model(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return {
                    "content": "",
                    "tool_calls": [{"id": "1", "name": "add", "args": {"a": 1, "b": "x"}}],
                }
            return {"content": "Recovered: the tool rejected the bad argument.", "tool_calls": []}

        def add(a, b):
            return a + b

        result = run_agent("add 1 and x", model, {"add": add}, self.g)
        self.assertTrue(result["ok"])
        self.assertEqual(result["recovered"], 1)
        self.assertIn("Recovered", result["final"])

    def test_loop_stops_on_stall(self):
        def model(messages):
            return {
                "content": "",
                "tool_calls": [{"id": "1", "name": "slow", "args": {}}],
            }

        def slow():
            time.sleep(5)

        result = run_agent("wait", model, {"slow": slow}, self.g, step_timeout=0.3)
        self.assertFalse(result["ok"])
        self.assertTrue(result["stalled"])

    def test_resume_returns_last_checkpoint(self):
        self.g.step("a", lambda: 1)
        self.g.commit({"stage": "after_a", "value": 1})
        other = RunGuard(self.dir)
        state = other.resume()
        self.assertIsNotNone(state)
        self.assertEqual(state["stage"], "after_a")
        self.assertEqual(state["value"], 1)

    def test_report_lists_recovery(self):
        def boom():
            raise ValueError("nope")

        self.g.step("tool:boom", boom)
        report = self.g.report()
        self.assertIn("tool_call_error", report)
        self.assertIn("1", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
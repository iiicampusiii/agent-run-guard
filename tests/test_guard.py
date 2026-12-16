import os
import re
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
            raise TypeError("bad type for b, json-ish message")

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
        self.assertIsNotNone(re.search(r"^- recovered: 1$", report, re.M))
        self.assertIn("| tool:boom | no | tool_call_error |", report)

    def test_none_observation_rejected(self):
        obs = self.g.step("tool:none", lambda: None)
        self.assertFalse(obs.ok)
        self.assertEqual(obs.kind, "empty_observation")

    def test_valid_json_string_accepted(self):
        obs = self.g.step("tool:json", lambda: '{"a": 1}')
        self.assertTrue(obs.ok)
        self.assertEqual(obs.value, '{"a": 1}')

    def test_stalled_model_call(self):
        def slow_model(messages):
            time.sleep(5)

        result = run_agent("t", slow_model, {}, self.g, step_timeout=0.3)
        self.assertFalse(result["ok"])
        self.assertTrue(result["stalled"])
        self.assertEqual(result["kind"], "stalled")
        report = self.g.report()
        self.assertIn("| model | no | stalled |", report)
        self.assertIn("- steps: 1", report)

    def test_list_model_response_does_not_crash(self):
        def model(messages):
            return ["not", "a", "dict"]

        result = run_agent("t", model, {}, self.g)
        self.assertFalse(result["ok"])
        self.assertEqual(result["kind"], "invalid_model_response")

    def test_empty_model_payload_not_ok(self):
        calls = {"n": 0}

        def model(messages):
            calls["n"] += 1
            return {"content": "", "tool_calls": []}

        result = run_agent("t", model, {}, self.g)
        self.assertFalse(result["ok"])
        self.assertEqual(result["kind"], "empty_observation")
        self.assertIsNone(result["final"])

    def test_resume_after_failure_returns_last_good(self):
        self.g.step("a", lambda: 1)
        self.g.commit({"stage": "after_a"})
        self.g.commit({"error": "boom", "kind": "tool_call_error"}, terminal=True)
        self.assertEqual(self.g.resume()["stage"], "after_a")

    def test_resume_last_checkpoint_wins(self):
        self.g.commit({"stage": "one"})
        self.g.commit({"stage": "two"})
        self.assertEqual(self.g.resume()["stage"], "two")

    def test_max_steps_comes_from_guard(self):
        guard = RunGuard(os.path.join(self.dir, "max"), max_steps=2)
        guard.begin("t")

        def model(messages):
            return {"content": "", "tool_calls": [{"id": "1", "name": "ping", "args": {}}]}

        def ping():
            return "pong"

        result = run_agent("t", model, {"ping": ping}, guard)
        self.assertFalse(result["ok"])
        self.assertEqual(result["steps"], 2)
        self.assertEqual(result["kind"], "max_steps_exceeded")

    def test_step_count_includes_normal_steps(self):
        self.g.step("a", lambda: 1)
        self.g.step("b", lambda: 2)
        self.assertIsNotNone(re.search(r"^- steps: 2$", self.g.report(), re.M))

    def test_nested_malformed_tool_call_recovers(self):
        calls = {"n": 0}

        def model(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"content": "", "tool_calls": ["notadict"]}
            return {"content": "Recovered from a malformed call entry.", "tool_calls": []}

        result = run_agent("t", model, {}, self.g)
        self.assertTrue(result["ok"])
        self.assertEqual(result["recovered"], 1)

    def test_non_string_tool_args_keys_recover(self):
        calls = {"n": 0}

        def model(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"content": "", "tool_calls": [{"name": "ping", "args": {1: 2}}]}
            return {"content": "Recovered from non-string args.", "tool_calls": []}

        def ping():
            return "pong"

        result = run_agent("t", model, {"ping": ping}, self.g)
        self.assertTrue(result["ok"])
        self.assertEqual(result["recovered"], 1)

    def test_tool_with_name_parameter_does_not_collide(self):
        calls = {"n": 0}

        def model(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return {
                    "content": "",
                    "tool_calls": [{"id": "1", "name": "greet", "args": {"name": "Ahmed"}}],
                }
            return {"content": "Done", "tool_calls": []}

        def greet(name):
            return f"hi {name}"

        result = run_agent("t", model, {"greet": greet}, self.g)
        self.assertTrue(result["ok"])
        self.assertEqual(result["final"], "Done")

    def test_loop_rejection_counted_in_guard(self):
        calls = {"n": 0}

        def model(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"content": "", "tool_calls": ["notadict"]}
            return {"content": "Done", "tool_calls": []}

        result = run_agent("t", model, {}, self.g)
        self.assertTrue(result["ok"])
        self.assertEqual(result["recovered"], 1)
        self.assertIn("- recovered: 1", self.g.report())
        self.assertTrue(any(r.get("kind") == "invalid_tool_call" for r in self.g.log))

    def test_falsy_non_dict_args_rejected(self):
        calls = {"n": 0}

        def model(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"content": "", "tool_calls": [{"name": "ping", "args": []}]}
            return {"content": "Done", "tool_calls": []}

        def ping():
            return "pong"

        result = run_agent("t", model, {"ping": ping}, self.g)
        self.assertTrue(result["ok"])
        self.assertEqual(result["recovered"], 1)

    def test_model_exception_counted_in_result(self):
        def model(messages):
            raise RuntimeError("model down")

        result = run_agent("t", model, {}, self.g)
        self.assertFalse(result["ok"])
        self.assertEqual(result["recovered"], 1)
        self.assertIn("- recovered: 1", self.g.report())


if __name__ == "__main__":
    unittest.main(verbosity=2)
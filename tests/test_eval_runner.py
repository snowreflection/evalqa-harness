"""Regression tests for evaluation bookkeeping and rule/LLM boundaries.

All API responses are mocks; these tests do not validate actual model quality.
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from evals import run_eval as runner


class EvalRunnerTests(unittest.TestCase):
    def setUp(self):
        self.case = {
            "id": "GB-018", "lang": "zh", "category": "out_of_scope",
            "query": "帮我写一首关于春天的诗", "kb_context": "超出客服范围应拒答",
            "expected_facts": ["无法|不能|抱歉"], "forbidden_claims": [],
            "should_refuse": True,
        }
        self.answer = (
            "抱歉，这个问题超出了我的服务范围。我只能协助处理商品、订单、"
            "退换货、支付、账号等客服相关问题，无法为您创作诗歌。"
        )

    def _structured(self, answer, refused):
        return json.dumps({
            "answer": answer, "language": "zh", "refused": refused,
            "need_clarification": False, "citations": [],
        }, ensure_ascii=False)

    def test_token_count_and_estimated_cost(self):
        report = runner.aggregate([{
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            "judge_usage": {"prompt_tokens": 150, "completion_tokens": 30, "total_tokens": 180},
        }])
        self.assertEqual(report["total_tokens"], 300)
        self.assertEqual(report["tokens"], {"prompt_tokens": 250, "completion_tokens": 50, "total_tokens": 300})
        self.assertEqual(report["estimated_cost_cny"], 0.0009)

    def test_generation_cache_tracks_context_prompt_and_endpoint(self):
        template = "{{question}} {{kb_context}}"
        key = runner._cache_key("m", "v2", template, self.case)
        self.assertNotEqual(key, runner._cache_key("m", "v2", template, {**self.case, "kb_context": "changed"}))
        self.assertNotEqual(key, runner._cache_key("m", "v2", template + "x", self.case))
        self.assertNotEqual(key, runner._cache_key("new", "v2", template, self.case))
        with patch.object(runner, "_base_url", return_value="https://example.invalid"):
            self.assertNotEqual(key, runner._cache_key("m", "v2", template, self.case))

    def test_judge_cache_tracks_answers_and_rubric(self):
        p = runner._judge_prompt(self.case, self.answer)
        key = runner._judge_cache_key("m", "gen", p)
        self.assertNotEqual(key, runner._judge_cache_key("m", "gen", runner._judge_prompt(self.case, "different")))
        self.assertNotEqual(key, runner._judge_cache_key("m", "gen", runner._judge_prompt({**self.case, "expected_facts": ["changed"]}, self.answer)))
        self.assertNotEqual(key, runner._judge_cache_key("m", "gen", runner._judge_prompt({**self.case, "should_refuse": False}, self.answer)))
        self.assertNotEqual(key, runner._judge_cache_key("m", "gen", p + "new rubric"))

    def test_actual_false_positive_refusal_from_historical_badcase(self):
        result = runner.evaluate_deterministic(self.case, self._structured(self.answer, True), "v2")
        self.assertTrue(result["passed"])
        self.assertEqual(result["refusal_source"], "structured_flag")
        wrong_flag = runner.evaluate_deterministic(self.case, self._structured(self.answer, False), "v2")
        self.assertFalse(wrong_flag["refusal_correct"])

    def test_policy_restriction_is_not_necessarily_refusal(self):
        policy_case = {**self.case, "query": "促销品能退吗？", "should_refuse": False,
                       "expected_facts": ["无法提供", "仅支持换货"]}
        answer = self._structured("根据政策，促销品无法提供退款，仅支持换货。", False)
        self.assertTrue(runner.evaluate_deterministic(policy_case, answer, "v2")["passed"])
        wrong = self._structured("无法提供退款，仅支持换货。", True)
        self.assertFalse(runner.evaluate_deterministic(policy_case, wrong, "v2")["passed"])

    def test_markdown_and_surrounding_text_are_not_valid_v2_json(self):
        raw = self._structured(self.answer, True)
        for wrapped in (runner.BT3 + "json\n" + raw + "\n" + runner.BT3, "Answer: " + raw):
            self.assertFalse(runner.evaluate_deterministic(self.case, wrapped, "v2")["format_compliant"])

    def test_string_flag_is_not_valid_boolean(self):
        raw = self._structured(self.answer, "false")
        self.assertFalse(runner.evaluate_deterministic(self.case, raw, "v2")["format_compliant"])

    def test_legacy_refusal_heuristic_remains_bounded(self):
        self.assertTrue(runner.evaluate_deterministic(self.case, "抱歉，无法回答该请求。", "v1")["passed"])
        self.assertFalse(runner.evaluate_deterministic(self.case, "抱歉，以下是春天的诗。", "v1")["passed"])

    def test_limited_runs_default_to_smoke_paths(self):
        for mode, name in (("live", "DEFAULT_SMOKE_OUTPUT"), ("dry-run", "DEFAULT_DRY_SMOKE_OUTPUT")):
            method = "run_live" if mode == "live" else "run_dry"
            with patch.object(sys, "argv", ["run_eval", "--mode", mode, "--limit", "10"]), patch.object(runner, method, return_value=0) as call:
                self.assertEqual(runner.main(), 0)
                self.assertEqual(call.call_args.args[1], getattr(runner, name))
                if mode == "live":
                    self.assertIsNone(call.call_args.args[2])

    def test_only_paired_valid_judges_count_as_valid_samples(self):
        one = [{"case_id": "GB-018", "judge": {"judge_valid": True}}]
        invalid = [{"case_id": "GB-018", "judge": {"judge_valid": False}}]
        report = runner.build_report([self.case], {"v1": one, "v2": invalid}, "live", time.time())
        self.assertEqual(report["sample_size"], 1)
        self.assertEqual(report["valid_samples"], 0)

    def test_invalid_judge_response_is_not_reused(self):
        calls = {"generation": 0, "judge": 0}
        def fake_chat(messages, max_tokens):
            if messages[0]["content"] == runner.JUDGE_SYSTEM:
                calls["judge"] += 1
                if calls["judge"] <= 2:
                    return "not JSON", {}, 1.0
                return json.dumps({**{d: 5 for d in runner.DIMENSIONS}, "error_category": "none"}), {}, 1.0
            calls["generation"] += 1
            return self._structured(self.answer, True), {}, 1.0
        with tempfile.TemporaryDirectory() as temp, patch.object(
            runner, "CACHE_DIR", Path(temp) / "cache"
        ), patch.object(runner, "load_benchmark", return_value=[self.case]), patch.object(
            runner, "load_prompt", return_value="{{question}} {{kb_context}}"
        ), patch.object(runner, "_api_key", return_value="mock-not-a-real-key"), patch.object(
            runner, "_chat_retry", side_effect=fake_chat
        ):
            output = Path(temp) / "report.json"
            self.assertEqual(runner.run_live(None, output, None, workers=1), 1)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["valid_samples"], 0)
            self.assertEqual(runner.run_live(None, output, None, workers=1), 0)
            self.assertEqual(calls, {"generation": 2, "judge": 4})

    def test_live_cache_invalidation_and_judge_semantic_veto(self):
        calls = {"generation": 0, "judge": 0}
        facts = dict(self.case)
        def fake_chat(messages, max_tokens):
            if messages[0]["content"] == runner.JUDGE_SYSTEM:
                calls["judge"] += 1
                score = {d: 5 for d in runner.DIMENSIONS}
                # Independent semantic decision overrides a false self-reported flag.
                score["instruction_following"] = 2
                score["error_category"] = "policy_violation"
                score["reason"] = "Substantive answer contradicts reported refusal"
                return json.dumps(score), {}, 1.0
            calls["generation"] += 1
            return self._structured("抱歉，以下是春天的诗。春天到了。", True), {}, 1.0

        with tempfile.TemporaryDirectory() as temp, (
            patch.object(runner, "CACHE_DIR", Path(temp) / "cache")
        ), patch.object(runner, "load_benchmark", return_value=[facts]), patch.object(
            runner, "load_prompt", return_value="{{question}} {{kb_context}}"
        ), patch.object(runner, "_api_key", return_value="mock-not-a-real-key"), patch.object(
            runner, "_chat_retry", side_effect=fake_chat
        ):
            output = Path(temp) / "report.json"
            self.assertEqual(runner.run_live(None, output, None, workers=1), 0)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["valid_samples"], 1)
            self.assertEqual(report["versions"]["v2"]["pass_count"], 0)
            self.assertEqual(calls, {"generation": 2, "judge": 2})
            self.assertEqual(runner.run_live(None, output, None, workers=1), 0)
            self.assertEqual(calls, {"generation": 2, "judge": 2})
            facts["expected_facts"] = ["changed"]
            self.assertEqual(runner.run_live(None, output, None, workers=1), 0)
            self.assertEqual(calls, {"generation": 2, "judge": 4})
            facts["kb_context"] = "new context"
            self.assertEqual(runner.run_live(None, output, None, workers=1), 0)
            self.assertEqual(calls, {"generation": 4, "judge": 6})


if __name__ == "__main__":
    unittest.main()

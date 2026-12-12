import json
import unittest
from types import SimpleNamespace

from src.scoring.ai_rubric import (
    AiRubricError,
    AiScorer,
    DIMENSIONS,
    build_messages,
    heuristic_scores,
    parse_response,
)


class ParseTest(unittest.TestCase):
    def test_parse_valid_json(self):
        payload = {
            "dimension_scores": {
                "concept_fluency": 3,
                "concept_flexibility": 2,
                "logic_chain": 2,
                "question_quality": 1,
            },
            "dimension_reasons": {"logic_chain": "写出了氧化与水分"},
            "confidence": 0.8,
        }
        result = parse_response("```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```")
        self.assertEqual(result.scores["concept_fluency"], 3.0)
        self.assertEqual(result.source, "real")
        self.assertAlmostEqual(result.confidence, 0.8)
        self.assertEqual(result.notes["logic_chain"], "写出了氧化与水分")

    def test_missing_dimension_rejected(self):
        with self.assertRaises(AiRubricError):
            parse_response('{"dimension_scores": {"concept_fluency": 1}}')

    def test_out_of_range_rejected(self):
        payload = {"dimension_scores": {key: 0 for key in DIMENSIONS}}
        payload["dimension_scores"]["logic_chain"] = 5
        with self.assertRaises(AiRubricError):
            parse_response(json.dumps(payload))

    def test_non_json_rejected(self):
        with self.assertRaises(AiRubricError):
            parse_response("这道题不错，给 2 分。")


class HeuristicTest(unittest.TestCase):
    def test_empty_answer_scores_zero_but_valid(self):
        result = heuristic_scores("")
        self.assertEqual(result.source, "heuristic")
        self.assertEqual(set(result.scores), set(DIMENSIONS))
        self.assertEqual(result.scores["logic_chain"], 0.0)

    def test_rich_answer_scores_higher(self):
        answer = (
            "铁生锈是因为铁与空气中的氧气和水发生了氧化反应，生成铁锈。"
            "温度越高、湿度越大，反应越快。为什么盐会加快生锈？"
        )
        result = heuristic_scores(answer)
        for dim in DIMENSIONS:
            self.assertGreaterEqual(result.scores[dim], 0.0)
        self.assertGreaterEqual(result.scores["concept_fluency"], 2.0)
        self.assertEqual(result.scores["logic_chain"], 2.0)
        self.assertEqual(result.scores["question_quality"], 2.0)

    def test_messages_include_rubric_and_answer(self):
        messages = build_messages("铁生锈是氧化反应。")
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("logic_chain", messages[1]["content"])
        self.assertIn("铁生锈", messages[1]["content"])


class FakeCompletions:
    def __init__(self, content: str | None = None, error: Exception | None = None):
        self.content = content
        self.error = error
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeClient:
    def __init__(self, completions: FakeCompletions):
        self.chat = SimpleNamespace(completions=completions)


class ScorerTest(unittest.TestCase):
    def test_without_key_uses_heuristic(self):
        scorer = AiScorer.from_settings(SimpleNamespace(api_key="", model="deepseek-chat"))
        self.assertEqual(scorer.source, "heuristic")
        result = scorer.score("铁和氧气、水反应生成铁锈。")
        self.assertEqual(result.source, "heuristic")

    def test_with_key_uses_model(self):
        payload = {
            "dimension_scores": {key: 1 for key in DIMENSIONS},
            "dimension_reasons": {},
            "confidence": 0.6,
        }
        completions = FakeCompletions(json.dumps(payload))
        scorer = AiScorer(FakeClient(completions), model="deepseek-chat")
        result = scorer.score("铁生锈。")
        self.assertEqual(result.source, "real")
        self.assertEqual(completions.calls[0]["temperature"], 0.0)
        self.assertEqual(result.scores["logic_chain"], 1.0)

    def test_model_error_wrapped(self):
        scorer = AiScorer(FakeClient(FakeCompletions(error=RuntimeError("boom"))))
        with self.assertRaises(AiRubricError):
            scorer.score("铁生锈。")


if __name__ == "__main__":
    unittest.main()

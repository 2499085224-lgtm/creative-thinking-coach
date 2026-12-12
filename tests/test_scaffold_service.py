"""支架服务测试：模板兜底、模型路径、守卫回退与阶段限制。"""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from src.scaffold.client import ScriptedDiagnosisClient
from src.scaffold.library import NOT_PERMITTED_NOTICE, TOO_SHORT_NOTICE
from src.scaffold.policy import PolicyState, PriorHint
from src.scaffold.service import ScaffoldService, build_scaffold_service

ANSWER = "苹果切开 → 变黄 → 不好吃"


def model_json(**overrides: object) -> str:
    data = {
        "primary_code": "D2-2",
        "secondary_code": "",
        "evidence": [{"quote": "变黄", "why": "缺少成因"}],
        "focus": "你写着变黄，但没说清它是怎么来的",
        "question": "变黄之前，果肉里发生了什么变化？",
        "confidence": 0.8,
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


class TemplateServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.service = ScaffoldService(source="mock")

    def assess(self, text: str = ANSWER, **state_kwargs):
        state = PolicyState(module="logic", **state_kwargs)
        return self.service.assess(module="logic", answer_text=text, state=state)

    def test_template_message_quotes_student_words(self) -> None:
        result = self.assess()
        self.assertEqual(result.code, "D2-2")
        self.assertEqual(result.level, 1)
        self.assertIn("苹果切开", result.message)
        self.assertIn("变黄", result.message)
        self.assertEqual(result.source, "mock")
        self.assertEqual(result.evidence, ("苹果切开", "变黄"))

    def test_second_submission_escalates(self) -> None:
        prior = PriorHint(code="D2-2", level=1, answer_fingerprint="old")
        result = self.assess(prior_hints=(prior,), current_fingerprint="new")
        self.assertEqual(result.level, 2)
        self.assertIn("过渡量", result.message)

    def test_third_submission_reaches_level_three(self) -> None:
        prior = PriorHint(code="D2-2", level=2, answer_fingerprint="old")
        result = self.assess(prior_hints=(prior,), current_fingerprint="new")
        self.assertEqual(result.level, 3)
        self.assertIn("补中间一格", result.message)

    def test_duplicate_fingerprint_keeps_level(self) -> None:
        prior = PriorHint(code="D2-2", level=2, answer_fingerprint="same")
        result = self.assess(prior_hints=(prior,), current_fingerprint="same")
        self.assertEqual(result.level, 2)
        self.assertTrue(result.duplicate)
        self.assertEqual(result.reason, "reused")

    def test_request_more_escalates(self) -> None:
        prior = PriorHint(code="D2-2", level=1, answer_fingerprint="same")
        result = self.assess(
            prior_hints=(prior,), current_fingerprint="same", request_kind="request_more"
        )
        self.assertEqual(result.level, 2)

    def test_not_permitted_stage(self) -> None:
        result = self.assess(allowed=False)
        self.assertEqual(result.level, 0)
        self.assertEqual(result.message, NOT_PERMITTED_NOTICE)

    def test_empty_answer(self) -> None:
        result = self.assess(text="   ")
        self.assertEqual(result.reason, "answer_too_short")
        self.assertEqual(result.message, TOO_SHORT_NOTICE)

    def test_no_difficulty(self) -> None:
        result = self.service.assess(
            module="concept",
            answer_text="氧化反应，酶，颜色变化",
            state=PolicyState(module="concept"),
        )
        self.assertEqual(result.code, "NONE")
        self.assertEqual(result.level, 0)

    def test_latency_and_detector_logged(self) -> None:
        result = self.assess()
        self.assertGreaterEqual(result.latency_ms, 0)
        self.assertIn("findings", result.detector)

    def test_default_factory_is_mock(self) -> None:
        service = build_scaffold_service()
        self.assertEqual(service.source, "mock")


class ModelServiceTest(unittest.TestCase):
    def make(self, payloads: list[str], source: str = "real") -> tuple[ScaffoldService, ScriptedDiagnosisClient]:
        client = ScriptedDiagnosisClient(payloads)
        return ScaffoldService(client=client, source=source), client

    def test_model_code_used(self) -> None:
        service, client = self.make([model_json()])
        result = service.assess(
            module="logic", answer_text=ANSWER, state=PolicyState(module="logic")
        )
        self.assertEqual(result.code, "D2-2")
        self.assertEqual(result.level, 1)
        self.assertEqual(result.source, "real")
        self.assertIn("变黄之前", result.message)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(result.model_name, "scripted")

    def test_model_code_for_concept(self) -> None:
        answer = "苹果切开后变黄了，看起来很漂亮"
        payload = json.dumps(
            {
                "primary_code": "D1-1",
                "secondary_code": "",
                "evidence": [{"quote": "看起来很漂亮", "why": "日常描述"}],
                "focus": "你写的是日常感受",
                "question": "科学课上会用哪个词描述这个变化？",
                "confidence": 0.8,
            },
            ensure_ascii=False,
        )
        service, _ = self.make([payload])
        result = service.assess(
            module="concept", answer_text=answer, state=PolicyState(module="concept")
        )
        self.assertEqual(result.code, "D1-1")
        self.assertIn("看起来很漂亮", result.message)

    def test_invalid_json_falls_back_to_template(self) -> None:
        service, _ = self.make(["不是 JSON"])
        result = service.assess(
            module="logic", answer_text=ANSWER, state=PolicyState(module="logic")
        )
        self.assertEqual(result.code, "D2-2")
        self.assertIn("parse:no_json_object", result.fallback_reason)
        self.assertIn("苹果切开", result.message)

    def test_fabricated_evidence_falls_back(self) -> None:
        payload = model_json(evidence=[{"quote": "果肉里的细菌大量繁殖", "why": "编造"}])
        service, _ = self.make([payload])
        result = service.assess(
            module="logic", answer_text=ANSWER, state=PolicyState(module="logic")
        )
        self.assertIn("parse:missing_valid_evidence", result.fallback_reason)
        self.assertNotIn("细菌", result.message)

    def test_model_none_keeps_local_objective_override(self) -> None:
        payload = model_json(primary_code="NONE", evidence=[], focus="", question="")
        service, _ = self.make([payload])
        result = service.assess(
            module="concept", answer_text="变黄", state=PolicyState(module="concept")
        )
        self.assertEqual(result.code, "D1-3")
        self.assertIn("objective_override", result.fallback_reason)

    def test_model_none_without_objective_returns_none(self) -> None:
        payload = model_json(primary_code="NONE", evidence=[], focus="", question="")
        service, _ = self.make([payload])
        result = service.assess(
            module="concept",
            answer_text="氧化反应，酶，颜色变化",
            state=PolicyState(module="concept"),
        )
        self.assertEqual(result.code, "NONE")

    def test_model_focus_with_answer_rejected(self) -> None:
        payload = model_json(focus="正确答案是氧化反应")
        service, _ = self.make([payload])
        result = service.assess(
            module="logic", answer_text=ANSWER, state=PolicyState(module="logic")
        )
        self.assertIn("focus:", result.fallback_reason)
        self.assertNotIn("正确答案", result.message)

    def test_client_failure_falls_back_to_template(self) -> None:
        service, _ = self.make([])
        result = service.assess(
            module="logic", answer_text=ANSWER, state=PolicyState(module="logic")
        )
        self.assertIn("model_unavailable", result.fallback_reason)
        self.assertIn("苹果切开", result.message)

    def test_model_level_escalation_uses_prior_hints(self) -> None:
        service, _ = self.make([model_json()])
        prior = PriorHint(code="D2-2", level=2, answer_fingerprint="old")
        result = service.assess(
            module="logic",
            answer_text=ANSWER,
            state=PolicyState(module="logic", prior_hints=(prior,), current_fingerprint="new"),
        )
        self.assertEqual(result.level, 3)

    def test_off_source_never_calls_client(self) -> None:
        client = ScriptedDiagnosisClient([model_json()])
        service = ScaffoldService(client=client, source="off")
        result = service.assess(
            module="logic", answer_text=ANSWER, state=PolicyState(module="logic")
        )
        self.assertEqual(result.message, NOT_PERMITTED_NOTICE)
        self.assertEqual(client.calls, [])


    def test_unexpected_client_error_falls_back(self) -> None:
        class BrokenClient:
            model_name = "broken"

            def complete(self, messages, **kwargs):  # type: ignore[no-untyped-def]
                raise RuntimeError("network exploded")

        service = ScaffoldService(client=BrokenClient(), source="real")  # type: ignore[arg-type]
        result = service.assess(
            module="logic", answer_text=ANSWER, state=PolicyState(module="logic")
        )
        self.assertIn("model_error:RuntimeError", result.fallback_reason)
        self.assertIn("苹果切开", result.message)

    def test_real_source_without_key_reports_build_error(self) -> None:
        service = build_scaffold_service("real", config=SimpleNamespace(api_key=""))
        self.assertEqual(service.source, "mock")
        # create_client 未配置密钥时会抛 ConfigError，工厂必须降级并记录原因。
        self.assertNotEqual(service.build_error, "")


if __name__ == "__main__":
    unittest.main()
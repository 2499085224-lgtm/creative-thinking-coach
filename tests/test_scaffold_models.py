"""模型输出解析测试。"""

from __future__ import annotations

import json
import unittest

from src.scaffold.models import DiagnosisParseError, parse_model_diagnosis

ANSWER = "苹果切开 → 变黄 → 不好吃"


def payload(**overrides: object) -> str:
    data = {
        "primary_code": "D2-2",
        "secondary_code": "",
        "evidence": [{"quote": "变黄", "why": "这一步缺少成因"}],
        "focus": "你写着变黄，但没说清它是怎么来的",
        "question": "变黄之前，果肉里发生了什么变化？",
        "confidence": 0.8,
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


class ParseModelDiagnosisTest(unittest.TestCase):
    def test_valid_payload(self) -> None:
        result = parse_model_diagnosis(payload(), module="logic", answer_text=ANSWER)
        self.assertEqual(result.primary_code, "D2-2")
        self.assertEqual(result.quotes(), ("变黄",))
        self.assertAlmostEqual(result.confidence, 0.8)

    def test_code_fence_stripped(self) -> None:
        raw = "```json\n" + payload() + "\n```"
        result = parse_model_diagnosis(raw, module="logic", answer_text=ANSWER)
        self.assertEqual(result.primary_code, "D2-2")

    def test_extra_text_around_json(self) -> None:
        raw = "诊断如下：\n" + payload() + "\n以上。"
        result = parse_model_diagnosis(raw, module="logic", answer_text=ANSWER)
        self.assertEqual(result.primary_code, "D2-2")

    def test_none_code_clears_fields(self) -> None:
        raw = payload(primary_code="NONE", evidence=[], focus="", question="")
        result = parse_model_diagnosis(raw, module="logic", answer_text=ANSWER)
        self.assertEqual(result.primary_code, "")
        self.assertEqual(result.evidence, ())

    def test_invalid_code_rejected(self) -> None:
        with self.assertRaises(DiagnosisParseError) as ctx:
            parse_model_diagnosis(payload(primary_code="D4-9"), module="logic", answer_text=ANSWER)
        self.assertIn("invalid_code", ctx.exception.reason)

    def test_code_from_other_module_rejected(self) -> None:
        with self.assertRaises(DiagnosisParseError) as ctx:
            parse_model_diagnosis(payload(primary_code="D3-1"), module="logic", answer_text=ANSWER)
        self.assertIn("code_not_allowed_for_module", ctx.exception.reason)

    def test_fabricated_evidence_rejected(self) -> None:
        raw = payload(evidence=[{"quote": "苹果遇到了细菌", "why": "编造"}])
        with self.assertRaises(DiagnosisParseError) as ctx:
            parse_model_diagnosis(raw, module="logic", answer_text=ANSWER)
        self.assertEqual(ctx.exception.reason, "missing_valid_evidence")

    def test_partially_fabricated_evidence_filtered(self) -> None:
        raw = payload(
            evidence=[
                {"quote": "苹果遇到了细菌", "why": "编造"},
                {"quote": "不好吃", "why": "真实"},
            ]
        )
        result = parse_model_diagnosis(raw, module="logic", answer_text=ANSWER)
        self.assertEqual(result.quotes(), ("不好吃",))

    def test_missing_evidence_rejected_when_code_present(self) -> None:
        with self.assertRaises(DiagnosisParseError):
            parse_model_diagnosis(payload(evidence=[]), module="logic", answer_text=ANSWER)

    def test_invalid_json_rejected(self) -> None:
        with self.assertRaises(DiagnosisParseError) as ctx:
            parse_model_diagnosis("这不是 JSON", module="logic", answer_text=ANSWER)
        self.assertEqual(ctx.exception.reason, "no_json_object")

    def test_confidence_clamped(self) -> None:
        result = parse_model_diagnosis(payload(confidence=5), module="logic", answer_text=ANSWER)
        self.assertEqual(result.confidence, 1.0)

    def test_secondary_equals_primary_cleared(self) -> None:
        result = parse_model_diagnosis(
            payload(secondary_code="D2-2"), module="logic", answer_text=ANSWER
        )
        self.assertEqual(result.secondary_code, "")


if __name__ == "__main__":
    unittest.main()
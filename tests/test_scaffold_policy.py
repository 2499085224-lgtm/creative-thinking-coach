"""提示层级策略测试：首现、升级、封顶、重放与阶段限制。"""

from __future__ import annotations

import unittest

from src.scaffold.detectors import LocalFinding
from src.scaffold.policy import PolicyState, PriorHint, ScaffoldPolicy


def finding(code: str, module: str = "logic", evidence: tuple[str, ...] = ("甲", "乙")) -> LocalFinding:
    return LocalFinding(code=code, module=module, evidence=evidence, confidence=0.9)


class ScaffoldPolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = ScaffoldPolicy()

    def decide(self, findings, state, preferred_code=None):
        return self.policy.decide(findings, state, preferred_code=preferred_code)

    def test_first_difficulty_is_level_one(self) -> None:
        decision = self.decide([finding("D2-1")], PolicyState(module="logic"))
        self.assertEqual(decision.code, "D2-1")
        self.assertEqual(decision.level, 1)
        self.assertEqual(decision.reason, "first_difficulty")
        self.assertTrue(decision.is_new)

    def test_persisted_difficulty_escalates(self) -> None:
        prior = PriorHint(code="D2-1", level=1, answer_fingerprint="a")
        decision = self.decide(
            [finding("D2-1")],
            PolicyState(module="logic", prior_hints=(prior,), current_fingerprint="b"),
        )
        self.assertEqual(decision.level, 2)
        self.assertEqual(decision.reason, "persisted")

    def test_level_caps_at_three(self) -> None:
        prior = PriorHint(code="D2-1", level=3, answer_fingerprint="a")
        decision = self.decide(
            [finding("D2-1")],
            PolicyState(module="logic", prior_hints=(prior,), current_fingerprint="b"),
        )
        self.assertEqual(decision.level, 3)
        self.assertEqual(decision.reason, "max_level")
        self.assertTrue(decision.max_level)

    def test_request_more_escalates_without_new_answer(self) -> None:
        prior = PriorHint(code="D2-2", level=1, answer_fingerprint="same")
        decision = self.decide(
            [finding("D2-2")],
            PolicyState(
                module="logic",
                prior_hints=(prior,),
                request_kind="request_more",
                current_fingerprint="same",
            ),
        )
        self.assertEqual(decision.level, 2)
        self.assertEqual(decision.reason, "requested_more")

    def test_same_answer_same_code_does_not_escalate(self) -> None:
        prior = PriorHint(code="D2-1", level=1, answer_fingerprint="same")
        decision = self.decide(
            [finding("D2-1")],
            PolicyState(module="logic", prior_hints=(prior,), current_fingerprint="same"),
        )
        self.assertEqual(decision.level, 1)
        self.assertEqual(decision.reason, "reused")
        self.assertTrue(decision.duplicate)

    def test_different_code_keeps_its_own_level(self) -> None:
        prior = PriorHint(code="D2-1", level=2, answer_fingerprint="a")
        decision = self.decide(
            [finding("D2-3")],
            PolicyState(module="logic", prior_hints=(prior,), current_fingerprint="b"),
        )
        self.assertEqual(decision.code, "D2-3")
        self.assertEqual(decision.level, 1)

    def test_no_findings_returns_none(self) -> None:
        decision = self.decide([], PolicyState(module="concept"))
        self.assertEqual(decision.code, "NONE")
        self.assertEqual(decision.level, 0)
        self.assertEqual(decision.reason, "no_difficulty_detected")

    def test_history_then_no_findings_reports_resolved(self) -> None:
        prior = PriorHint(code="D1-3", level=1, answer_fingerprint="a")
        decision = self.decide([], PolicyState(module="concept", prior_hints=(prior,)))
        self.assertEqual(decision.reason, "resolved")

    def test_not_permitted_stage(self) -> None:
        decision = self.decide(
            [finding("D2-1")],
            PolicyState(module="logic", allowed=False),
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.level, 0)
        self.assertEqual(decision.reason, "not_permitted")

    def test_preferred_code_overrides_detector_choice(self) -> None:
        decision = self.decide(
            [finding("D2-1"), finding("D2-3")],
            PolicyState(module="logic"),
            preferred_code="D2-3",
        )
        self.assertEqual(decision.code, "D2-3")


if __name__ == "__main__":
    unittest.main()
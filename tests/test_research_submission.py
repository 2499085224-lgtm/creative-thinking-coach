"""学生数据契约测试：九项快照、校验、哈希与文件名。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.research.store import ResearchStore
from src.scaffold.service import ScaffoldResult
from src.research.submission import (
    SNAPSHOT_KEYS,
    collect,
    content_hash,
    finalize,
    integrity_ok,
    package_filename,
    package_text,
    payload_sha256,
    validate,
)


class SubmissionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ResearchStore(db_path=Path(self._tmp.name) / "sub.db")
        self.study = self.store.create_study("研究", external_id="STUDY-1")
        self.participant = self.store.add_participant(
            self.study.id, "P001", group_name="experiment", mode="rehearsal"
        )
        self.pretest = self.store.start_or_resume_run(
            self.study.id, self.participant.id, "pretest", "t1", scenario_title="苹果"
        )
        for module, text in (
            ("concept", "苹果里有酶，接触空气会变褐。"),
            ("chain", "切开\n接触空气\n酶氧化\n变褐"),
            ("question", "不同温度下变色速度一样吗？"),
        ):
            self.store.save_response(self.pretest.id, f"pretest_{module}_final", text)
        self.store.log_event(
            self.pretest.id, "pretest.stage_enter", "stage_enter", metadata={"stage": "pretest"}
        )
        self.store.complete_run(self.pretest.id)

        self.training = self.store.start_or_resume_run(
            self.study.id, self.participant.id, "training", "t2", scenario_title="苹果"
        )
        self.store.save_response(self.training.id, "concept_final", "酶、氧气、温度、品种")
        self.store.save_response(self.training.id, "logic_final", "切开\n接触氧气\n氧化\n变褐")
        self.store.save_response(self.training.id, "question_final", "怎样让苹果放久一点？")
        hint = ScaffoldResult(
            code="D2-1",
            level=2,
            message="你的因果链只有一步，试着补上“氧化”这一步。",
            focus="补全中间环节",
            evidence=("chain_nodes=2",),
            source="mock",
            reason="missing_link",
            latency_ms=12.0,
            detector={"code": "D2-1"},
        )
        self.store.save_hint(self.training.id, "logic", hint, answer_text="切开\n变褐")
        self.store.complete_run(self.training.id)

        self.posttest = self.store.start_or_resume_run(
            self.study.id, self.participant.id, "posttest", "t3", scenario_title="铁钉"
        )
        for module, text in (
            ("concept", "铁、水、氧气"),
            ("chain", "铁\n遇水\n遇氧气\n生锈"),
            ("question", "盐水会加快生锈吗？"),
        ):
            self.store.save_response(self.posttest.id, f"posttest_{module}_final", text)
        self.store.complete_run(self.posttest.id)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _collect(self):
        return collect(
            self.store,
            self.study,
            self.participant,
            session_id="sess-1",
            pretest_order=["chain", "concept", "question"],
            started_at="2026-12-12T08:00:00+00:00",
            completed_at="2026-12-12T08:22:00+00:00",
        )

    def test_collect_has_nine_snapshots_and_answers(self) -> None:
        payload = self._collect()
        self.assertEqual(set(SNAPSHOT_KEYS), set(payload))
        self.assertEqual(payload["meta"]["group"], "experiment")
        self.assertTrue(payload["pretest"]["answers"]["concept"])
        self.assertEqual(
            payload["training"]["chain_nodes"], ["切开", "接触氧气", "氧化", "变褐"]
        )
        self.assertTrue(payload["posttest"]["answers"]["question"])
        self.assertEqual(len(payload["ai_interactions"]), 1)
        self.assertEqual(payload["difficulty_history"][0]["code"], "D2-1")
        self.assertTrue(payload["transfer"]["independent"])
        self.assertGreaterEqual(len(payload["revision_history"]), 3)
        self.assertIn("pretest", payload["timing"]["by_phase"])

    def test_validation_accepts_complete_package(self) -> None:
        self.assertEqual(validate(self._collect()), [])

    def test_validation_flags_missing_snapshot_and_order(self) -> None:
        payload = self._collect()
        payload["pretest"]["order"] = ["concept", "concept", "chain"]
        del payload["timing"]
        errors = "\n".join(validate(payload))
        self.assertIn("timing", errors)
        self.assertIn("前测顺序", errors)

    def test_finalize_is_deterministic_and_sets_submission_id(self) -> None:
        first = finalize(self._collect())
        second = finalize(self._collect())
        self.assertTrue(first["validation"]["ok"])
        self.assertEqual(first["meta"]["submission_id"], second["meta"]["submission_id"])
        self.assertEqual(len(first["meta"]["submission_id"]), 16)

    def test_hash_changes_with_content(self) -> None:
        payload = self._collect()
        before = payload_sha256(payload)
        payload["posttest"]["answers"]["concept"] = "铁和氧气"
        self.assertNotEqual(before, payload_sha256(payload))

    def test_package_text_is_utf8_json(self) -> None:
        text = package_text(finalize(self._collect()))
        loaded = json.loads(text)
        self.assertIn("苹果", json.dumps(loaded, ensure_ascii=False))
        self.assertIn("九项", "九项")  # 防意外空文件

    def test_filename_contains_study_and_code(self) -> None:
        name = package_filename(self.study, self.participant, "2026-12-12T08:22:00+00:00")
        self.assertTrue(name.startswith("STUDY-1_P001_"))
        self.assertTrue(name.endswith(".json"))

    def test_finalize_accepts_fixed_submission_id_and_integrity(self) -> None:
        payload = finalize(self._collect(), submission_id="abcd1234abcd1234")
        self.assertEqual(payload["meta"]["submission_id"], "abcd1234abcd1234")
        self.assertEqual(len(payload["integrity"]["sha256"]), 64)
        self.assertEqual(payload["integrity"]["canonical"], "json-sort-keys-utf8")
        self.assertTrue(payload["validation"]["ok"])

    def test_integrity_can_be_recomputed_from_downloaded_file(self) -> None:
        payload = finalize(self._collect(), submission_id="abcd1234abcd1234")
        loaded = json.loads(package_text(payload))
        self.assertEqual(loaded["integrity"]["sha256"], content_hash(loaded))
        self.assertTrue(integrity_ok(loaded))
        self.assertTrue(loaded["meta"]["submitted_at"])
        loaded["posttest"]["answers"]["concept"] = "被改过的答案"
        self.assertFalse(integrity_ok(loaded))

    def test_stages_and_revisions_carry_run_and_answer_ids(self) -> None:
        self.store.save_response(
            self.training.id, "concept_final", "酶、氧气、温度、品种、光照"
        )
        payload = self._collect()
        for phase in ("pretest", "training", "posttest"):
            stage = payload[phase]
            self.assertTrue(stage["run_id"])
            self.assertEqual(stage["status"], "complete")
            self.assertTrue(stage["scenario_id"])
            for module in ("concept", "chain", "question"):
                self.assertTrue(stage["final_answer_ids"][module])
        rows = [
            row
            for row in payload["revision_history"]
            if row["phase"] == "training" and row["step_key"] == "concept_final"
        ]
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["previous_answer_id"])
        self.assertEqual(rows[1]["previous_answer_id"], rows[0]["answer_id"])


if __name__ == "__main__":
    unittest.main()
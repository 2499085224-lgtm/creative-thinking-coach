"""收件检查：去重、查漏、冲突、打包。"""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from src.research import receiver
from src.research.submission import STAGE_STEP_KEYS, finalize, package_text


def _payload(participant: str, *, study: str = "S-RCV", group: str = "experiment") -> dict:
    nodes = [
        {"node_id": "n1", "text": "苹果切开"},
        {"node_id": "n2", "text": "接触氧气"},
        {"node_id": "n3", "text": "颜色变深"},
    ]
    answers = {
        module: {
            "answer_text": "苹果切开后会变色，因为有氧气参与。",
            "chain_nodes": nodes if module == "chain" else [],
            "duration_seconds": 12,
        }
        for module in ("concept", "chain", "question")
    }
    return finalize(
        {
            "meta": {
                "study_id": study,
                "participant_id": participant,
                "group": group,
                "mode": "formal",
                "schema_version": "1.0",
                "app_version": "test",
                "completed_at": "2026-12-01T10:00:00+08:00",
            },
            "pretest": {"answers": dict(answers), "order": ["concept", "chain", "question"]},
            "training": {"answers": dict(answers), "chain_nodes": []},
            "posttest": {"answers": dict(answers), "order": ["concept", "chain", "question"]},
            "ai_interactions": [],
            "difficulty_history": [],
            "revision_history": [],
            "timing": {"total_seconds": 100, "by_phase": {}, "items": {}},
            "transfer": {"independent": True, "answers": {}},
        }
    )


class ReceiverTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, name: str, payload: dict) -> Path:
        path = self.root / name
        path.write_text(package_text(payload), encoding="utf-8")
        return path

    def test_scan_counts_valid_duplicate_conflict_invalid(self) -> None:
        first = self._write("P001.json", _payload("P001"))
        duplicate = self._write("P001 (1).json", _payload("P001"))
        conflict = self._write("P001_other.json", _payload("P001", group="control"))
        bad = self.root / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        other = self._write("P002.json", _payload("P002"))
        result = receiver.scan([first, duplicate, conflict, bad, other], roster=["P001", "P002", "P003"])
        self.assertEqual(len(result.receipts), 4)
        self.assertEqual(len(result.invalid), 1)
        self.assertTrue(result.duplicates)
        self.assertEqual(len(result.conflicts), 1)
        self.assertEqual(result.missing, ["P003"])
        self.assertIn("尚未收到：P003", receiver.report_text(result))

    def test_scan_ignores_non_json(self) -> None:
        note = self.root / "readme.txt"
        note.write_text("hi", encoding="utf-8")
        result = receiver.scan([note])
        self.assertEqual(result.receipts, [])

    def test_summary_and_package(self) -> None:
        self._write("P001.json", _payload("P001"))
        self._write("P002.json", _payload("P002", group="control"))
        result = receiver.scan(list(self.root.glob("*.json")))
        summary = receiver.write_summary(self.root / "summary.csv", result)
        text = summary.read_text(encoding="utf-8-sig")
        self.assertIn("participant_id", text)
        self.assertIn("P002", text)
        archive = receiver.package_zip(result, self.root / "bundle.zip")
        with zipfile.ZipFile(archive) as bundle:
            names = bundle.namelist()
        self.assertIn("_manifest.csv", names)
        self.assertEqual(sum(1 for name in names if name.endswith(".json")), 2)

    def test_roster_codes(self) -> None:
        path = self.root / "roster.csv"
        path.write_text("participant_id,group\np001,experiment\n,control\n", encoding="utf-8")
        self.assertEqual(receiver.read_roster_codes(path), ["P001"])
        path2 = self.root / "roster2.csv"
        path2.write_text("participant_code,batch_name\nP002,B1\n", encoding="utf-8")
        self.assertEqual(receiver.read_roster_codes(path2), ["P002"])

    def test_tampered_copy_keeps_the_verifiable_file(self) -> None:
        original = finalize(
            _payload("P001") | {"integrity": {}, "validation": {}},
            submission_id="fixed1234fixed1",
        )
        # 用同一交卷 ID 生成另一份内容（模拟被改过的副本）
        tampered = json.loads(json.dumps(original))
        tampered["posttest"]["answers"]["concept"]["answer_text"] = "被改过的答案"
        intact_path = self._write("a_intact.json", original)
        tampered_path = self._write("z_tampered.json", tampered)
        result = receiver.scan([intact_path, tampered_path], roster=["P001"])
        self.assertEqual(len(result.accepted), 1)
        self.assertEqual(result.accepted[0].path, intact_path)
        self.assertEqual(len(result.conflicts), 1)
        self.assertTrue(result.accepted[0].integrity_ok)

    def test_unknown_participant_is_not_counted(self) -> None:
        known = self._write("P001.json", _payload("P001"))
        unknown = self._write("P999.json", _payload("P999"))
        result = receiver.scan([known, unknown], roster=["P001", "P002"])
        self.assertEqual([item.participant_id for item in result.accepted], ["P001"])
        self.assertEqual([item["participant"] for item in result.unexpected], ["P999"])
        self.assertEqual(result.missing, ["P002"])
        self.assertIn("名单外编号", receiver.report_text(result))

    def test_invalid_meta_is_reported(self) -> None:
        bad = self.root / "bad.json"
        bad.write_text(json.dumps({"meta": {}}), encoding="utf-8")
        result = receiver.scan([bad])
        self.assertEqual(len(result.invalid), 1)
        self.assertTrue(result.invalid[0].errors)
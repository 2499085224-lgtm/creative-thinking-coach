"""编号表生成/导入测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.research.codes import hash_entry_code, normalize_entry_code
from src.research.roster import (
    ImportReport,
    RosterError,
    RosterRow,
    generate_rows,
    import_roster,
    read_roster_csv,
    validate_rows,
    write_roster_csv,
)
from src.research.store import ResearchStore

PEPPER = "roster-test-pepper"


class RosterFileTest(unittest.TestCase):
    def test_generate_rows_split_groups_and_unique_codes(self) -> None:
        rows = generate_rows(
            study_id="STUDY-A",
            batch_id="B1",
            n_experiment=3,
            n_control=2,
            mode="rehearsal",
        )
        self.assertEqual(len(rows), 5)
        self.assertEqual([r.group for r in rows].count("experiment"), 3)
        self.assertEqual([r.group for r in rows].count("control"), 2)
        self.assertEqual(len({normalize_entry_code(r.entry_code) for r in rows}), 5)
        self.assertEqual(rows[0].participant_id, "P001")
        self.assertTrue(all(r.mode == "rehearsal" for r in rows))

    def test_csv_roundtrip_uses_utf8_bom(self) -> None:
        rows = generate_rows(
            study_id="S1", batch_id="B1", n_experiment=1, n_control=1
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_roster_csv(Path(tmp) / "roster.csv", rows)
            self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
            loaded = read_roster_csv(path)
        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[0]["entry_code"], rows[0].entry_code)
        self.assertEqual(loaded[1]["group"], "control")

    def test_validation_reports_duplicates_and_bad_group(self) -> None:
        rows = [
            RosterRow("S1", "B1", "P001", "experiment", "formal", "v1", "K7Q2-M9X4"),
            RosterRow("S1", "B1", "P001", "control", "formal", "v1", "AAAA-BBBB"),
            RosterRow("S1", "B1", "P002", "teacher", "formal", "v1", "CCCC-DDDD"),
        ]
        errors = validate_rows(rows)
        joined = "\n".join(errors)
        self.assertIn("重复", joined)
        self.assertIn("group", joined)

    def test_mixed_modes_in_one_study_are_rejected(self) -> None:
        rows = [
            RosterRow("S1", "B1", "P001", "experiment", "formal"),
            RosterRow("S1", "B1", "P002", "control", "rehearsal"),
        ]
        self.assertTrue(any("模式" in e for e in validate_rows(rows)))

    def test_csv_missing_columns_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text("study_id,batch_id\nS1,B1\n", encoding="utf-8")
            with self.assertRaises(RosterError) as ctx:
                read_roster_csv(path)
        self.assertIn("缺少列", str(ctx.exception))


class RosterImportTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ResearchStore(db_path=Path(self._tmp.name) / "test.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_import_creates_study_batch_and_group_aware_participants(self) -> None:
        rows = [
            RosterRow("STUDY-X", "B1", "P001", "experiment", "rehearsal", "v1", "K7Q2-M9X4"),
            RosterRow("STUDY-X", "B1", "P002", "control", "rehearsal", "v1", "AAAA-BBBB"),
        ]
        report = import_roster(self.store, rows, PEPPER)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(len(report.created), 2)
        study = self.store.find_study_by_external_id("STUDY-X")
        self.assertIsNotNone(study)
        batch = self.store.find_batch(study.id, "B1")
        self.assertIsNotNone(batch)
        experiment = self.store.find_participant(study.id, "P001")
        control = self.store.find_participant(study.id, "P002")
        self.assertEqual(experiment.group_name, "experiment")
        self.assertEqual(control.group_name, "control")
        self.assertEqual(experiment.mode, "rehearsal")
        self.assertTrue(experiment.has_entry_code)
        found = self.store.find_participant_by_entry_hash(
            hash_entry_code("K7Q2-M9X4", PEPPER)
        )
        self.assertEqual(found.id, experiment.id)

    def test_reimport_is_idempotent(self) -> None:
        rows = generate_rows(
            study_id="STUDY-Y",
            batch_id="B1",
            n_experiment=1,
            n_control=1,
            mode="rehearsal",
        )
        first = import_roster(self.store, rows, PEPPER)
        second = import_roster(self.store, rows, PEPPER)
        self.assertEqual(len(first.created), 2)
        self.assertEqual(len(second.created), 0)
        self.assertEqual(len(second.skipped_existing), 2)
        self.assertEqual(second.studies_created, 0)
        self.assertEqual(second.batches_created, 0)

    def test_existing_participant_without_code_is_upgraded(self) -> None:
        study = self.store.create_study("旧研究", external_id="OLD")
        batch = self.store.create_batch(study.id, "B1")
        self.store.add_participant(
            study.id, "P001", batch_id=batch.id, group_name="experiment", mode="formal"
        )
        rows = [
            RosterRow("OLD", "B1", "P001", "experiment", "formal", "v1", "K7Q2-M9X4")
        ]
        report = import_roster(self.store, rows, PEPPER)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.upgraded_existing, ["P001"])
        participant = self.store.find_participant(study.id, "P001")
        self.assertTrue(participant.has_entry_code)

    def test_conflicting_group_blocks_whole_import(self) -> None:
        study = self.store.create_study("研究", external_id="C1")
        self.store.add_participant(
            study.id, "P001", group_name="experiment", mode="formal"
        )
        rows = [
            RosterRow("C1", "B1", "P001", "control", "formal", "v1", ""),
            RosterRow("C1", "B1", "P002", "experiment", "formal", "v1", ""),
        ]
        report = import_roster(self.store, rows, PEPPER)
        self.assertFalse(report.ok)
        self.assertEqual(len(report.created), 0)
        self.assertIsNone(self.store.find_participant(study.id, "P002"))

    def test_blank_entry_codes_are_generated(self) -> None:
        rows = [
            RosterRow("G1", "B1", "P001", "experiment", "rehearsal"),
        ]
        report = import_roster(self.store, rows, PEPPER)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(len(report.created), 1)
        code = report.created[0]["entry_code"]
        self.assertEqual(len(normalize_entry_code(code)), 8)


if __name__ == "__main__":
    unittest.main()
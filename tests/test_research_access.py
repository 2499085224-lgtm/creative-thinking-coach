"""学生参与码与登录会话测试（不连接真实 API、不写真实数据库）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.research.access import (
    STATUS_BUSY,
    STATUS_INVALID,
    STATUS_LOCKED,
    STATUS_OK,
    login,
    logout,
    resume,
)
from src.research.codes import (
    EntryCodeError,
    format_entry_code,
    generate_entry_code,
    hash_entry_code,
    load_or_create_pepper,
    mask_entry_code,
    normalize_entry_code,
)
from src.research.store import ResearchStore, SubmissionConflictError

PEPPER = "test-pepper-for-unit-tests"


class EntryCodeTest(unittest.TestCase):
    def test_generated_codes_have_expected_shape(self) -> None:
        seen = set()
        for _ in range(200):
            code = generate_entry_code()
            normalized = normalize_entry_code(code)
            self.assertEqual(len(normalized), 8)
            self.assertEqual(format_entry_code(normalized), code)
            seen.add(normalized)
        self.assertGreater(len(seen), 190)

    def test_normalization_is_forgiving_but_strict(self) -> None:
        self.assertEqual(normalize_entry_code(" k7q2-m9x4 "), "K7Q2M9X4")
        self.assertEqual(normalize_entry_code("K7Q2－M9X4"), "K7Q2M9X4")
        with self.assertRaises(EntryCodeError):
            normalize_entry_code("K7Q2")
        with self.assertRaises(EntryCodeError):
            normalize_entry_code("K7Q2-M9X4-EXTRA")
        with self.assertRaises(EntryCodeError):
            normalize_entry_code("")

    def test_mask_never_reveals_full_code(self) -> None:
        masked = mask_entry_code("K7Q2-M9X4")
        self.assertEqual(masked, "K7**-**X4")
        self.assertNotIn("Q2", masked)

    def test_hash_is_deterministic_and_pepper_dependent(self) -> None:
        first = hash_entry_code("K7Q2-M9X4", PEPPER)
        self.assertEqual(first, hash_entry_code("k7q2m9x4", PEPPER))
        self.assertNotEqual(first, hash_entry_code("K7Q2-M9X4", "another-pepper"))
        with self.assertRaises(EntryCodeError):
            hash_entry_code("K7Q2-M9X4", "")

    def test_pepper_file_is_created_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = load_or_create_pepper(tmp)
            second = load_or_create_pepper(tmp)
        self.assertEqual(first, second)
        self.assertGreaterEqual(len(first), 32)


class _StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ResearchStore(db_path=Path(self._tmp.name) / "test.db")
        self.study = self.store.create_study("测试研究", external_id="STUDY-A")
        self.batch = self.store.create_batch(self.study.id, "B1")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _participant(self, code: str = "E001", raw_entry: str = "K7Q2-M9X4", **kwargs):
        return self.store.add_participant(
            self.study.id,
            code,
            batch_id=self.batch.id,
            group_name=kwargs.pop("group_name", "experiment"),
            mode=kwargs.pop("mode", "formal"),
            entry_hash=hash_entry_code(raw_entry, PEPPER),
            **kwargs,
        )


class LoginTest(_StoreCase):
    def test_login_and_resume(self) -> None:
        participant = self._participant()
        result = login(self.store, "k7q2 m9x4", PEPPER, token_factory=lambda: "tok-1")
        self.assertTrue(result.ok)
        self.assertEqual(result.status, STATUS_OK)
        self.assertEqual(result.participant.id, participant.id)
        self.assertEqual(result.participant.group_name, "experiment")
        self.assertEqual(result.participant.mode, "formal")
        self.assertTrue(result.participant.has_entry_code)

        resumed = resume(self.store, "tok-1")
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed.participant_code, "E001")
        self.assertIsNone(resume(self.store, "bogus"))

    def test_wrong_code_does_not_reveal_validity(self) -> None:
        self._participant()
        result = login(self.store, "AAAA-BBBB", PEPPER)
        self.assertEqual(result.status, STATUS_INVALID)
        self.assertIn("不正确", result.message)
        self.assertLessEqual(result.remaining_attempts, 4)

    def test_repeated_failures_lock_that_code(self) -> None:
        self._participant()
        for _ in range(5):
            login(self.store, "AAAA-BBBB", PEPPER)
        locked = login(self.store, "AAAA-BBBB", PEPPER)
        self.assertEqual(locked.status, STATUS_LOCKED)
        self.assertIn("1 分钟", locked.message)
        # 锁只针对被反复尝试的码，不会把同一教室的其他学生一起锁住。
        self.assertTrue(login(self.store, "K7Q2-M9X4", PEPPER).ok)

    def test_malformed_entry_is_rejected_before_database(self) -> None:
        result = login(self.store, "123", PEPPER)
        self.assertEqual(result.status, "malformed")
        self.assertEqual(result.remaining_attempts, None)

    def test_second_device_is_blocked_until_force_takeover(self) -> None:
        self._participant()
        first = login(self.store, "K7Q2-M9X4", PEPPER, token_factory=lambda: "tok-a")
        second = login(self.store, "K7Q2-M9X4", PEPPER, token_factory=lambda: "tok-b")
        self.assertEqual(second.status, STATUS_BUSY)
        self.assertTrue(second.participant is not None)

        forced = login(
            self.store,
            "K7Q2-M9X4",
            PEPPER,
            token_factory=lambda: "tok-c",
            force=True,
        )
        self.assertTrue(forced.ok)
        self.assertIsNone(resume(self.store, "tok-a"))
        self.assertIsNone(resume(self.store, "tok-b"))
        self.assertIsNotNone(resume(self.store, "tok-c"))

    def test_logout_revokes_current_session(self) -> None:
        self._participant()
        result = login(self.store, "K7Q2-M9X4", PEPPER, token_factory=lambda: "tok-x")
        logout(self.store, result.token)
        self.assertIsNone(resume(self.store, "tok-x"))


class SubmissionStoreTest(_StoreCase):
    def _submission(self, store, participant, payload: str = '{"a":1}', digest: str = "h1"):
        return store.save_submission(
            submission_id="sub-1",
            study_id=self.study.id,
            participant_id=participant.id,
            batch_id=self.batch.id,
            group_name=participant.group_name,
            mode=participant.mode,
            schema_version="1.0.0",
            app_version="test",
            completed_at="2026-01-01T00:00:00+00:00",
            status="completed",
            payload_sha256=digest,
            payload_json=payload,
        )

    def test_submission_is_idempotent_and_conflict_safe(self) -> None:
        participant = self._participant()
        first = self._submission(self.store, participant)
        repeat = self._submission(self.store, participant)
        self.assertEqual(first.id, repeat.id)
        self.assertEqual(repeat.payload_sha256, "h1")
        with self.assertRaises(SubmissionConflictError):
            self._submission(self.store, participant, payload='{"a":2}', digest="h2")

    def test_download_and_upload_records(self) -> None:
        participant = self._participant()
        submission = self._submission(self.store, participant)
        self.store.record_download(submission.id)
        self.store.record_upload_attempt(
            submission.id, ok=False, http_status=500, error="timeout"
        )
        refreshed = self.store.get_submission(submission.id)
        self.assertEqual(refreshed.download_count, 1)
        self.assertIsNotNone(refreshed.last_downloaded_at)
        attempts = self.store.upload_attempts(submission.id)
        self.assertEqual(len(attempts), 1)
        self.assertFalse(attempts[0]["ok"])
        self.assertEqual(attempts[0]["http_status"], 500)


if __name__ == "__main__":
    unittest.main()
"""任意编号进入（不依赖预生成名单）的测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.research.access import (
    STATUS_INVALID,
    STATUS_OK,
    OpenEntryPolicy,
    login,
    logout,
)
from src.research.codes import hash_entry_code
from src.research.store import ResearchStore

PEPPER = "open-entry-test-pepper"


class OpenEntryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ResearchStore(db_path=Path(self._tmp.name) / "test.db")
        self.study = self.store.create_study("自由编号研究", external_id="open-entry")
        self.policy = OpenEntryPolicy(
            study_id=self.study.id,
            default_group="experiment",
            control_prefix="C",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _login(self, code: str):
        self._token_seq = getattr(self, "_token_seq", 0) + 1
        return login(
            self.store,
            code,
            PEPPER,
            open_entry=self.policy,
            token_factory=lambda: f"tok-open-{self._token_seq}",
        )

    def test_short_number_is_accepted(self) -> None:
        first = self._login("12")
        self.assertEqual(first.status, STATUS_OK)
        assert first.participant is not None
        self.assertEqual(first.participant.participant_code, "12")
        self.assertEqual(first.participant.group_name, "experiment")
        logout(self.store, first.token)

        second = self._login("12")
        self.assertEqual(second.status, STATUS_OK)
        assert second.participant is not None
        self.assertEqual(second.participant.id, first.participant.id)

    def test_control_prefix_is_respected(self) -> None:
        result = self._login("c-007")
        self.assertEqual(result.status, STATUS_OK)
        assert result.participant is not None
        self.assertEqual(result.participant.group_name, "control")

    def test_different_codes_stay_distinct(self) -> None:
        one = self._login("101")
        logout(self.store, one.token)
        two = self._login("102")
        assert one.participant is not None and two.participant is not None
        self.assertNotEqual(one.participant.id, two.participant.id)

    def test_roster_group_wins_over_default(self) -> None:
        batch = self.store.ensure_batch(self.study.id, "名单批次")
        self.store.add_participant(
            self.study.id,
            "C001",
            batch_id=batch.id,
            group_name="control",
            mode="formal",
            entry_hash=hash_entry_code("K7Q2-M9X4", PEPPER),
        )
        result = self._login("k7q2 m9x4")
        self.assertEqual(result.status, STATUS_OK)
        assert result.participant is not None
        self.assertEqual(result.participant.group_name, "control")

    def test_strict_mode_still_rejects_unknown_code(self) -> None:
        result = login(self.store, "K7Q2-M9X4", PEPPER)
        self.assertEqual(result.status, STATUS_INVALID)


if __name__ == "__main__":
    unittest.main()
import tempfile
import unittest
from pathlib import Path

from src.research.analysis import (
    ai_human_agreement,
    between_group_tests,
    collect_phase_scores,
    describe,
    group_descriptives,
    group_gain_tests,
    independent_test,
    paired_gains,
    paired_test,
    run_final_scores,
    score_matrix,
    t_two_sided_p,
)
from src.research.rubrics import TRANSFER_RUBRIC_ID
from src.research.store import ResearchStore

DIMS = ("concept_fluency", "concept_flexibility", "logic_chain", "question_quality")


def _open_store() -> tuple[tempfile.TemporaryDirectory, ResearchStore]:
    tmp = tempfile.TemporaryDirectory()
    store = ResearchStore(db_path=Path(tmp.name) / "research.db")
    return tmp, store


def _study(store: ResearchStore):
    return store.create_study("分析测试", config={"scaffold_source": "mock"})


def _participant(store, study, code: str, group: str):
    return store.add_participant(study.id, code, group_name=group)


def _completed_run(store, study, participant, phase: str):
    task = "apple_browning" if phase == "pretest" else "iron_rusting"
    run = store.start_run(study.id, participant.id, phase, task)
    store.complete_run(run.id)
    return run


def _human_scores(store, run_id: str, values: dict[str, float], *, rater: str = "r1", rater_name: str = "评分员甲"):
    store.save_scores(
        run_id,
        TRANSFER_RUBRIC_ID,
        values,
        rater_type="human",
        rater_id=rater,
        notes=rater_name,
    )


def _ai_scores(store, run_id: str, values: dict[str, float]):
    store.save_scores(
        run_id,
        TRANSFER_RUBRIC_ID,
        values,
        rater_type="ai",
        rater_id="ai",
        notes="AI 独立评分",
    )


class DescribeTest(unittest.TestCase):
    def test_sample_statistics(self):
        stats = describe([1, 2, 3, 4, 5])
        self.assertEqual(stats.n, 5)
        self.assertEqual(stats.mean, 3.0)
        self.assertAlmostEqual(stats.sd, 1.5811, places=4)
        self.assertEqual(stats.minimum, 1.0)
        self.assertEqual(stats.maximum, 5.0)
        self.assertEqual(stats.to_dict()["n"], 5)

    def test_empty(self):
        self.assertEqual(describe([]).n, 0)
        self.assertEqual(describe([]).mean, 0.0)
        self.assertEqual(describe([7]).sd, 0.0)


class PValueTest(unittest.TestCase):
    def test_known_two_sided_p(self):
        # t=2.228, df=10 对应双侧 p≈0.05
        self.assertAlmostEqual(t_two_sided_p(2.228, 10), 0.05, places=3)

    def test_zero_and_extreme(self):
        self.assertEqual(t_two_sided_p(0.0, 10), 1.0)
        self.assertLess(t_two_sided_p(10.0, 10), 1e-5)
        self.assertEqual(t_two_sided_p(2.0, 0), 1.0)


class FinalScoresTest(unittest.TestCase):
    def test_human_mean_and_arbitration_override(self):
        tmp, store = _open_store()
        self.addCleanup(tmp.cleanup)
        study = _study(store)
        participant = _participant(store, study, "S001", "experiment")
        run = _completed_run(store, study, participant, "posttest")
        _human_scores(store, run.id, {"logic_chain": 0}, rater="r1")
        _human_scores(store, run.id, {"logic_chain": 2}, rater="r2", rater_name="评分员乙")
        final = run_final_scores(store, run.id)
        self.assertAlmostEqual(final["logic_chain"], 1.0)

        store.save_arbitration(
            run.id, "logic_chain",
            rater_a="r1", rater_b="r2", final_score=2,
            reason="链路完整", arbiter="arb",
        )
        final = run_final_scores(store, run.id)
        self.assertEqual(final["logic_chain"], 2.0)

    def test_ai_only_does_not_count_as_human_final(self):
        tmp, store = _open_store()
        self.addCleanup(tmp.cleanup)
        study = _study(store)
        participant = _participant(store, study, "S001", "experiment")
        run = _completed_run(store, study, participant, "posttest")
        _ai_scores(store, run.id, {"logic_chain": 2})
        self.assertEqual(run_final_scores(store, run.id), {})


class PhaseCollectionTest(unittest.TestCase):
    def test_collects_only_completed_and_rubric_scored(self):
        tmp, store = _open_store()
        self.addCleanup(tmp.cleanup)
        study = _study(store)
        p1 = _participant(store, study, "S001", "experiment")
        p2 = _participant(store, study, "S002", "control")
        run1 = _completed_run(store, study, p1, "posttest")
        _human_scores(store, run1.id, {"logic_chain": 2})
        store.start_run(study.id, p2.id, "posttest", "iron_rusting")

        data = collect_phase_scores(store, study.id, "posttest")
        self.assertEqual(set(data), {"S001"})
        self.assertEqual(data["S001"]["group"], "experiment")
        self.assertEqual(data["S001"]["scores"], {"logic_chain": 2.0})


class PairedGainTest(unittest.TestCase):
    def _build(self):
        tmp, store = _open_store()
        self.addCleanup(tmp.cleanup)
        study = _study(store)
        rows = [
            ("E01", "experiment", 1, 3),
            ("E02", "experiment", 0, 2),
            ("C01", "control", 1, 1),
        ]
        for code, group, pre, post in rows:
            participant = _participant(store, study, code, group)
            pre_run = _completed_run(store, study, participant, "pretest")
            post_run = _completed_run(store, study, participant, "posttest")
            _human_scores(store, pre_run.id, {"concept_fluency": pre})
            _human_scores(store, post_run.id, {"concept_fluency": post})
        return store, study

    def test_gains_and_tests(self):
        store, study = self._build()
        gains = paired_gains(store, study.id)
        self.assertEqual(gains["E01"]["concept_fluency"], 2.0)
        self.assertEqual(gains["C01"]["concept_fluency"], 0.0)
        self.assertEqual(gains["E01"]["group"], "experiment")

        experiment = [gains["E01"]["concept_fluency"], gains["E02"]["concept_fluency"]]
        self.assertEqual(paired_test(experiment)["mean_diff"], 2.0)

        tests = group_gain_tests(store, study.id, dimensions=("concept_fluency",))
        self.assertEqual(tests["experiment"]["concept_fluency"]["n"], 2)

        between = between_group_tests(store, study.id, "posttest", dimensions=("concept_fluency",))
        self.assertEqual(between["concept_fluency"]["n_a"], 2)
        self.assertEqual(between["concept_fluency"]["n_b"], 1)
        self.assertIsNone(between["concept_fluency"]["p"])

    def test_independent_test_hedges_g_and_p(self):
        a = [3.0, 4.0, 2.0, 5.0]
        b = [1.0, 2.0, 1.0, 2.0]
        result = independent_test(a, b)
        self.assertGreater(result["hedges_g"], 1.0)
        self.assertLess(result["p"], 0.05)
        self.assertAlmostEqual(result["mean_diff"], 2.0)


class DescriptivesAndMatrixTest(unittest.TestCase):
    def test_group_summary_and_matrix(self):
        tmp, store = _open_store()
        self.addCleanup(tmp.cleanup)
        study = _study(store)
        for code, group, score in [("E01", "experiment", 2), ("E02", "experiment", 1), ("C01", "control", 0)]:
            participant = _participant(store, study, code, group)
            run = _completed_run(store, study, participant, "posttest")
            _human_scores(store, run.id, {"logic_chain": score})
            _human_scores(store, run.id, {"logic_chain": score}, rater="r2", rater_name="乙")

        summary = group_descriptives(store, study.id, "posttest", dimensions=("logic_chain",))
        self.assertEqual(summary["experiment"]["logic_chain"]["n"], 2)
        self.assertAlmostEqual(summary["experiment"]["logic_chain"]["mean"], 1.5)
        self.assertEqual(summary["control"]["logic_chain"]["n"], 1)

        rows = score_matrix(store, study.id, "posttest", dimensions=("logic_chain",))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["participant_code"], "C01")


class AgreementTest(unittest.TestCase):
    def test_ai_human_agreement(self):
        tmp, store = _open_store()
        self.addCleanup(tmp.cleanup)
        study = _study(store)
        cases = [("E01", 2, 2), ("E02", 1, 2), ("C01", 0, 1)]
        for code, human, ai in cases:
            participant = _participant(store, study, code, "experiment" if code.startswith("E") else "control")
            run = _completed_run(store, study, participant, "posttest")
            _human_scores(store, run.id, {"logic_chain": human})
            _ai_scores(store, run.id, {"logic_chain": ai})
        report = ai_human_agreement(store, study.id, dimensions=("logic_chain",))
        self.assertEqual(report["logic_chain"]["n"], 3)
        self.assertAlmostEqual(report["logic_chain"]["mean_diff"], 2 / 3, places=3)
        self.assertAlmostEqual(report["logic_chain"]["within_one"], 1.0)
        self.assertIsNotNone(report["logic_chain"]["pearson_r"])


if __name__ == "__main__":
    unittest.main()

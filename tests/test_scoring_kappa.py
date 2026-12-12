"""双评分一致性统计工具（src/scoring/kappa.py）的单元测试。

覆盖 Cohen's kappa、加权 kappa、ICC(2,1)、指标分派、分级解释与分歧筛选。
测试全部使用手算的确定性数值，不依赖随机数，也不需要网络。
"""

import sys
import unittest
from pathlib import Path

# 允许直接运行 `python -m unittest tests.test_scoring_kappa` 或单独执行本文件。
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.scoring.kappa import (  # noqa: E402  (需先设置 sys.path)
    ICCResult,
    KappaResult,
    agreement_summary,
    cohen_kappa,
    disagreement_pairs,
    icc_2_1,
    interpret_kappa,
    weighted_cohen_kappa,
)


class CohenKappaTest(unittest.TestCase):
    """无序类别 kappa 的计算与边界。"""

    def test_perfect_agreement_gives_one(self) -> None:
        result = cohen_kappa([(0, 0), (1, 1), (2, 2), (0, 0)])
        self.assertIsInstance(result, KappaResult)
        self.assertAlmostEqual(result.kappa, 1.0, places=12)
        self.assertAlmostEqual(result.observed_agreement, 1.0, places=12)
        self.assertEqual(result.n, 4)
        self.assertEqual(result.method, "unweighted")
        self.assertEqual(result.categories, (0, 1, 2))
        self.assertIsNone(result.warning)

    def test_known_example_matches_hand_computed_kappa(self) -> None:
        # 输入：[(0,0), (1,1), (2,2), (0,1), (1,2)]，类别 {0,1,2}，n = 5。
        # 列联表 O（行=甲，列=乙）：
        #       乙0  乙1  乙2 | 行边际
        #  甲0   1    1    0 |   2
        #  甲1   0    1    1 |   2
        #  甲2   0    0    1 |   1
        # 列边际 1    2    2 |   5
        # Po = 对角线之和 / n = 3 / 5 = 0.6
        # Pe = (2*1 + 2*2 + 1*2) / 5^2 = 8 / 25 = 0.32
        # kappa = (0.6 - 0.32) / (1 - 0.32) = 0.28 / 0.68
        pairs = [(0, 0), (1, 1), (2, 2), (0, 1), (1, 2)]
        result = cohen_kappa(pairs)
        self.assertAlmostEqual(result.observed_agreement, 3 / 5, places=12)
        self.assertAlmostEqual(result.expected_agreement, 8 / 25, places=12)
        self.assertAlmostEqual(result.kappa, 0.28 / 0.68, places=12)
        self.assertIsNone(result.warning)

    def test_explicit_categories_keep_their_order(self) -> None:
        # 类别顺序只影响 categories 元组，不改变无序 kappa 的数值。
        pairs = [(0, 0), (1, 1)]
        result = cohen_kappa(pairs, categories=[1, 0])
        self.assertEqual(result.categories, (1, 0))
        self.assertAlmostEqual(result.kappa, 1.0, places=12)

    def test_systematic_disagreement_gives_negative_kappa(self) -> None:
        # 完全反向：(0,1)、(1,0) 各一例。Po = 0，Pe = 0.5，
        # kappa = (0 - 0.5) / (1 - 0.5) = -1。
        result = cohen_kappa([(0, 1), (1, 0)])
        self.assertAlmostEqual(result.observed_agreement, 0.0, places=12)
        self.assertAlmostEqual(result.expected_agreement, 0.5, places=12)
        self.assertAlmostEqual(result.kappa, -1.0, places=12)

    def test_empty_pairs_returns_none_with_warning(self) -> None:
        result = cohen_kappa([])
        self.assertIsNone(result.kappa)
        self.assertIsNone(result.observed_agreement)
        self.assertIsNone(result.expected_agreement)
        self.assertEqual(result.n, 0)
        self.assertEqual(result.categories, ())
        self.assertEqual(result.warning, "no_pairs")

    def test_single_category_returns_none_with_warning(self) -> None:
        # 只有类别 1：Po = Pe = 1，分母为 0，无法计算 kappa。
        result = cohen_kappa([(1, 1), (1, 1)])
        self.assertIsNone(result.kappa)
        self.assertAlmostEqual(result.observed_agreement, 1.0, places=12)
        self.assertAlmostEqual(result.expected_agreement, 1.0, places=12)
        self.assertEqual(result.warning, "single_category")

    def test_single_category_detected_with_explicit_categories(self) -> None:
        # 显式给出两个类别，但数据全部落在类别 1，Pe 仍为 1。
        result = cohen_kappa([(1, 1)], categories=[0, 1])
        self.assertIsNone(result.kappa)
        self.assertEqual(result.warning, "single_category")

    def test_unknown_category_raises(self) -> None:
        with self.assertRaises(ValueError):
            cohen_kappa([(0, 0), (0, 3)], categories=[0, 1, 2])

    def test_malformed_pair_raises(self) -> None:
        with self.assertRaises(ValueError):
            cohen_kappa([(0, 0, 0)])  # type: ignore[list-item]


class WeightedKappaTest(unittest.TestCase):
    """线性/二次加权 kappa 的数值与边界。"""

    def test_quadratic_weights_match_hand_computation(self) -> None:
        # 输入：[(0,0), (0,0), (1,2), (2,1)]，类别 [0,1,2]，n = 4，K = 3。
        # 列联表 O：
        #       乙0  乙1  乙2 | 行边际
        #  甲0   2    0    0 |   2
        #  甲1   0    0    1 |   1
        #  甲2   0    1    0 |   1
        # 列边际 2    1    1 |   4
        # 二次权重 w_ij = 1 - ((i-j)/2)^2：
        #   w = [[1, 0.75, 0], [0.75, 1, 0.75], [0, 0.75, 1]]
        # Po_w = (1*2 + 0.75*1 + 0.75*1) / 4 = 3.5 / 4 = 0.875
        # E_ij = 行边际*列边际/n：
        #   E = [[1, 0.5, 0.5], [0.5, 0.25, 0.25], [0.5, 0.25, 0.25]]
        # Pe_w = (1*1 + 0.75*0.5 + 0.75*0.5 + 1*0.25
        #         + 0.75*0.25 + 0.75*0.25 + 1*0.25) / 4
        #      = 2.625 / 4 = 0.65625
        # kappa_w = (0.875 - 0.65625) / (1 - 0.65625) = 0.21875 / 0.34375
        pairs = [(0, 0), (0, 0), (1, 2), (2, 1)]
        result = weighted_cohen_kappa(pairs, [0, 1, 2], weights="quadratic")
        self.assertAlmostEqual(result.observed_agreement, 0.875, places=12)
        self.assertAlmostEqual(result.expected_agreement, 0.65625, places=12)
        self.assertAlmostEqual(result.kappa, 0.21875 / 0.34375, places=12)
        self.assertEqual(result.method, "quadratic")
        self.assertEqual(result.categories, (0, 1, 2))
        self.assertIsNone(result.warning)

    def test_linear_weights_match_hand_computation(self) -> None:
        # 同一批数据，线性权重 w_ij = 1 - |i-j|/2：
        #   w = [[1, 0.5, 0], [0.5, 1, 0.5], [0, 0.5, 1]]
        # Po_w = (1*2 + 0.5*1 + 0.5*1) / 4 = 3 / 4 = 0.75
        # Pe_w = (1*1 + 0.5*0.5 + 0.5*0.5 + 1*0.25
        #         + 0.5*0.25 + 0.5*0.25 + 1*0.25) / 4
        #      = 2.25 / 4 = 0.5625
        # kappa_w = (0.75 - 0.5625) / (1 - 0.5625) = 0.1875 / 0.4375
        pairs = [(0, 0), (0, 0), (1, 2), (2, 1)]
        result = weighted_cohen_kappa(pairs, [0, 1, 2], weights="linear")
        self.assertAlmostEqual(result.observed_agreement, 0.75, places=12)
        self.assertAlmostEqual(result.expected_agreement, 0.5625, places=12)
        self.assertAlmostEqual(result.kappa, 0.1875 / 0.4375, places=12)
        self.assertEqual(result.method, "linear")

    def test_quadratic_is_more_lenient_than_linear(self) -> None:
        # 二次权重对“差一级”的惩罚小于线性权重，故 kappa 更大。
        pairs = [(0, 0), (0, 0), (1, 2), (2, 1)]
        quadratic = weighted_cohen_kappa(pairs, [0, 1, 2], weights="quadratic")
        linear = weighted_cohen_kappa(pairs, [0, 1, 2], weights="linear")
        self.assertGreater(quadratic.kappa, linear.kappa)  # type: ignore[arg-type]

    def test_perfect_agreement_gives_one(self) -> None:
        result = weighted_cohen_kappa([(0, 0), (1, 1), (2, 2)], [0, 1, 2])
        self.assertAlmostEqual(result.kappa, 1.0, places=12)

    def test_single_category_returns_none_with_warning(self) -> None:
        result = weighted_cohen_kappa([(2, 2), (2, 2)], [2])
        self.assertIsNone(result.kappa)
        self.assertEqual(result.warning, "single_category")

    def test_empty_pairs_returns_none_with_warning(self) -> None:
        result = weighted_cohen_kappa([], [0, 1, 2])
        self.assertIsNone(result.kappa)
        self.assertEqual(result.n, 0)
        self.assertEqual(result.categories, (0, 1, 2))
        self.assertEqual(result.warning, "no_pairs")

    def test_all_ratings_in_one_category_returns_warning(self) -> None:
        # 显式 K = 3，但数据全在类别 1：Pe_w = 1，分母为 0。
        result = weighted_cohen_kappa([(1, 1), (1, 1)], [0, 1, 2])
        self.assertIsNone(result.kappa)
        self.assertEqual(result.warning, "all_raters_identical")

    def test_invalid_weights_raises(self) -> None:
        for bad in ("cubic", "QUADRATIC", ""):
            with self.assertRaises(ValueError):
                weighted_cohen_kappa([(0, 0)], [0, 1], weights=bad)

    def test_unknown_category_raises(self) -> None:
        with self.assertRaises(ValueError):
            weighted_cohen_kappa([(0, 0), (0, 5)], [0, 1, 2])


class ICC21Test(unittest.TestCase):
    """ICC(2,1) 的数值与边界。"""

    def test_perfect_agreement_gives_one(self) -> None:
        ratings = [(1.0, 1.0), (2.0, 2.0), (3.0, 3.0), (4.0, 4.0)]
        result = icc_2_1(ratings)
        self.assertIsInstance(result, ICCResult)
        self.assertAlmostEqual(result.icc, 1.0, places=12)
        self.assertEqual(result.n, 4)
        self.assertEqual(result.k, 2)
        self.assertEqual(result.method, "ICC(2,1)")
        self.assertIsNone(result.warning)

    def test_known_example_with_zero_error(self) -> None:
        # ratings = [(1,2), (3,4), (5,6)]，n = 3，k = 2
        # grand = 21/6 = 3.5；受试者均值 1.5 / 3.5 / 5.5；评分者均值 3 / 4
        # SST = 17.5
        # SSB = 2 * [(1.5-3.5)^2 + 0 + (5.5-3.5)^2] = 16
        # SSC = 3 * [(3-3.5)^2 + (4-3.5)^2] = 1.5
        # SSE = 17.5 - 16 - 1.5 = 0
        # MSB = 16/2 = 8，MSC = 1.5/1 = 1.5，MSE = 0/2 = 0
        # ICC = (8 - 0) / (8 + 1*0 + 2*(1.5-0)/3) = 8 / 9
        result = icc_2_1([(1.0, 2.0), (3.0, 4.0), (5.0, 6.0)])
        self.assertAlmostEqual(result.icc, 8 / 9, places=12)
        self.assertEqual(result.n, 3)
        self.assertIsNone(result.warning)

    def test_known_example_with_nonzero_error(self) -> None:
        # ratings = [(1,2), (2,2), (3,5)]，n = 3，k = 2
        # grand = 15/6 = 2.5；受试者均值 1.5 / 2.0 / 4.0；评分者均值 2 / 3
        # SST = 9.5
        # SSB = 2 * [(1.5-2.5)^2 + (2-2.5)^2 + (4-2.5)^2] = 7
        # SSC = 3 * [(2-2.5)^2 + (3-2.5)^2] = 1.5
        # SSE = 9.5 - 7 - 1.5 = 1
        # MSB = 3.5，MSC = 1.5，MSE = 1/2 = 0.5
        # ICC = (3.5 - 0.5) / (3.5 + 0.5 + 2*(1.5-0.5)/3) = 3 / (14/3)
        result = icc_2_1([(1.0, 2.0), (2.0, 2.0), (3.0, 5.0)])
        self.assertAlmostEqual(result.icc, 9 / 14, places=12)

    def test_empty_ratings_returns_no_pairs(self) -> None:
        result = icc_2_1([])
        self.assertIsNone(result.icc)
        self.assertEqual(result.n, 0)
        self.assertEqual(result.k, 2)
        self.assertEqual(result.warning, "no_pairs")

    def test_single_subject_returns_warning(self) -> None:
        result = icc_2_1([(1.0, 5.0)])
        self.assertIsNone(result.icc)
        self.assertEqual(result.n, 1)
        self.assertEqual(result.warning, "too_few_subjects")

    def test_identical_ratings_return_warning(self) -> None:
        result = icc_2_1([(3.0, 3.0), (3.0, 3.0)])
        self.assertIsNone(result.icc)
        self.assertEqual(result.warning, "all_raters_identical")

    def test_malformed_rating_raises(self) -> None:
        with self.assertRaises(ValueError):
            icc_2_1([(1.0, 2.0, 3.0)])  # type: ignore[list-item]


class AgreementSummaryTest(unittest.TestCase):
    """按数据类型分派指标。"""

    def test_nominal_uses_cohen_kappa(self) -> None:
        result = agreement_summary([(0, 0), (1, 1)], kind="nominal")
        self.assertIsInstance(result, KappaResult)
        self.assertEqual(result.method, "unweighted")
        self.assertEqual(result.categories, (0, 1))

    def test_ordinal_kappa_uses_weighted_kappa(self) -> None:
        pairs = [(0, 0), (0, 0), (1, 2), (2, 1)]
        result = agreement_summary(pairs, kind="ordinal_kappa")
        self.assertIsInstance(result, KappaResult)
        self.assertEqual(result.method, "quadratic")
        self.assertAlmostEqual(result.kappa, 0.21875 / 0.34375, places=12)

    def test_ordinal_kappa_accepts_explicit_categories(self) -> None:
        result = agreement_summary(
            [(0, 0), (1, 1)], kind="ordinal_kappa", categories=[2, 1, 0]
        )
        self.assertEqual(result.categories, (2, 1, 0))

    def test_continuous_kinds_use_icc(self) -> None:
        ratings = [(1.0, 2.0), (3.0, 4.0), (5.0, 6.0)]
        for kind in ("ordinal", "count", "interval"):
            with self.subTest(kind=kind):
                result = agreement_summary(ratings, kind=kind)
                self.assertIsInstance(result, ICCResult)
                self.assertEqual(result.method, "ICC(2,1)")
                self.assertEqual(result.k, 2)

    def test_invalid_kind_raises(self) -> None:
        for bad in ("continuous", "NOMINAL", ""):
            with self.assertRaises(ValueError):
                agreement_summary([(0, 0)], kind=bad)

    def test_result_type_can_be_distinguished(self) -> None:
        kappa_result = agreement_summary([(0, 0), (0, 1)], kind="nominal")
        icc_result = agreement_summary([(1.0, 1.0), (2.0, 2.0)], kind="interval")
        self.assertTrue(hasattr(kappa_result, "kappa"))
        self.assertFalse(hasattr(icc_result, "kappa"))
        self.assertTrue(hasattr(icc_result, "icc"))


class InterpretKappaTest(unittest.TestCase):
    """Landis & Koch 分级边界。"""

    def test_boundaries(self) -> None:
        cases = {
            None: "无法计算",
            -0.01: "差",
            0.0: "极低",
            0.20: "极低",
            0.21: "一般",
            0.40: "一般",
            0.41: "中等",
            0.60: "中等",
            0.61: "较强",
            0.80: "较强",
            0.81: "很强",
            1.0: "很强",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(interpret_kappa(value), expected)

    def test_known_example_value_level(self) -> None:
        # 手算例子 kappa ≈ 0.4118，应落在“中等”档。
        result = cohen_kappa([(0, 0), (1, 1), (2, 2), (0, 1), (1, 2)])
        self.assertEqual(interpret_kappa(result.kappa), "中等")


class DisagreementPairsTest(unittest.TestCase):
    """分歧筛选的过滤与顺序。"""

    def test_filters_and_keeps_input_order(self) -> None:
        pairs = [(0, 0), (0, 1), (0, 2), (1, 3), (3, 1), (2, 1)]
        self.assertEqual(
            disagreement_pairs(pairs),
            [(0, 2, 2), (1, 3, 2), (3, 1, 2)],
        )

    def test_min_diff_one_includes_adjacent_differences(self) -> None:
        pairs = [(0, 0), (0, 1), (0, 2)]
        self.assertEqual(
            disagreement_pairs(pairs, min_diff=1),
            [(0, 1, 1), (0, 2, 2)],
        )

    def test_empty_input(self) -> None:
        self.assertEqual(disagreement_pairs([]), [])

    def test_invalid_min_diff_raises(self) -> None:
        for bad in (0, -1, -5):
            with self.subTest(min_diff=bad):
                with self.assertRaises(ValueError):
                    disagreement_pairs([(0, 1)], min_diff=bad)


class ResultDataclassTest(unittest.TestCase):
    """结果对象是不可变 dataclass。"""

    def test_result_is_frozen(self) -> None:
        result = cohen_kappa([(0, 0), (1, 1)])
        with self.assertRaises(Exception):
            result.kappa = 0.0  # type: ignore[misc]

    def test_default_warning_is_none(self) -> None:
        result = KappaResult(
            kappa=0.5,
            observed_agreement=0.7,
            expected_agreement=0.4,
            n=2,
            method="unweighted",
            categories=(0, 1),
        )
        self.assertIsNone(result.warning)
        icc_result = ICCResult(icc=0.5, n=3, k=2, method="ICC(2,1)")
        self.assertIsNone(icc_result.warning)


if __name__ == "__main__":
    unittest.main()
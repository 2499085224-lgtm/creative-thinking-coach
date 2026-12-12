"""科研双评分一致性统计工具（纯标准库实现）。

本模块为“两名评分者给出同一批对象分数”这一典型研究场景提供三类一致性
指标，全部只依赖 Python 标准库，不引入 numpy/scipy/pandas，便于在离线
环境和 Streamlit Cloud 等受限部署中运行：

- :func:`cohen_kappa`：无序类别一致性（Cohen's kappa，Cohen 1960）；
- :func:`weighted_cohen_kappa`：有序类别一致性（加权 kappa，线性/二次权重，
  Fleiss, Cohen & Everitt 1969）；
- :func:`icc_2_1`：Shrout & Fleiss (1979) 的 ICC(2,1)（two-way random
  effects、absolute agreement、single rater），用于连续或近似连续的两人评分。

另提供 :func:`agreement_summary`（按数据类型分派指标）、
:func:`interpret_kappa`（Landis & Koch 分级）与
:func:`disagreement_pairs`（挑出分歧明显的评分对）。

约定：
- 评分对统一写成 ``(评分者甲, 评分者乙)``，按输入顺序参与统计；
- 无法计算时返回 ``kappa``/``icc`` 为 ``None`` 并给出 ``warning``，
  不抛异常（只有“输入本身非法”才抛 ``ValueError``）；
- 所有结果都是 frozen dataclass，便于记录到研究日志。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

__all__ = [
    "KappaResult",
    "ICCResult",
    "cohen_kappa",
    "weighted_cohen_kappa",
    "icc_2_1",
    "agreement_summary",
    "interpret_kappa",
    "disagreement_pairs",
]

# 判定分母是否为零的容差：浮点累加可能把 1-Pe 也算成 1e-16 量级。
_EPS = 1e-12

# agreement_summary 中走 ICC(2,1) 的类型。
_ICC_KINDS = ("ordinal", "count", "interval")

_KIND_MESSAGE = (
    "不支持的 kind：{kind!r}；"
    "可用取值为 'nominal'、'ordinal_kappa'、'ordinal'、'count'、'interval'"
)


@dataclass(frozen=True)
class KappaResult:
    """kappa 类指标的计算结果。

    Attributes:
        kappa: kappa 系数；无法计算时为 ``None``。
        observed_agreement: 观察一致度 Po（加权 kappa 下为 Po_w）。
        expected_agreement: 期望一致度 Pe（加权 kappa 下为 Pe_w）。
        n: 参与计算的评分对数量。
        method: ``"unweighted"`` / ``"quadratic"`` / ``"linear"``。
        categories: 参与统计的类别顺序。
        warning: 退化情形的说明，例如 ``"no_pairs"`` / ``"single_category"`` /
            ``"all_raters_identical"``；正常时为 ``None``。
    """

    kappa: float | None
    observed_agreement: float | None
    expected_agreement: float | None
    n: int
    method: str
    categories: tuple[int, ...]
    warning: str | None = None


@dataclass(frozen=True)
class ICCResult:
    """ICC(2,1) 的计算结果。

    Attributes:
        icc: 组内相关系数；无法计算时为 ``None``。
        n: 受试者（被评对象）数量。
        k: 评分者数量，本实现恒为 2。
        method: 固定为 ``"ICC(2,1)"``。
        warning: 退化情形的说明，例如 ``"no_pairs"`` /
            ``"too_few_subjects"`` / ``"all_raters_identical"`` /
            ``"degenerate_denominator"``；正常时为 ``None``。
    """

    icc: float | None
    n: int
    k: int
    method: str
    warning: str | None = None


def _as_pair(pair: object) -> tuple[object, object]:
    """把单个输入项校验并拆成二元组。

    Args:
        pair: 期望长度为 2 的可迭代对象。

    Returns:
        两个评分值组成的元组。

    Raises:
        ValueError: 输入项不是恰好两个值时。
    """
    try:
        first, second = pair  # type: ignore[misc]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"每个评分对必须恰好包含两个值，实际收到：{pair!r}") from exc
    return first, second


def _infer_categories(pairs: Sequence[tuple[int, int]]) -> list[int]:
    """按升序推断评分对中出现过的类别。"""
    return sorted({value for pair in pairs for value in pair})


def _normalise_categories(
    pairs: Sequence[tuple[int, int]],
    categories: Sequence[int] | None,
) -> list[int]:
    """确定类别顺序：显式传入时去重保序，否则从数据中升序推断。"""
    if categories is None:
        return _infer_categories(pairs)
    ordered: list[int] = []
    for category in categories:
        if category not in ordered:
            ordered.append(category)
    return ordered


def _build_contingency(
    pairs: Sequence[tuple[int, int]],
    categories: Sequence[int],
) -> tuple[list[list[int]], list[int], list[int]]:
    """构造 K×K 列联表 O 及行、列边际和。

    Args:
        pairs: 评分对序列。
        categories: 类别顺序，决定列联表行列下标。

    Returns:
        ``(matrix, row_totals, col_totals)``。

    Raises:
        ValueError: 评分对长度不为 2，或出现不在 ``categories`` 中的值。
    """
    index = {category: position for position, category in enumerate(categories)}
    size = len(categories)
    matrix = [[0] * size for _ in range(size)]
    row_totals = [0] * size
    col_totals = [0] * size
    for pair in pairs:
        first, second = _as_pair(pair)
        try:
            row = index[first]  # type: ignore[index]
            column = index[second]  # type: ignore[index]
        except KeyError as exc:
            raise ValueError(
                f"评分值 {exc.args[0]!r} 不在允许的类别 {tuple(categories)!r} 中"
            ) from None
        matrix[row][column] += 1
        row_totals[row] += 1
        col_totals[column] += 1
    return matrix, row_totals, col_totals


def cohen_kappa(
    pairs: Sequence[tuple[int, int]],
    categories: Sequence[int] | None = None,
) -> KappaResult:
    """计算无序类别的 Cohen's kappa。

    公式：``kappa = (Po - Pe) / (1 - Pe)``，其中

    - ``Po`` 为列联表对角线元素之和除以 n（观察一致度）；
    - ``Pe`` 为 ``sum(行边际 * 列边际) / n^2``（随机期望一致度）。

    Args:
        pairs: ``(评分者甲, 评分者乙)`` 序列；顺序不影响结果。
        categories: 类别顺序；为 ``None`` 时取数据中出现过的类别升序排列。

    Returns:
        :class:`KappaResult`。空输入返回 ``warning="no_pairs"``；只有单一
        类别（或数据实际只落在一个类别上）时 ``Pe == 1``，除零不可计算，
        返回 ``warning="single_category"`` 但仍给出 ``observed_agreement``。

    Raises:
        ValueError: 评分对长度不为 2，或出现不在 ``categories`` 中的值。
    """
    ordered = _normalise_categories(pairs, categories)
    n = len(pairs)
    if n == 0:
        return KappaResult(
            kappa=None,
            observed_agreement=None,
            expected_agreement=None,
            n=0,
            method="unweighted",
            categories=tuple(ordered),
            warning="no_pairs",
        )

    matrix, row_totals, col_totals = _build_contingency(pairs, ordered)
    observed = sum(matrix[i][i] for i in range(len(ordered))) / n
    expected = sum(
        row_totals[i] * col_totals[i] for i in range(len(ordered))
    ) / (n * n)
    one_minus_expected = 1.0 - expected
    if one_minus_expected <= _EPS:
        return KappaResult(
            kappa=None,
            observed_agreement=observed,
            expected_agreement=expected,
            n=n,
            method="unweighted",
            categories=tuple(ordered),
            warning="single_category",
        )
    return KappaResult(
        kappa=(observed - expected) / one_minus_expected,
        observed_agreement=observed,
        expected_agreement=expected,
        n=n,
        method="unweighted",
        categories=tuple(ordered),
        warning=None,
    )


def _weight_matrix(size: int, weights: str) -> list[list[float]]:
    """构造 K×K 权重矩阵。

    ``quadratic``：``w_ij = 1 - ((i-j)/(K-1))**2``；
    ``linear``：``w_ij = 1 - abs(i-j)/(K-1)``。K 为类别数。
    """
    if size <= 1:
        return [[1.0]]
    span = size - 1
    matrix: list[list[float]] = []
    for i in range(size):
        row: list[float] = []
        for j in range(size):
            distance = abs(i - j) / span
            if weights == "quadratic":
                row.append(1.0 - distance * distance)
            else:
                row.append(1.0 - distance)
        matrix.append(row)
    return matrix


def weighted_cohen_kappa(
    pairs: Sequence[tuple[int, int]],
    categories: Sequence[int],
    weights: str = "quadratic",
) -> KappaResult:
    """计算有序类别的加权 Cohen's kappa。

    公式：``Po_w = sum(w_ij * O_ij) / n``，
    ``Pe_w = sum(w_ij * E_ij) / n``（``E_ij = 行边际_i * 列边际_j / n``），
    ``kappa_w = (Po_w - Pe_w) / (1 - Pe_w)``。权重按类别在 ``categories``
    中的位置（0 起）计算，因此 ``categories`` 必须按“弱到强”的有序顺序给出。

    Args:
        pairs: ``(评分者甲, 评分者乙)`` 序列。
        categories: 有序类别序列，决定权重距离。
        weights: ``"linear"`` 或 ``"quadratic"``。

    Returns:
        :class:`KappaResult`，``method`` 与 ``weights`` 同名。空输入返回
        ``warning="no_pairs"``；类别数为 1 返回 ``warning="single_category"``；
        数据实际只落在一个类别上（``Pe_w == 1``）时返回
        ``warning="all_raters_identical"``。

    Raises:
        ValueError: ``weights`` 非法、评分对长度不为 2，或出现不在
            ``categories`` 中的值。
    """
    if weights not in ("linear", "quadratic"):
        raise ValueError(
            f"不支持的权重类型：{weights!r}；只接受 'linear' 或 'quadratic'"
        )

    ordered = _normalise_categories(pairs, categories)
    n = len(pairs)
    if n == 0:
        return KappaResult(
            kappa=None,
            observed_agreement=None,
            expected_agreement=None,
            n=0,
            method=weights,
            categories=tuple(ordered),
            warning="no_pairs",
        )

    if len(ordered) == 1:
        # 单一类别时所有 w_ij = 1，Po_w = Pe_w = 1，分母为 0。
        return KappaResult(
            kappa=None,
            observed_agreement=1.0,
            expected_agreement=1.0,
            n=n,
            method=weights,
            categories=tuple(ordered),
            warning="single_category",
        )

    matrix, row_totals, col_totals = _build_contingency(pairs, ordered)
    weights_matrix = _weight_matrix(len(ordered), weights)
    observed = 0.0
    expected = 0.0
    for i in range(len(ordered)):
        for j in range(len(ordered)):
            weight = weights_matrix[i][j]
            observed += weight * matrix[i][j]
            expected += weight * row_totals[i] * col_totals[j] / n
    observed /= n
    expected /= n
    one_minus_expected = 1.0 - expected
    if one_minus_expected <= _EPS:
        return KappaResult(
            kappa=None,
            observed_agreement=observed,
            expected_agreement=expected,
            n=n,
            method=weights,
            categories=tuple(ordered),
            warning="all_raters_identical",
        )
    return KappaResult(
        kappa=(observed - expected) / one_minus_expected,
        observed_agreement=observed,
        expected_agreement=expected,
        n=n,
        method=weights,
        categories=tuple(ordered),
        warning=None,
    )


def icc_2_1(ratings: Sequence[tuple[float, float]]) -> ICCResult:
    """计算 Shrout & Fleiss ICC(2,1)。

    模型为 two-way random effects、absolute agreement、single rater：同一批
    受试者由同一批评分者评分，结论可推广到评分者总体，且关心单个评分者的
    绝对一致性（而非仅相关）。

    记 n 为受试者数、k = 2 为评分者数、grand 为总均值，
    ``MSB``/``MSC``/``MSE`` 分别为受试者、评分者与误差均方：

    ```
    SST = sum((x - grand)^2)
    SSB = k * sum((受试者均值 - grand)^2)
    SSC = n * sum((评分者均值 - grand)^2)
    SSE = SST - SSB - SSC
    MSB = SSB/(n-1), MSC = SSC/(k-1), MSE = SSE/((n-1)*(k-1))
    ICC = (MSB - MSE) / (MSB + (k-1)*MSE + k*(MSC - MSE)/n)
    ```

    Args:
        ratings: ``(评分者甲, 评分者乙)`` 评分序列，每项恰好两个数值。

    Returns:
        :class:`ICCResult`。``ratings`` 为空返回 ``warning="no_pairs"``；
        ``n < 2`` 时自由度不足返回 ``warning="too_few_subjects"``；所有评分
        完全相同时方差为 0 返回 ``warning="all_raters_identical"``；分母为 0
        返回 ``warning="degenerate_denominator"``。

    Raises:
        ValueError: 某个评分不是恰好两个值时。
    """
    n = len(ratings)
    k = 2
    if n == 0:
        return ICCResult(icc=None, n=0, k=k, method="ICC(2,1)", warning="no_pairs")

    # 先校验输入形状，避免 n < 2 的早退掩盖真正的输入错误。
    rows = [_as_pair(item) for item in ratings]
    cells = [(float(first), float(second)) for first, second in rows]
    if n < 2:
        return ICCResult(
            icc=None, n=n, k=k, method="ICC(2,1)", warning="too_few_subjects"
        )

    flat = [value for row in cells for value in row]
    grand = sum(flat) / (n * k)
    subject_means = [(first + second) / k for first, second in cells]
    rater_means = [
        sum(row[0] for row in cells) / n,
        sum(row[1] for row in cells) / n,
    ]

    sst = sum((value - grand) ** 2 for value in flat)
    if sst <= _EPS:
        return ICCResult(
            icc=None, n=n, k=k, method="ICC(2,1)", warning="all_raters_identical"
        )
    ssb = k * sum((mean - grand) ** 2 for mean in subject_means)
    ssc = n * sum((mean - grand) ** 2 for mean in rater_means)
    # 浮点相减可能出现 -1e-16 量级的“负误差平方和”，按 0 处理。
    sse = max(0.0, sst - ssb - ssc)

    msb = ssb / (n - 1)
    msc = ssc / (k - 1)
    mse = sse / ((n - 1) * (k - 1))
    denominator = msb + (k - 1) * mse + k * (msc - mse) / n
    if abs(denominator) <= _EPS:
        return ICCResult(
            icc=None, n=n, k=k, method="ICC(2,1)", warning="degenerate_denominator"
        )
    return ICCResult(
        icc=(msb - mse) / denominator, n=n, k=k, method="ICC(2,1)", warning=None
    )


def agreement_summary(
    pairs: Sequence[tuple[int, int]],
    *,
    kind: str,
    categories: Sequence[int] | None = None,
) -> KappaResult | ICCResult:
    """按数据类型选择合适的一致性指标。

    - ``"nominal"``：无序类别 → :func:`cohen_kappa`；
    - ``"ordinal_kappa"``：有序等级 → :func:`weighted_cohen_kappa`（二次权重）；
    - ``"ordinal"`` / ``"count"`` / ``"interval"``：连续或近似连续的两人评分
      → :func:`icc_2_1`。

    Args:
        pairs: 两名评分者的评分对。
        kind: 数据类型，见上。
        categories: 类别顺序，仅对 kappa 类指标有效；``None`` 时自动推断。

    Returns:
        :class:`KappaResult` 或 :class:`ICCResult`，调用方可用
        ``isinstance``/``hasattr`` 或 ``method`` 字段区分。

    Raises:
        ValueError: ``kind`` 不在支持范围内，或底层指标发现非法输入。
    """
    if kind == "nominal":
        return cohen_kappa(pairs, categories)
    if kind == "ordinal_kappa":
        ordered = (
            _infer_categories(pairs) if categories is None else categories
        )
        return weighted_cohen_kappa(pairs, ordered, weights="quadratic")
    if kind in _ICC_KINDS:
        return icc_2_1(pairs)
    raise ValueError(_KIND_MESSAGE.format(kind=kind))


def interpret_kappa(value: float | None) -> str:
    """按 Landis & Koch (1977) 分级解释 kappa 系数。

    分档（阈值取左闭右开，实际实现为 ``<=`` 比较）：
    ``< 0`` 差、``0 ~ 0.20`` 极低、``0.21 ~ 0.40`` 一般、
    ``0.41 ~ 0.60`` 中等、``0.61 ~ 0.80`` 较强、``0.81 ~ 1.00`` 很强。

    Args:
        value: kappa 系数；``None`` 表示无法计算。

    Returns:
        中文分级名称；``None`` 返回 ``"无法计算"``。
    """
    if value is None:
        return "无法计算"
    if value < 0.0:
        return "差"
    if value <= 0.20:
        return "极低"
    if value <= 0.40:
        return "一般"
    if value <= 0.60:
        return "中等"
    if value <= 0.80:
        return "较强"
    return "很强"


def disagreement_pairs(
    pairs: Sequence[tuple[int, int]],
    min_diff: int = 2,
) -> list[tuple[int, int, int]]:
    """挑出两名评分者分歧达到阈值的评分对。

    用于人工复核：把差异过大的样本筛出来，而不是只报告一个总体 kappa。

    Args:
        pairs: ``(评分者甲, 评分者乙)`` 序列。
        min_diff: 触发分歧的最小绝对差（含），必须 >= 1。

    Returns:
        按输入顺序排列的 ``(甲, 乙, |甲 - 乙|)`` 列表。

    Raises:
        ValueError: ``min_diff < 1``，或某个评分对长度不为 2。
    """
    if min_diff < 1:
        raise ValueError(f"min_diff 必须 >= 1，实际收到：{min_diff!r}")
    result: list[tuple[int, int, int]] = []
    for pair in pairs:
        first, second = _as_pair(pair)
        diff = abs(first - second)  # type: ignore[operator]
        if diff >= min_diff:
            result.append((first, second, diff))  # type: ignore[arg-type]
    return result

"""无AI的新情境迁移任务：情境加载与本地输入校验。

本模块不包含任何生成式AI调用、提示生成、自动评价或答案改写。
"""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from src.convergent_training import validate_logic_chain_input
from src.divergent_training import validate_student_answer
from src.question_training import validate_question_input


PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRANSFER_SCENARIO_PATH = (
    PROJECT_ROOT / "materials" / "scenarios" / "transfer_candidate.json"
)
_LOGIC_CHAIN_EXAMPLE_FORMAT = "条件A → 过程B → 变化C → 结果D"
_ALLOWED_STATUSES = frozenset({"pretest_candidate", "draft"})
_FORBIDDEN_ANSWER_FIELDS = frozenset(
    {
        "answer",
        "reference_answer",
        "teacher_answer",
        "hidden_chain",
        "reference_logic_chain",
        "correct_answer",
    }
)


class TransferScenarioLoadError(Exception):
    """迁移情境文件缺失或不符合候选材料要求。"""


@dataclass(frozen=True)
class TransferScenario:
    id: str
    title: str
    grade: str
    status: str
    expert_review_status: str
    phenomenon: str
    concept_task: str
    logic_chain_task: str
    logic_chain_instruction: str
    logic_chain_example_format: str
    minimum_steps: int
    maximum_steps: int
    question_task: str
    question_requirements: tuple[str, ...]
    question_instruction: str
    estimated_minutes: int
    notes: str


def _required_text(data: dict[str, Any], field_name: str) -> str:
    value = data.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise TransferScenarioLoadError(
            f"迁移情境中的“{field_name}”字段缺失或格式不正确。"
        )
    return value.strip()


def _required_positive_integer(
    data: dict[str, Any],
    field_name: str,
) -> int:
    value = data.get(field_name)
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value <= 0
    ):
        raise TransferScenarioLoadError(
            f"迁移情境中的“{field_name}”字段格式不正确。"
        )
    return value


def load_transfer_scenario(
    path: str | Path | None = None,
) -> TransferScenario:
    """加载明确标记为预测试候选的迁移情境。"""

    scenario_path = Path(path) if path is not None else TRANSFER_SCENARIO_PATH
    try:
        raw_text = scenario_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise TransferScenarioLoadError(
            "没有找到迁移情境文件，请检查项目文件是否完整。"
        ) from None
    except OSError:
        raise TransferScenarioLoadError(
            "暂时无法读取迁移情境文件，请稍后重试。"
        ) from None

    try:
        data = json.loads(raw_text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise TransferScenarioLoadError(
            "迁移情境文件格式不正确，请联系项目维护者检查。"
        ) from None
    if not isinstance(data, dict):
        raise TransferScenarioLoadError(
            "迁移情境文件必须包含一个 JSON 对象。"
        )

    forbidden = sorted(_FORBIDDEN_ANSWER_FIELDS.intersection(data))
    if forbidden:
        raise TransferScenarioLoadError(
            "迁移情境文件不得包含参考答案或隐藏答案字段。"
        )

    text_fields = (
        "id",
        "title",
        "grade",
        "status",
        "expert_review_status",
        "phenomenon",
        "concept_task",
        "logic_chain_task",
        "logic_chain_instruction",
        "logic_chain_example_format",
        "question_task",
        "question_instruction",
        "notes",
    )
    text_values = {
        name: _required_text(data, name) for name in text_fields
    }
    if text_values["status"] not in _ALLOWED_STATUSES:
        raise TransferScenarioLoadError(
            "迁移情境必须标记为 pretest_candidate 或 draft。"
        )
    if text_values["logic_chain_example_format"] != _LOGIC_CHAIN_EXAMPLE_FORMAT:
        raise TransferScenarioLoadError(
            "迁移情境的逻辑链示例必须保持纯格式示例。"
        )

    minimum_steps = _required_positive_integer(data, "minimum_steps")
    maximum_steps = _required_positive_integer(data, "maximum_steps")
    if minimum_steps < 3 or maximum_steps > 10:
        raise TransferScenarioLoadError(
            "迁移情境的逻辑链步骤范围必须在 3 到 10 之间。"
        )
    if minimum_steps > maximum_steps:
        raise TransferScenarioLoadError(
            "迁移情境的 minimum_steps 不得大于 maximum_steps。"
        )

    raw_requirements = data.get("question_requirements")
    requirements: tuple[str, ...] = ()
    if isinstance(raw_requirements, list):
        requirements = tuple(
            str(item).strip()
            for item in raw_requirements
            if isinstance(item, str) and str(item).strip()
        )

    return TransferScenario(
        **text_values,
        minimum_steps=minimum_steps,
        maximum_steps=maximum_steps,
        question_requirements=requirements,
        estimated_minutes=_required_positive_integer(
            data, "estimated_minutes"
        ),
    )


def validate_transfer_concept(answer: str) -> str:
    """迁移概念联想只做本地校验，不调用AI。"""

    return validate_student_answer(answer, answer_name="迁移概念联想")


def validate_transfer_logic(chain: str):
    """迁移逻辑链只做本地解析与校验，不调用AI。"""

    return validate_logic_chain_input(chain, answer_name="迁移逻辑链")


def validate_transfer_question(question: str):
    """迁移科学问题只做本地解析与校验，不调用AI。"""

    return validate_question_input(question, answer_name="迁移科学问题")

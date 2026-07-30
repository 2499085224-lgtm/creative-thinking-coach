"""加载并校验创造性思维训练使用的科学情境。"""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
APPLE_BROWNING_SCENARIO_PATH = (
    PROJECT_ROOT / "materials" / "scenarios" / "apple_browning.json"
)
_LOGIC_CHAIN_EXAMPLE_FORMAT = "条件A → 过程B → 变化C → 结果D"


class ScenarioLoadError(Exception):
    """情境文件缺失或内容不符合要求。"""


@dataclass(frozen=True)
class TrainingScenario:
    """页面与训练服务共同使用的、经过校验的情境数据。"""

    id: str
    title: str
    grade: str
    phenomenon: str
    student_task: str
    training_dimension: str
    estimated_minutes: int
    status: str
    # 默认值使第一关已有的关键字/位置参数构造方式继续可用。
    logic_chain_task: str = ""
    logic_chain_instruction: str = ""
    logic_chain_example_format: str = _LOGIC_CHAIN_EXAMPLE_FORMAT
    minimum_steps: int = 3
    maximum_steps: int = 10
    # 第三关：科学问题提出
    question_task: str = ""
    question_requirements: tuple[str, ...] = ()
    question_instruction: str = ""

    def to_prompt_data(self) -> dict[str, str]:
        """只返回模型完成训练反馈所需的非隐私情境字段。"""

        return {
            "title": self.title,
            "grade": self.grade,
            "phenomenon": self.phenomenon,
            "student_task": self.student_task,
            "training_dimension": self.training_dimension,
        }


_TEXT_FIELDS = (
    "id",
    "title",
    "grade",
    "phenomenon",
    "student_task",
    "logic_chain_task",
    "logic_chain_instruction",
    "logic_chain_example_format",
    "training_dimension",
    "status",
)

_OPTIONAL_TEXT_FIELDS = (
    "question_task",
    "question_instruction",
)

_MINIMUM_ALLOWED_LOGIC_CHAIN_STEPS = 3
_MAXIMUM_ALLOWED_LOGIC_CHAIN_STEPS = 10
_FORBIDDEN_ANSWER_FIELDS = frozenset(
    {
        "answer",
        "reference_answer",
        "teacher_answer",
        "hidden_chain",
        "teacher_hidden_chain",
        "logic_chain_answer",
        "reference_logic_chain",
    }
)


def _required_text(data: dict[str, Any], field_name: str) -> str:
    value = data.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise ScenarioLoadError(
            f"科学情境文件中的“{field_name}”字段缺失或格式不正确。"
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
        raise ScenarioLoadError(
            f"科学情境文件中的“{field_name}”字段格式不正确。"
        )
    return value


def load_scenario(path: str | Path) -> TrainingScenario:
    """从 JSON 文件加载情境；异常信息可以安全显示给普通用户。"""

    scenario_path = Path(path)
    try:
        raw_text = scenario_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ScenarioLoadError(
            "没有找到科学情境文件，请检查项目文件是否完整。"
        ) from None
    except OSError:
        raise ScenarioLoadError(
            "暂时无法读取科学情境文件，请稍后重试。"
        ) from None

    try:
        data = json.loads(raw_text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ScenarioLoadError(
            "科学情境文件格式不正确，请联系项目维护者检查。"
        ) from None

    if not isinstance(data, dict):
        raise ScenarioLoadError("科学情境文件必须包含一个 JSON 对象。")

    forbidden_fields = sorted(_FORBIDDEN_ANSWER_FIELDS.intersection(data))
    if forbidden_fields:
        raise ScenarioLoadError(
            "科学情境文件不得包含参考答案或教师隐藏逻辑链字段。"
        )

    text_values = {name: _required_text(data, name) for name in _TEXT_FIELDS}
    for name in _OPTIONAL_TEXT_FIELDS:
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            text_values[name] = value.strip()
        else:
            text_values[name] = ""
    estimated_minutes = _required_positive_integer(data, "estimated_minutes")
    minimum_steps = _required_positive_integer(data, "minimum_steps")
    maximum_steps = _required_positive_integer(data, "maximum_steps")

    if minimum_steps < _MINIMUM_ALLOWED_LOGIC_CHAIN_STEPS:
        raise ScenarioLoadError(
            "科学情境文件中的“minimum_steps”不得小于 3。"
        )
    if maximum_steps > _MAXIMUM_ALLOWED_LOGIC_CHAIN_STEPS:
        raise ScenarioLoadError(
            "科学情境文件中的“maximum_steps”不得大于 10。"
        )
    if minimum_steps > maximum_steps:
        raise ScenarioLoadError(
            "科学情境文件中的“minimum_steps”不得大于“maximum_steps”。"
        )
    if (
        text_values["logic_chain_example_format"]
        != _LOGIC_CHAIN_EXAMPLE_FORMAT
    ):
        raise ScenarioLoadError(
            "科学情境文件中的“logic_chain_example_format”"
            "必须是指定的纯格式示例。"
        )

    if text_values["training_dimension"] != "divergent_thinking":
        raise ScenarioLoadError("当前情境不属于概念联想训练。")

    question_requirements = ()
    raw_requirements = data.get("question_requirements")
    if isinstance(raw_requirements, list):
        cleaned = [
            str(item).strip()
            for item in raw_requirements
            if isinstance(item, str) and str(item).strip()
        ]
        question_requirements = tuple(cleaned)

    return TrainingScenario(
        **text_values,
        estimated_minutes=estimated_minutes,
        minimum_steps=minimum_steps,
        maximum_steps=maximum_steps,
        question_requirements=question_requirements,
    )


def load_apple_browning_scenario() -> TrainingScenario:
    """加载本阶段唯一开放的“苹果切面变色”训练情境。"""

    return load_scenario(APPLE_BROWNING_SCENARIO_PATH)

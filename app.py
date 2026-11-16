"""科学问题创造性思维训练智能体的 Streamlit 应用入口。"""

import hashlib
import io
import json
import logging
import uuid
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import Any

import streamlit as st

from src.config import Settings, get_settings
from src.convergent_training import (
    ChainComparison,
    ConvergentInputError,
    analyze_initial_chain,
    analyze_revised_chain,
    compare_chains,
    validate_logic_chain_input,
)
from src.database import (
    DatabaseError,
    SessionProgress,
    StageInstance,
    StudentCodeValidationError,
    TrainingDatabase,
    TrainingSaveError,
)
from src.deepseek_client import (
    DeepSeekConfigError,
    DeepSeekConnectionError,
    test_connection,
)
from src.divergent_training import (
    MAX_ANSWER_LENGTH,
    TrainingInputError,
    analyze_initial_answer,
    analyze_revision,
    validate_revision_answers,
    validate_student_answer,
)
from src.logic_chain_parser import (
    MAX_LOGIC_CHAIN_CHARS,
    LogicChainParseError,
    LogicChainParseResult,
)
from src.response_models import (
    InitialAnalysis,
    LogicChainInitialAnalysis,
    LogicChainRevisionAnalysis,
    QuestionInitialAnalysis,
    QuestionRevisionAnalysis,
    RevisionAnalysis,
)
from src.scenario_loader import (
    ScenarioLoadError,
    TrainingScenario,
    load_apple_browning_scenario,
)
from src.question_parser import (
    MAX_QUESTION_CHARS,
    QuestionParseError,
    QuestionParseResult,
)
from src.question_training import (
    QuestionComparison,
    QuestionInputError,
    analyze_initial_question,
    analyze_revised_question,
    compare_questions,
    validate_question_input,
)
from src.research_log import (
    difficulty_type_for_analysis,
    hint_type_for_module,
)
from src.transfer_training import (
    TransferScenario,
    TransferScenarioLoadError,
    load_transfer_scenario,
    validate_transfer_concept,
    validate_transfer_logic,
    validate_transfer_question,
)
from src.version import APP_VERSION


st.set_page_config(
    page_title="科学问题创造性思维训练智能体",
    page_icon="🔬",
    layout="centered",
    initial_sidebar_state="expanded",
)


_TRAINING_DEFAULTS: dict[str, Any] = {
    "current_page": "home",
    "current_scenario": None,
    "initial_answer": "",
    "initial_analysis": None,
    "hint": "",
    "revised_answer": "",
    "revision_analysis": None,
    "training_step": "observe",
    "initial_answer_draft": "",
    "revised_answer_draft": "",
    "initial_error": "",
    "revision_error": "",
    "initial_in_flight": False,
    "revision_in_flight": False,
    "initial_request_fingerprint": "",
    "revision_request_fingerprint": "",
    "initial_request_status": "idle",
    "revision_request_status": "idle",
    "home_error": "",
    "training_stage_instance_id": "",
    "training_stage_instance_number": 0,
}
_CONNECTION_DEFAULTS: dict[str, Any] = {
    "connection_test_status": "idle",
    "connection_test_result": "",
    "connection_test_error": "",
    "connection_test_in_flight": False,
}
_LOGIC_TRAINING_DEFAULTS: dict[str, Any] = {
    "logic_training_step": "intro",
    "logic_initial_chain": "",
    "logic_initial_chain_draft": "",
    "logic_initial_parsed": None,
    "logic_initial_analysis": None,
    "logic_hint": "",
    "logic_revised_chain": "",
    "logic_revised_chain_draft": "",
    "logic_revised_parsed": None,
    "logic_revision_analysis": None,
    "logic_comparison": None,
    "logic_initial_error": "",
    "logic_revision_error": "",
    "logic_initial_in_flight": False,
    "logic_revision_in_flight": False,
    "logic_initial_request_fingerprint": "",
    "logic_revision_request_fingerprint": "",
    "logic_initial_request_status": "idle",
    "logic_revision_request_status": "idle",
    "logic_stage_instance_id": "",
    "logic_stage_instance_number": 0,
}
_QUESTION_TRAINING_DEFAULTS: dict[str, Any] = {
    "question_training_step": "intro",
    "question_initial": "",
    "question_initial_draft": "",
    "question_initial_parsed": None,
    "question_initial_analysis": None,
    "question_hint": "",
    "question_revised": "",
    "question_revised_draft": "",
    "question_revised_parsed": None,
    "question_revision_analysis": None,
    "question_comparison": None,
    "question_initial_error": "",
    "question_revision_error": "",
    "question_initial_in_flight": False,
    "question_revision_in_flight": False,
    "question_initial_request_fingerprint": "",
    "question_revision_request_fingerprint": "",
    "question_initial_request_status": "idle",
    "question_revision_request_status": "idle",
    "question_stage_instance_id": "",
    "question_stage_instance_number": 0,
}
_TRANSFER_DEFAULTS: dict[str, Any] = {
    "transfer_step": "intro",
    "transfer_scenario": None,
    "transfer_concept": "",
    "transfer_logic": "",
    "transfer_question": "",
    "transfer_concept_draft": "",
    "transfer_logic_draft": "",
    "transfer_question_draft": "",
    "transfer_error": "",
    "transfer_stage_instance_id": "",
    "transfer_stage_instance_number": 0,
}
_STUDENT_DEFAULTS: dict[str, Any] = {
    "student_code": "",
    "session_id": "",
    "student_id": None,
    "consent_given": False,
    "pending_recovery_session": None,
    "exit_clicked": False,
    "preview_restart_pending": False,
    "return_home_pending": False,
}


def _initialize_session_state() -> None:
    for key, default_value in {
        **_TRAINING_DEFAULTS,
        **_CONNECTION_DEFAULTS,
        **_LOGIC_TRAINING_DEFAULTS,
        **_QUESTION_TRAINING_DEFAULTS,
        **_TRANSFER_DEFAULTS,
        **_STUDENT_DEFAULTS,
    }.items():
        if key not in st.session_state:
            st.session_state[key] = default_value


def _reset_training_state(
    *,
    page: str,
    scenario: TrainingScenario | None = None,
) -> None:
    """清空本轮训练数据，不触碰从环境变量读取的 API 配置。"""

    for key, default_value in _TRAINING_DEFAULTS.items():
        st.session_state[key] = default_value
    st.session_state.current_page = page
    st.session_state.current_scenario = scenario


def _reset_logic_training_state(
    *,
    page: str,
    scenario: TrainingScenario | None = None,
) -> None:
    """只清空第二关数据，保留第一关回答和环境配置。"""

    for key, default_value in _LOGIC_TRAINING_DEFAULTS.items():
        st.session_state[key] = default_value
    st.session_state.current_page = page
    if scenario is not None:
        st.session_state.current_scenario = scenario


def _reset_question_training_state(
    *,
    page: str,
    scenario: TrainingScenario | None = None,
) -> None:
    """只清空第三关数据，保留前两关回答和环境配置。"""

    for key, default_value in _QUESTION_TRAINING_DEFAULTS.items():
        st.session_state[key] = default_value
    st.session_state.current_page = page
    if scenario is not None:
        st.session_state.current_scenario = scenario


def _reset_transfer_state(
    *,
    page: str = "transfer",
    scenario: TransferScenario | None = None,
) -> None:
    """清空迁移任务状态，保留三关训练记录。"""

    for key, default_value in _TRANSFER_DEFAULTS.items():
        st.session_state[key] = default_value
    st.session_state.current_page = page
    if scenario is not None:
        st.session_state.transfer_scenario = scenario


def _request_fingerprint(*values: str) -> str:
    serialized = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


_db_instance: TrainingDatabase | None = None
_db_init_failed = False
_ANALYSIS_SAVE_FAILURE_COUNT_KEY = "analysis_save_failure_count"
_LOGGER = logging.getLogger(__name__)


def _get_db() -> TrainingDatabase | None:
    """获取数据库实例。

    在预览模式且 PERSIST_TRAINING_DATA=false 时返回 None，
    所有保存操作会安全跳过。数据库初始化失败也不会阻塞页面。
    """

    global _db_instance, _db_init_failed
    if _db_init_failed:
        return None
    try:
        if _db_instance is None:
            _db_instance = TrainingDatabase()
            _db_instance.init_database()
        return _db_instance
    except Exception:
        _db_init_failed = True
        return None


def _persist_enabled() -> bool:
    """是否启用数据库持久化。"""

    settings = get_settings()
    return settings.persist_training_data


def _save_response_safe(
    module: str,
    stage: str,
    answer_text: str,
) -> None:
    """安全保存已通过本地校验的训练回答，不阻塞页面。"""

    if not _persist_enabled():
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            return
        db.save_response(session_id, module, stage, answer_text)
    except Exception:
        pass


def _log_event_safe(
    module: str,
    stage: str,
    event_type: str,
    *,
    hint_level: int | None = None,
    hint_type: str | None = None,
    difficulty_type: str | None = None,
) -> None:
    """安全写入去重的过程事件，不阻塞学生页面。"""

    if not _persist_enabled():
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            return
        db.log_event(
            session_id,
            module,
            stage,
            event_type,
            hint_level=hint_level,
            hint_type=hint_type,
            difficulty_type=difficulty_type,
        )
    except Exception:
        pass


_STAGE_STATE_PREFIX = {
    "divergent": "training",
    "logic": "logic",
    "question": "question",
    "transfer": "transfer",
}


def _get_stage_instance_state(module: str) -> tuple[str, int]:
    prefix = _STAGE_STATE_PREFIX.get(module, module)
    instance_id = st.session_state.get(
        f"{prefix}_stage_instance_id", ""
    )
    instance_number = st.session_state.get(
        f"{prefix}_stage_instance_number", 0
    )
    return str(instance_id or ""), int(instance_number or 0)


def _set_stage_instance_state(
    module: str,
    instance: StageInstance | None,
) -> None:
    prefix = _STAGE_STATE_PREFIX.get(module, module)
    if instance is None:
        st.session_state[f"{prefix}_stage_instance_id"] = ""
        st.session_state[f"{prefix}_stage_instance_number"] = 0
    else:
        st.session_state[f"{prefix}_stage_instance_id"] = instance.id
        st.session_state[f"{prefix}_stage_instance_number"] = (
            instance.instance_number
        )


def _start_stage_instance_safe(
    module: str,
    *,
    restart: bool = False,
    stage: str = "initial",
) -> StageInstance | None:
    """在明确的开始/重启点击时创建或复用阶段实例。"""

    if not _persist_enabled():
        return None
    session_id = st.session_state.session_id
    if not session_id:
        return None
    try:
        db = _get_db()
        if db is None:
            return None
        instance = db.start_stage_instance(
            session_id,
            module,
            restart=restart,
        )
        _set_stage_instance_state(module, instance)
        _log_event_safe(module, stage, "stage_enter")
        return instance
    except Exception:
        return None


def _resume_stage_instance_safe(module: str) -> None:
    """刷新/恢复时继续已有阶段实例，不创建新实例。"""

    if not _persist_enabled():
        return
    if _get_stage_instance_state(module)[0]:
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            return
        instance = db.get_active_stage_instance(
            session_id, module
        ) or db.get_latest_stage_instance(session_id, module)
        if instance is not None:
            _set_stage_instance_state(module, instance)
    except Exception:
        pass


def _complete_stage_instance_safe(module: str) -> None:
    if not _persist_enabled():
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            return
        db.complete_stage_instance(session_id, module)
    except Exception:
        pass


def _abandon_stage_instance_safe(module: str) -> None:
    if not _persist_enabled():
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            return
        db.abandon_stage_instance(session_id, module)
        _set_stage_instance_state(module, None)
    except Exception:
        pass


def _save_hint_safe(
    module: str,
    hint_level: int,
    hint_text: str,
    focus: str = "",
) -> None:
    if not _persist_enabled():
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            return
        db.save_hint(
            session_id, module, hint_level, hint_text, focus
        )
    except Exception:
        pass


def _analysis_data_to_json(analysis_data: Any) -> str:
    """把分析结果转换为可重新解析的 JSON；不把 dataclass 直接交给 json.dumps。"""

    if isinstance(analysis_data, str):
        return analysis_data
    if is_dataclass(analysis_data) and not isinstance(analysis_data, type):
        payload = asdict(analysis_data)
    elif isinstance(analysis_data, Mapping):
        payload = dict(analysis_data)
    else:
        raise TypeError("不支持的分析结果类型。")
    return json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _record_analysis_save_failure(
    module: str,
    analysis_type: str,
) -> None:
    """记录安全的失败状态，不包含路径、密钥、学生回答或异常详情。"""

    try:
        count = st.session_state.get(
            _ANALYSIS_SAVE_FAILURE_COUNT_KEY,
            0,
        )
        st.session_state[_ANALYSIS_SAVE_FAILURE_COUNT_KEY] = int(count) + 1
    except Exception:
        pass
    _LOGGER.warning(
        "训练分析记录保存失败，已跳过持久化：module=%s analysis_type=%s",
        module,
        analysis_type,
    )


def _save_analysis_safe(
    module: str,
    analysis_type: str,
    analysis_data: Any,
) -> None:
    if not _persist_enabled():
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            _record_analysis_save_failure(module, analysis_type)
            return
        db.save_analysis(
            session_id,
            module,
            analysis_type,
            _analysis_data_to_json(analysis_data),
        )
    except Exception:
        _record_analysis_save_failure(module, analysis_type)


def _mark_session_completed() -> None:
    if not _persist_enabled():
        return
    session_id = st.session_state.session_id
    if not session_id:
        return
    try:
        db = _get_db()
        if db is None:
            return
        db.update_session_status(session_id, "completed")
    except Exception:
        pass


def _abandon_old_sessions_for_student() -> None:
    if not _persist_enabled():
        return
    student_id = st.session_state.student_id
    if student_id is None:
        return
    try:
        db = _get_db()
        if db is None:
            return
        with db._connect() as conn:
            conn.execute(
                "UPDATE training_sessions SET status = 'abandoned', "
                "completed_at = ? WHERE student_id = ? AND status = 'in_progress'",
                (_now_iso(), student_id),
            )
    except Exception:
        pass


def _now_iso() -> str:
    from datetime import timezone as tz

    return datetime.now(tz.utc).isoformat(timespec="seconds")


def _show_text_items(items: tuple[str, ...], empty_message: str) -> None:
    if not items:
        st.caption(empty_message)
        return
    for item in items:
        st.text(f"• {item}")


def _previous_student_answer() -> str:
    """只返回学生在第一关最终亲自提交的文字。"""

    if (
        isinstance(st.session_state.revision_analysis, RevisionAnalysis)
        and isinstance(st.session_state.revised_answer, str)
    ):
        return st.session_state.revised_answer.strip()
    return ""


def _previous_verified_concepts() -> tuple[str, ...]:
    """返回第一关中能从学生原文核实的短概念，不采用模型补充内容。"""

    concepts: list[str] = []
    initial = st.session_state.initial_analysis
    if isinstance(initial, InitialAnalysis):
        concepts.extend(initial.mentioned_concepts)
    revision = st.session_state.revision_analysis
    if isinstance(revision, RevisionAnalysis):
        concepts.extend(revision.newly_added_content)
    return tuple(
        concept
        for index, concept in enumerate(concepts)
        if concept and concept not in concepts[:index]
    )


def _previous_logic_chain() -> str:
    """返回第二关学生最终提交的逻辑链文字。"""
    if isinstance(st.session_state.logic_revision_analysis, LogicChainRevisionAnalysis):
        if isinstance(st.session_state.logic_revised_chain, str):
            return st.session_state.logic_revised_chain.strip()
    if isinstance(st.session_state.logic_initial_analysis, LogicChainInitialAnalysis):
        if isinstance(st.session_state.logic_initial_chain, str):
            return st.session_state.logic_initial_chain.strip()
    return ""


def _show_parsed_chain(parsed: LogicChainParseResult) -> None:
    """以纯文本展示学生自己的步骤，避免把输入当作 HTML。"""

    st.text(parsed.normalized_chain)
    for step in parsed.steps:
        st.text(f"第{step.index + 1}步：{step.text}")


def _render_sidebar(settings: Settings) -> None:
    with st.sidebar:
        st.header("系统状态")

        if settings.preview_mode:
            st.info("当前为教学研究原型预览版")
        else:
            if settings.api_configured:
                st.success("DeepSeek API：已配置")
            else:
                st.warning("DeepSeek API：未配置")

            st.write(f"当前模型：`{settings.model}`")
            if settings.is_production:
                st.write("当前环境：生产部署")
            else:
                st.write("当前环境：本地开发")

            if not settings.api_configured:
                st.info(
                    "尚未配置DeepSeek API。"
                    "请在项目根目录的.env文件中填写DEEPSEEK_API_KEY。"
                )

            if st.session_state.connection_test_status == "success":
                st.success("DeepSeek API连接成功。")
                st.caption("模型返回")
                st.code(st.session_state.connection_test_result, language=None)
            elif st.session_state.connection_test_status == "failed":
                st.error(st.session_state.connection_test_error)

            connection_test_clicked = st.button(
                "测试DeepSeek连接",
                key="test_deepseek_connection",
                disabled=(
                    not settings.api_configured
                    or st.session_state.connection_test_status != "idle"
                    or st.session_state.connection_test_in_flight
                ),
                use_container_width=True,
            )

            if connection_test_clicked:
                st.session_state.connection_test_in_flight = True
                st.session_state.connection_test_status = "in_progress"
                st.session_state.connection_test_error = ""
                try:
                    with st.spinner("正在测试DeepSeek连接，请稍候……"):
                        connection_result = test_connection(settings)
                except (DeepSeekConfigError, DeepSeekConnectionError) as error:
                    st.session_state.connection_test_status = "failed"
                    st.session_state.connection_test_error = str(error)
                except Exception:
                    st.session_state.connection_test_status = "failed"
                    st.session_state.connection_test_error = (
                        "连接测试暂时没有完成，请稍后重试。"
                    )
                else:
                    st.session_state.connection_test_status = "success"
                    st.session_state.connection_test_result = connection_result
                finally:
                    st.session_state.connection_test_in_flight = False
                st.rerun()

            if st.session_state.connection_test_status in {"success", "failed"}:
                if st.button(
                    "清除连接测试结果",
                    key="reset_connection_test",
                    use_container_width=True,
                ):
                    for key, default_value in _CONNECTION_DEFAULTS.items():
                        st.session_state[key] = default_value
                    st.rerun()

        if st.session_state.student_code:
            st.divider()
            if settings.preview_mode:
                st.write(f"体验编号：`{st.session_state.student_code}`")
            else:
                st.write(f"匿名编号：`{st.session_state.student_code}`")
            if st.session_state.session_id:
                st.write(
                    f"会话ID：`{st.session_state.session_id[:8]}...`"
                )

        # 研究数据导出仅在非预览模式且开关开启时显示
        if (
            settings.researcher_export_enabled
            and not settings.preview_mode
        ):
            st.divider()
            st.header("研究数据")
            try:
                _render_researcher_export()
            except Exception:
                st.caption("数据导出暂时不可用。")


def _render_researcher_export() -> None:
    """研究者本地数据导出（需通过 RESEARCHER_EXPORT_ENABLED 开启）。"""

    st.caption("本地研究数据导出")
    st.warning(
        "导出文件包含学生作答数据。"
        "请在导出后妥善保管，不要用于正式身份识别。"
    )

    col1, col2, col3 = st.columns(3)
    with col1:
        filter_code = st.text_input(
            "按匿名编号筛选（留空=全部）",
            key="export_filter_code",
            placeholder="例如 S001",
        ).strip().upper()
    with col2:
        filter_status = st.selectbox(
            "按完成状态筛选",
            key="export_filter_status",
            options=["全部", "completed", "in_progress", "abandoned"],
            index=0,
        )
    with col3:
        filter_module = st.selectbox(
            "事件日志按模块筛选",
            key="export_filter_module",
            options=["全部", "divergent", "logic", "question"],
            index=0,
        )

    status_param = None
    if filter_status != "全部":
        status_param = filter_status
    module_param = None
    if filter_module != "全部":
        module_param = filter_module

    try:
        db = _get_db()
        rows = db.export_session_data(
            student_code=filter_code or None,
            status=status_param,
        )
    except Exception as exc:
        st.error(f"读取数据失败：{exc}")
        return

    st.caption(f"共 {len(rows)} 条记录")

    if not rows:
        st.info("暂无可导出的记录。")
        return

    csv_content = TrainingDatabase.rows_to_csv(rows)
    json_content = TrainingDatabase.rows_to_json(rows)
    date_str = datetime.now().strftime("%Y%m%d")

    st.download_button(
        f"下载 CSV（{len(rows)} 条）",
        data=csv_content.encode("utf-8-sig"),
        file_name=f"creative_training_export_{date_str}.csv",
        mime="text/csv",
        key="download_csv",
        use_container_width=True,
    )
    st.download_button(
        f"下载 JSON（{len(rows)} 条）",
        data=json_content.encode("utf-8"),
        file_name=f"creative_training_export_{date_str}.json",
        mime="application/json",
        key="download_json",
        use_container_width=True,
    )

    st.divider()
    st.caption("训练过程事件日志")
    try:
        event_rows = db.export_event_data(
            student_code=filter_code or None,
            status=status_param,
            module=module_param,
        )
    except Exception:
        st.caption("事件日志暂时不可用。")
        return
    st.caption(f"共 {len(event_rows)} 条事件")
    if not event_rows:
        st.info("暂无可导出的事件日志。")
        return
    event_csv = TrainingDatabase.rows_to_events_csv(event_rows)
    event_json = TrainingDatabase.rows_to_events_json(event_rows)
    st.download_button(
        f"下载事件日志 CSV（{len(event_rows)} 条）",
        data=event_csv.encode("utf-8-sig"),
        file_name=f"creative_training_events_{date_str}.csv",
        mime="text/csv",
        key="download_events_csv",
        use_container_width=True,
    )
    st.download_button(
        f"下载事件日志 JSON（{len(event_rows)} 条）",
        data=event_json.encode("utf-8"),
        file_name=f"creative_training_events_{date_str}.json",
        mime="application/json",
        key="download_events_json",
        use_container_width=True,
    )


def _render_home() -> None:
    settings = get_settings()
    st.title("科学问题创造性思维训练智能体")
    st.markdown(
        '<div class="hero-subtitle">'
        "从观察科学现象，到联想知识、组织逻辑和提出可验证的问题。"
        "</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        """
        <div class="intro">
            智能体不会直接替你给出完整答案，而是通过逐步提示帮助你继续思考。
        </div>
        """,
        unsafe_allow_html=True,
    )

    if settings.preview_mode:
        _render_preview_home(settings)
    else:
        _render_standard_home(settings)


def _render_preview_home(settings: Settings) -> None:
    """预览版首页：无需匿名编号，直接开始完整体验。"""

    if st.session_state.preview_restart_pending:
        st.warning("确定要重新开始体验吗？当前进度将被清除。")
        col_confirm, col_cancel = st.columns(2)
        with col_confirm:
            if st.button(
                "确认重新开始",
                key="confirm_restart_preview",
                type="primary",
                use_container_width=True,
            ):
                _reset_all_training_state()
                st.session_state.preview_restart_pending = False
                st.rerun()
        with col_cancel:
            if st.button(
                "取消",
                key="cancel_restart_preview",
                use_container_width=True,
            ):
                st.session_state.preview_restart_pending = False
                st.rerun()
        return

    modules = (
        (
            "阶段 1",
            "概念联想",
            "尝试从不同角度激活科学知识，发现现象与已有概念之间的多种联系。",
        ),
        (
            "阶段 2",
            "逻辑链推演",
            "把零散概念组织成有顺序、有因果关系的解释。",
        ),
        (
            "阶段 3",
            "科学问题提出",
            "把普通疑问改成具体、新颖且可以验证的问题。",
        ),
        (
            "阶段 4",
            "新情境挑战",
            "在新现象中独立使用前面练习过的方法。",
        ),
    )

    columns = st.columns(4, gap="small")
    for column, (stage, title, description) in zip(columns, modules):
        with column:
            st.markdown(
                f"""
                <div class="training-card">
                    <span class="stage-tag">{stage}</span>
                    <h3>{title}</h3>
                    <p>{description}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

    if st.session_state.home_error:
        st.error(st.session_state.home_error)

    start_clicked = st.button(
        "开始完整体验",
        key="start_preview_experience",
        type="primary",
        use_container_width=True,
    )

    if start_clicked:
        _start_preview_experience()

    if not settings.persist_training_data:
        st.caption(
            "当前为预览模式，刷新或关闭页面后，本次体验记录可能消失。"
        )

    st.divider()
    st.caption(
        "本系统目前是教学研究原型，反馈只用于学习过程参考，"
        "不属于正式创造力测量、心理鉴定或能力认证。"
    )


def _start_preview_experience() -> None:
    """预览模式：自动创建临时访客编号并开始第一关。"""

    settings = get_settings()
    st.session_state.student_code = settings.preview_guest_code
    st.session_state.consent_given = True
    st.session_state.exit_clicked = False
    _start_new_session_and_go("training", scenario_id=None)


def _reset_all_training_state() -> None:
    """清空全部训练状态，用于预览模式重新开始。"""

    for key, default_value in {
        **_TRAINING_DEFAULTS,
        **_LOGIC_TRAINING_DEFAULTS,
        **_QUESTION_TRAINING_DEFAULTS,
        **_TRANSFER_DEFAULTS,
        **_STUDENT_DEFAULTS,
    }.items():
        st.session_state[key] = default_value


def _render_standard_home(settings: Settings) -> None:
    """标准模式首页：要求匿名编号。"""

    if not st.session_state.student_code:
        _render_student_entry_page()

    modules = (
        (
            "阶段 1",
            "概念联想",
            "训练从多个角度激活科学知识，尝试发现现象与已有概念之间的多种联系。",
        ),
        (
            "阶段 2",
            "逻辑链推演",
            "训练组织概念和建立因果关系，把零散想法连接成清晰、连贯的解释。",
        ),
        (
            "阶段 3",
            "科学问题提出",
            "训练提出具体、新颖、可以验证的问题，让好奇心转化为可探究的方向。",
        ),
    )

    columns = st.columns(3, gap="medium")
    for column, (stage, title, description) in zip(columns, modules):
        with column:
            st.markdown(
                f"""
                <div class="training-card">
                    <span class="stage-tag">{stage}</span>
                    <h3>{title}</h3>
                    <p>{description}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

    if st.session_state.student_code:
        st.info(
            "当前开放第1关“概念联想”、第2关“逻辑链推演”和第3关“科学问题提出”原型。"
            "反馈用于支持学习过程，不会给出创造力分数或正式测量结论。",
            icon="ℹ️",
        )
        if st.session_state.home_error:
            st.error(st.session_state.home_error)

        first_column, second_column, third_column = st.columns(3)
        with first_column:
            start_first = st.button(
                "开始训练",
                key="start_training",
                type="primary",
                use_container_width=True,
            )
        with second_column:
            start_logic = st.button(
                "开始逻辑链训练",
                key="start_logic_training",
                use_container_width=True,
            )
        with third_column:
            start_question = st.button(
                "开始科学问题训练",
                key="start_question_training",
                use_container_width=True,
            )

        if start_first:
            _start_new_session_and_go("training", scenario_id=None)
        if start_logic:
            _start_new_session_and_go("logic_training", scenario_id=None)
        if start_question:
            _start_new_session_and_go("question_training", scenario_id=None)
    else:
        st.caption(
            "请先输入匿名编号并勾选确认后，点击下方按钮开始训练。"
        )


def _render_student_entry_page() -> None:
    """匿名编号输入与隐私说明。"""

    st.markdown(
        '<div class="section-label">开始训练前</div>',
        unsafe_allow_html=True,
    )

    st.warning(
        "本原型仅使用匿名编号记录训练过程，"
        "请勿填写姓名、手机号等个人信息。"
    )

    pending = st.session_state.pending_recovery_session
    if pending is not None:
        st.info(
            f"检测到匿名编号 `{pending.student_code}` 的未完成训练记录"
            f"（进度：{pending.current_step}）。"
        )
        col_continue, col_new = st.columns(2)
        with col_continue:
            if st.button(
                "继续上次训练",
                key="continue_recovery",
                type="primary",
                use_container_width=True,
            ):
                _restore_session(pending)
                return
        with col_new:
            if st.button(
                "放弃旧记录，开始新训练",
                key="abandon_old_and_new",
                use_container_width=True,
            ):
                try:
                    _get_db().update_session_status(
                        pending.session_id, "abandoned"
                    )
                except Exception:
                    pass
                st.session_state.pending_recovery_session = None
                st.rerun()
        return

    with st.form("student_entry_form", clear_on_submit=False):
        raw_code = st.text_input(
            "请输入由老师提供的匿名编号",
            key="student_code_input",
            placeholder="例如：S001",
            help="长度3-30个字符，只允许字母、数字、短横线和下划线。",
        )
        st.caption(
            "请使用老师提供的匿名编号，不要填写姓名、手机号等个人信息。"
        )
        consent = st.checkbox(
            "我已知晓系统会保存本次训练答案和提示使用记录。",
            key="consent_checkbox",
            value=False,
        )
        st.caption(
            "这只是原型中的使用确认，不替代正式研究知情同意书。"
        )
        submitted = st.form_submit_button(
            "进入训练",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        if not raw_code.strip():
            st.error("请输入匿名编号。")
            return
        if not consent:
            st.error("请先勾选确认，再进入训练。")
            return
        try:
            _enter_student(raw_code.strip())
        except StudentCodeValidationError as exc:
            st.error(str(exc))


def _enter_student(raw_code: str) -> None:
    """验证匿名编号并检查是否有未完成会话。"""

    try:
        db = _get_db()
        student_id, normalized_code = db.get_or_create_student(raw_code)
    except StudentCodeValidationError:
        raise
    except Exception as exc:
        st.error(f"无法创建学生记录：{exc}")
        return

    st.session_state.student_code = normalized_code
    st.session_state.student_id = student_id
    st.session_state.consent_given = True
    st.session_state.exit_clicked = False

    try:
        incomplete = db.get_latest_incomplete_session(student_id)
    except Exception:
        incomplete = None

    if incomplete is not None:
        st.session_state.pending_recovery_session = incomplete
        st.rerun()
        return

    st.session_state.pending_recovery_session = None
    st.session_state.current_page = "home"
    st.rerun()


def _restore_session(progress: SessionProgress) -> None:
    """恢复一个未完成的训练会话。"""

    st.session_state.session_id = progress.session_id
    st.session_state.pending_recovery_session = None

    if progress.initial_answer:
        st.session_state.initial_answer = progress.initial_answer
    if progress.revised_answer:
        st.session_state.revised_answer = progress.revised_answer

    if progress.logic_initial_chain:
        st.session_state.logic_initial_chain = progress.logic_initial_chain
    if progress.logic_revised_chain:
        st.session_state.logic_revised_chain = progress.logic_revised_chain

    if progress.question_initial:
        st.session_state.question_initial = progress.question_initial
    if progress.question_revised:
        st.session_state.question_revised = progress.question_revised

    if progress.transfer_concept:
        st.session_state.transfer_concept = progress.transfer_concept
    if progress.transfer_logic:
        st.session_state.transfer_logic = progress.transfer_logic
    if progress.transfer_question:
        st.session_state.transfer_question = progress.transfer_question

    if (
        progress.transfer_completed
        or progress.transfer_question
        or progress.transfer_concept
        or progress.transfer_logic
        or progress.transfer_stage
    ):
        st.session_state.current_page = "transfer"
        if progress.transfer_completed:
            st.session_state.transfer_step = "complete"
        elif progress.transfer_question:
            st.session_state.transfer_step = "question"
            st.session_state.transfer_question_draft = (
                progress.transfer_question
            )
        elif progress.transfer_logic:
            st.session_state.transfer_step = "question_intro"
        elif progress.transfer_concept:
            st.session_state.transfer_step = "logic_intro"
        elif progress.transfer_stage in {"concept", "logic", "question"}:
            st.session_state.transfer_step = progress.transfer_stage
        else:
            st.session_state.transfer_step = "intro"
        st.rerun()
        return

    step_map = {
        "intro": "observe",
        "initial_feedback": "initial_feedback",
        "revision_feedback": "revision_feedback",
        "logic_training": "initial_answer",
        "logic_revision": "initial_feedback",
        "question_revision": "initial_feedback",
        "summary": "summary",
    }

    step = progress.current_step
    if step in step_map:
        if progress.question_initial or progress.question_revised:
            st.session_state.current_page = "question_training"
            if progress.question_revised:
                st.session_state.question_training_step = "revision_feedback"
            else:
                st.session_state.question_training_step = "initial_feedback"
        elif progress.logic_initial_chain or progress.logic_revised_chain:
            st.session_state.current_page = "logic_training"
            if progress.logic_revised_chain:
                st.session_state.logic_training_step = "revision_feedback"
            else:
                st.session_state.logic_training_step = "initial_feedback"
        elif progress.revised_answer:
            st.session_state.current_page = "training"
            st.session_state.training_step = "revision_feedback"
        elif progress.initial_answer:
            st.session_state.current_page = "training"
            st.session_state.training_step = "initial_feedback"
        else:
            st.session_state.current_page = "training"
            st.session_state.training_step = "observe"
    st.rerun()


def _start_new_session_and_go(
    page: str,
    scenario_id: str | None = None,
) -> None:
    """创建新训练会话并跳转到指定页面。

    预览模式且未启用持久化时，使用内存中的临时会话ID，
    不依赖 SQLite，保证页面正常跳转。
    """

    try:
        scenario = load_apple_browning_scenario()
    except ScenarioLoadError as error:
        st.session_state.home_error = str(error)
        st.error(str(error))
        return

    if not _persist_enabled():
        # 预览模式：生成临时会话ID，不写数据库。
        st.session_state.session_id = uuid.uuid4().hex
        st.session_state.home_error = ""
    else:
        try:
            student_id = st.session_state.student_id
            if student_id is None:
                raise DatabaseError("缺少学生记录。")
            _abandon_old_sessions_for_student()
            db = _get_db()
            if db is None:
                raise DatabaseError("数据库不可用。")
            session_id = db.create_training_session(
                student_id, scenario.id
            )
        except Exception as error:
            st.error(f"无法创建训练会话：{error}")
            return
        st.session_state.session_id = session_id
        st.session_state.home_error = ""

    if page == "training":
        _reset_training_state(page="training", scenario=scenario)
    elif page == "logic_training":
        _reset_logic_training_state(page="logic_training", scenario=scenario)
    elif page == "question_training":
        _reset_question_training_state(page="question_training", scenario=scenario)
    st.rerun()


def _render_scenario_observation(scenario: TrainingScenario) -> None:
    st.caption("第1关 · 概念联想")
    st.title(scenario.title)
    st.subheader("观察到的现象")
    st.write(scenario.phenomenon)
    st.subheader("你的任务")
    st.write(scenario.student_task)
    st.info(
        "请先独立思考。这里没有唯一标准答案，"
        "系统也不会立即告诉你参考答案。"
    )
    st.caption(f"预计用时：约 {scenario.estimated_minutes} 分钟")

    if st.button(
        "开始作答",
        key="begin_initial_answer",
        type="primary",
        use_container_width=True,
    ):
        _start_stage_instance_safe("divergent")
        st.session_state.training_step = "initial_answer"
        st.rerun()


def _handle_initial_submission(
    scenario: TrainingScenario,
    settings: Settings,
    answer: str,
) -> None:
    """先保存草稿，再进行一次受锁保护的首次分析。"""

    st.session_state.initial_answer = answer
    try:
        validated_answer = validate_student_answer(
            answer,
            answer_name="初始回答",
        )
    except TrainingInputError as error:
        st.session_state.initial_request_status = "idle"
        st.session_state.initial_error = str(error)
        return
    fingerprint = _request_fingerprint(scenario.id, answer.strip())

    _save_response_safe("divergent", "initial", validated_answer)
    _log_event_safe("divergent", "initial", "first_submission")

    if not settings.api_configured:
        st.session_state.initial_error = (
            "尚未配置DeepSeek API。请先在项目根目录的.env文件中填写"
            "DEEPSEEK_API_KEY，保存后重新启动Streamlit。"
        )
        return
    if st.session_state.initial_in_flight:
        st.session_state.initial_error = "正在分析这份回答，请稍候。"
        return
    if (
        st.session_state.initial_request_status == "success"
        and st.session_state.initial_request_fingerprint == fingerprint
        and st.session_state.initial_analysis is not None
    ):
        st.session_state.training_step = "initial_feedback"
        st.rerun()
    if (
        st.session_state.initial_request_status == "failed"
        and st.session_state.initial_request_fingerprint == fingerprint
    ):
        return

    st.session_state.initial_in_flight = True
    st.session_state.initial_request_fingerprint = fingerprint
    st.session_state.initial_request_status = "in_progress"
    st.session_state.initial_error = ""
    try:
        with st.spinner("正在整理你的联想，请稍候……"):
            analysis = analyze_initial_answer(
                scenario,
                answer,
                config=settings,
            )
    except TrainingInputError as error:
        st.session_state.initial_request_status = "idle"
        st.session_state.initial_error = str(error)
    except (DeepSeekConfigError, DeepSeekConnectionError) as error:
        st.session_state.initial_request_status = "failed"
        st.session_state.initial_error = str(error)
    except Exception:
        st.session_state.initial_request_status = "failed"
        st.session_state.initial_error = (
            "本次分析暂时没有完成，请稍后重试。你的回答已经保留。"
        )
    else:
        st.session_state.initial_analysis = analysis
        st.session_state.hint = analysis.hint
        st.session_state.revised_answer_draft = answer
        st.session_state.initial_request_status = "success"
        st.session_state.training_step = "initial_feedback"
        _save_analysis_safe(
            "divergent", "divergent_initial", analysis
        )
        _save_hint_safe("divergent", 1, analysis.hint, analysis.growth_point)
        _log_event_safe(
            "divergent",
            "initial",
            "hint_shown",
            hint_level=analysis.hint_level,
            hint_type=hint_type_for_module("divergent"),
            difficulty_type=difficulty_type_for_analysis(
                "divergent", analysis
            ),
        )
    finally:
        st.session_state.initial_in_flight = False

    if st.session_state.initial_request_status == "success":
        st.rerun()


def _render_initial_answer(
    scenario: TrainingScenario,
    settings: Settings,
) -> None:
    st.caption("第1关 · 概念联想")
    st.title("先写下自己的联想")
    st.write(scenario.phenomenon)

    with st.form("initial_answer_form", clear_on_submit=False):
        answer = st.text_area(
            "看到这个现象，你联想到了哪些科学概念或知识？",
            key="initial_answer_draft",
            height=190,
            max_chars=MAX_ANSWER_LENGTH,
            placeholder="想到多少写多少，也可以从不同角度思考。",
        )
        submitted = st.form_submit_button(
            "提交我的联想",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.initial_in_flight,
        )

    if submitted:
        _handle_initial_submission(scenario, settings, answer)

    if st.session_state.initial_error:
        st.error(st.session_state.initial_error)
    if st.session_state.initial_request_status == "failed":
        st.caption(
            "如需重试，请先解除本次失败锁，再点击“提交我的联想”。"
        )
        if st.button(
            "允许重新提交",
            key="retry_initial_analysis",
            use_container_width=True,
        ):
            st.session_state.initial_request_status = "idle"
            st.session_state.initial_request_fingerprint = ""
            st.session_state.initial_error = ""
            st.rerun()


def _handle_revision_submission(
    scenario: TrainingScenario,
    settings: Settings,
    revised_answer: str,
) -> None:
    """保存修改稿后再调用比较服务，失败时不丢失任何一版答案。"""

    st.session_state.revised_answer = revised_answer
    try:
        _, validated_revision = validate_revision_answers(
            st.session_state.initial_answer,
            revised_answer,
        )
    except TrainingInputError as error:
        st.session_state.revision_request_status = "idle"
        st.session_state.revision_error = str(error)
        return
    fingerprint = _request_fingerprint(
        scenario.id,
        st.session_state.initial_answer.strip(),
        st.session_state.hint,
        revised_answer.strip(),
    )

    _save_response_safe("divergent", "revision", validated_revision)
    _log_event_safe("divergent", "revision", "revision_submission")

    if not settings.api_configured:
        st.session_state.revision_error = (
            "尚未配置DeepSeek API。请先完成.env配置并重新启动Streamlit。"
        )
        return
    if st.session_state.revision_in_flight:
        st.session_state.revision_error = "正在比较修改前后的回答，请稍候。"
        return
    if (
        st.session_state.revision_request_status == "success"
        and st.session_state.revision_request_fingerprint == fingerprint
        and st.session_state.revision_analysis is not None
    ):
        st.session_state.training_step = "revision_feedback"
        st.rerun()
    if (
        st.session_state.revision_request_status == "failed"
        and st.session_state.revision_request_fingerprint == fingerprint
    ):
        return

    st.session_state.revision_in_flight = True
    st.session_state.revision_request_fingerprint = fingerprint
    st.session_state.revision_request_status = "in_progress"
    st.session_state.revision_error = ""
    try:
        with st.spinner("正在比较修改前后的变化，请稍候……"):
            analysis = analyze_revision(
                scenario,
                st.session_state.initial_answer,
                st.session_state.hint,
                revised_answer,
                config=settings,
            )
    except TrainingInputError as error:
        st.session_state.revision_request_status = "idle"
        st.session_state.revision_error = str(error)
    except (DeepSeekConfigError, DeepSeekConnectionError) as error:
        st.session_state.revision_request_status = "failed"
        st.session_state.revision_error = str(error)
    except Exception:
        st.session_state.revision_request_status = "failed"
        st.session_state.revision_error = (
            "本次比较暂时没有完成，请稍后重试。修改后的回答已经保留。"
        )
    else:
        st.session_state.revision_analysis = analysis
        st.session_state.revision_request_status = "success"
        st.session_state.training_step = "revision_feedback"
        _save_analysis_safe(
            "divergent", "divergent_revision", analysis
        )
        _complete_stage_instance_safe("divergent")
        _log_event_safe("divergent", "revision", "stage_complete")
    finally:
        st.session_state.revision_in_flight = False

    if st.session_state.revision_request_status == "success":
        st.rerun()


def _render_initial_feedback(
    scenario: TrainingScenario,
    settings: Settings,
) -> None:
    analysis = st.session_state.initial_analysis
    if not isinstance(analysis, InitialAnalysis):
        st.error("首次反馈记录不存在，请重新开始本情境。")
        return

    st.caption("第1关 · 第一次反馈")
    st.title("看看已经想到的内容")
    if analysis.used_fallback:
        st.warning(
            "本次结构化反馈不完整，已启用安全备用提示；你的原回答仍已保留。"
        )

    st.subheader("你已经想到的内容")
    _show_text_items(
        analysis.mentioned_concepts,
        "暂未从原文中识别出可直接展示的概念，但你的完整回答已保留。",
    )
    if analysis.identified_perspectives:
        st.subheader("已经涉及的思考角度")
        _show_text_items(analysis.identified_perspectives, "")

    st.subheader("做得不错的地方")
    st.text(analysis.strength)
    st.subheader("可以继续扩展的方向")
    st.text(analysis.growth_point)
    st.subheader("给你一个提示")
    st.info(analysis.hint)
    st.text(analysis.encouragement)

    with st.form("revision_answer_form", clear_on_submit=False):
        revised_answer = st.text_area(
            "根据提示，再补充或调整你的联想。",
            key="revised_answer_draft",
            height=210,
            max_chars=MAX_ANSWER_LENGTH,
        )
        submitted = st.form_submit_button(
            "完成修改",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.revision_in_flight,
        )

    if submitted:
        _handle_revision_submission(
            scenario,
            settings,
            revised_answer,
        )

    if st.session_state.revision_error:
        st.error(st.session_state.revision_error)
    if st.session_state.revision_request_status == "failed":
        st.caption(
            "如需重试，请先解除本次失败锁，再点击“完成修改”。"
        )
        if st.button(
            "允许重新提交修改",
            key="retry_revision_analysis",
            use_container_width=True,
        ):
            st.session_state.revision_request_status = "idle"
            st.session_state.revision_request_fingerprint = ""
            st.session_state.revision_error = ""
            st.rerun()


def _render_revision_feedback(scenario: TrainingScenario) -> None:
    del scenario
    analysis = st.session_state.revision_analysis
    if not isinstance(analysis, RevisionAnalysis):
        st.error("修改反馈记录不存在，请重新开始本情境。")
        return

    st.caption("第1关 · 修改反馈")
    st.title("你完成了一次思考与修改")
    if analysis.used_fallback:
        st.warning(
            "本次结构化比较不完整，页面使用了安全备用反馈；两版回答都已保留。"
        )

    st.subheader("初始回答")
    st.text(st.session_state.initial_answer)
    st.subheader("修改后回答")
    st.text(st.session_state.revised_answer)

    st.subheader("新增加的内容")
    _show_text_items(
        analysis.newly_added_content,
        "暂未识别到能够从原文核实的新增内容。",
    )
    st.subheader("新增加的思考角度")
    _show_text_items(
        analysis.newly_added_perspectives,
        "暂未识别到能够从原文核实的新增角度。",
    )
    st.subheader("前后变化")
    st.text(analysis.change_summary)
    st.subheader("还可以继续改进的一点")
    st.text(analysis.remaining_growth_point)
    st.success(analysis.encouragement)

    st.info(
        "这是一份学习过程反馈，不是正式的心理测量或创造力鉴定结果。"
    )

    left_column, middle_column, right_column = st.columns(3)
    with left_column:
        restart = st.button(
            "重新练习本情境",
            key="restart_scenario",
            use_container_width=True,
        )
    with middle_column:
        enter_logic = st.button(
            "进入第二关：逻辑链推演",
            key="enter_logic_training",
            type="primary",
            use_container_width=True,
        )
    with right_column:
        return_home = st.button(
            "返回首页",
            key="return_home",
            use_container_width=True,
        )

    if restart:
        try:
            current_scenario = load_apple_browning_scenario()
        except ScenarioLoadError as error:
            st.error(str(error))
        else:
            _reset_training_state(
                page="training",
                scenario=current_scenario,
            )
            _abandon_stage_instance_safe("divergent")
            st.rerun()
    if enter_logic:
        _reset_logic_training_state(
            page="logic_training",
            scenario=st.session_state.current_scenario,
        )
        st.rerun()
    if return_home:
        st.session_state.current_page = "home"
        st.rerun()


def _render_logic_intro(scenario: TrainingScenario) -> None:
    st.caption("第2关 · 逻辑链推演")
    st.title("把零散想法组织成逻辑链")
    st.subheader("当前科学情境")
    st.write(scenario.phenomenon)

    previous_answer = _previous_student_answer()
    if previous_answer:
        st.subheader("这是你上一关自己想到的内容：")
        st.text(previous_answer)
    else:
        st.info("你还没有完成概念联想训练，也可以直接尝试构建逻辑链。")

    st.subheader("你的任务")
    st.write(scenario.logic_chain_task)
    st.write(scenario.logic_chain_instruction)
    st.subheader("书写格式示例")
    st.code(scenario.logic_chain_example_format, language=None)
    st.warning("示例只表示书写格式，不是本题答案。")

    if st.button(
        "开始构建逻辑链",
        key="begin_logic_chain",
        type="primary",
        use_container_width=True,
    ):
        _start_stage_instance_safe("logic")
        st.session_state.logic_training_step = "initial_answer"
        st.rerun()


def _render_logic_recovery_controls(
    scenario: TrainingScenario,
    *,
    key_prefix: str,
) -> None:
    """为异常会话状态提供明确恢复路径。"""

    restart_column, home_column = st.columns(2)
    with restart_column:
        restart = st.button(
            "重新开始第二关",
            key=f"{key_prefix}_restart",
            use_container_width=True,
        )
    with home_column:
        return_home = st.button(
            "返回首页",
            key=f"{key_prefix}_home",
            use_container_width=True,
        )
    if restart:
        _reset_logic_training_state(
            page="logic_training",
            scenario=scenario,
        )
        _abandon_stage_instance_safe("logic")
        st.rerun()
    if return_home:
        st.session_state.current_page = "home"
        st.rerun()


def _handle_logic_initial_submission(
    scenario: TrainingScenario,
    settings: Settings,
    student_chain: str,
) -> None:
    """保存并本地解析原文，再进行一次受锁保护的结构化分析。"""

    st.session_state.logic_initial_chain = student_chain
    try:
        parsed = validate_logic_chain_input(student_chain)
    except (LogicChainParseError, ConvergentInputError) as error:
        st.session_state.logic_initial_parsed = None
        st.session_state.logic_initial_error = str(error)
        st.session_state.logic_initial_request_status = "idle"
        return
    st.session_state.logic_initial_parsed = parsed

    _save_response_safe("logic", "initial", student_chain)
    _log_event_safe("logic", "initial", "first_submission")

    fingerprint = _request_fingerprint(scenario.id, student_chain.strip())
    if st.session_state.logic_initial_in_flight:
        st.session_state.logic_initial_error = "正在分析这条逻辑链，请稍候。"
        return
    if (
        st.session_state.logic_initial_request_status == "success"
        and st.session_state.logic_initial_request_fingerprint == fingerprint
        and isinstance(
            st.session_state.logic_initial_analysis,
            LogicChainInitialAnalysis,
        )
    ):
        st.session_state.logic_training_step = "initial_feedback"
        st.rerun()
    if (
        st.session_state.logic_initial_request_status == "failed"
        and st.session_state.logic_initial_request_fingerprint == fingerprint
    ):
        return

    st.session_state.logic_initial_in_flight = True
    st.session_state.logic_initial_request_fingerprint = fingerprint
    st.session_state.logic_initial_request_status = "in_progress"
    st.session_state.logic_initial_error = ""
    try:
        with st.spinner("正在检查步骤和相邻连接，请稍候……"):
            analysis = analyze_initial_chain(
                scenario,
                student_chain,
                optional_concepts=_previous_verified_concepts(),
                config=settings,
            )
    except ConvergentInputError as error:
        st.session_state.logic_initial_request_status = "idle"
        st.session_state.logic_initial_error = str(error)
    except Exception:
        st.session_state.logic_initial_request_status = "failed"
        st.session_state.logic_initial_error = (
            "本次分析暂时没有完成，请稍后重试。"
            "你的逻辑链和本地解析结果已经保留。"
        )
    else:
        st.session_state.logic_initial_analysis = analysis
        st.session_state.logic_hint = analysis.hint
        st.session_state.logic_revised_chain_draft = student_chain
        st.session_state.logic_initial_request_status = "success"
        st.session_state.logic_training_step = "initial_feedback"
        _save_analysis_safe(
            "logic", "logic_chain_initial", analysis
        )
        _save_hint_safe("logic", 1, analysis.hint, analysis.growth_point)
        _log_event_safe(
            "logic",
            "initial",
            "hint_shown",
            hint_level=analysis.hint_level,
            hint_type=hint_type_for_module("logic"),
            difficulty_type=difficulty_type_for_analysis("logic", analysis),
        )
    finally:
        st.session_state.logic_initial_in_flight = False

    if st.session_state.logic_initial_request_status == "success":
        st.rerun()


def _render_logic_initial_answer(
    scenario: TrainingScenario,
    settings: Settings,
) -> None:
    st.caption("第2关 · 独立构建")
    st.title("写下你的第一版逻辑链")
    st.write(scenario.phenomenon)

    with st.form("logic_initial_form", clear_on_submit=False):
        student_chain = st.text_area(
            "请用箭头把你认为有关联的条件、过程和结果连接起来。",
            key="logic_initial_chain_draft",
            height=200,
            max_chars=MAX_LOGIC_CHAIN_CHARS,
            placeholder="请先写自己的想法，不需要寻找唯一标准答案。",
        )
        st.caption(
            "可以使用“→”或换行；至少写出"
            f"{scenario.minimum_steps}个步骤；每一个箭头都应该能解释。"
        )
        submitted = st.form_submit_button(
            "提交逻辑链",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.logic_initial_in_flight,
        )

    if submitted:
        _handle_logic_initial_submission(
            scenario,
            settings,
            student_chain,
        )

    if st.session_state.logic_initial_error:
        st.error(st.session_state.logic_initial_error)
    if st.session_state.logic_initial_request_status == "failed":
        st.caption("如需重试，请先解除本次失败锁，再重新提交逻辑链。")
        if st.button(
            "允许重新提交逻辑链",
            key="retry_logic_initial_failure",
            use_container_width=True,
        ):
            st.session_state.logic_initial_request_status = "idle"
            st.session_state.logic_initial_request_fingerprint = ""
            st.session_state.logic_initial_error = ""
            st.rerun()


def _handle_logic_revision_submission(
    scenario: TrainingScenario,
    settings: Settings,
    revised_chain: str,
) -> None:
    """保存修改稿、本地比较，再进行一次受锁保护的修改分析。"""

    st.session_state.logic_revised_chain = revised_chain
    try:
        revised_parsed = validate_logic_chain_input(
            revised_chain,
            answer_name="修改后逻辑链",
        )
        initial_parsed = validate_logic_chain_input(
            st.session_state.logic_initial_chain,
            answer_name="初始逻辑链",
        )
        comparison = compare_chains(initial_parsed, revised_parsed)
        if comparison.is_identical:
            raise ConvergentInputError(
                "修改后的逻辑链与初始逻辑链相同。请先补充、删减或调整一个步骤，"
                "再提交修改。"
            )
    except (LogicChainParseError, ConvergentInputError) as error:
        st.session_state.logic_revised_parsed = None
        st.session_state.logic_revision_error = str(error)
        st.session_state.logic_revision_request_status = "idle"
        return
    st.session_state.logic_revised_parsed = revised_parsed
    st.session_state.logic_comparison = comparison

    _save_response_safe("logic", "revision", revised_chain)
    _log_event_safe("logic", "revision", "revision_submission")

    fingerprint = _request_fingerprint(
        scenario.id,
        st.session_state.logic_initial_chain.strip(),
        st.session_state.logic_hint,
        revised_chain.strip(),
    )
    if st.session_state.logic_revision_in_flight:
        st.session_state.logic_revision_error = (
            "正在比较修改前后的逻辑链，请稍候。"
        )
        return
    if (
        st.session_state.logic_revision_request_status == "success"
        and st.session_state.logic_revision_request_fingerprint == fingerprint
        and isinstance(
            st.session_state.logic_revision_analysis,
            LogicChainRevisionAnalysis,
        )
    ):
        st.session_state.logic_training_step = "revision_feedback"
        st.rerun()
    if (
        st.session_state.logic_revision_request_status == "failed"
        and st.session_state.logic_revision_request_fingerprint == fingerprint
    ):
        return

    st.session_state.logic_revision_in_flight = True
    st.session_state.logic_revision_request_fingerprint = fingerprint
    st.session_state.logic_revision_request_status = "in_progress"
    st.session_state.logic_revision_error = ""
    try:
        with st.spinner("正在比较两版逻辑链的真实变化，请稍候……"):
            analysis = analyze_revised_chain(
                scenario,
                st.session_state.logic_initial_chain,
                st.session_state.logic_hint,
                revised_chain,
                config=settings,
            )
    except ConvergentInputError as error:
        st.session_state.logic_revision_request_status = "idle"
        st.session_state.logic_revision_error = str(error)
    except Exception:
        st.session_state.logic_revision_request_status = "failed"
        st.session_state.logic_revision_error = (
            "本次比较暂时没有完成，请稍后重试。"
            "两版逻辑链和本地比较结果已经保留。"
        )
    else:
        st.session_state.logic_revision_analysis = analysis
        st.session_state.logic_revision_request_status = "success"
        st.session_state.logic_training_step = "revision_feedback"
        _save_analysis_safe(
            "logic", "logic_chain_revision", analysis
        )
        _complete_stage_instance_safe("logic")
        _log_event_safe("logic", "revision", "stage_complete")
    finally:
        st.session_state.logic_revision_in_flight = False

    if st.session_state.logic_revision_request_status == "success":
        st.rerun()


def _render_logic_initial_feedback(
    scenario: TrainingScenario,
    settings: Settings,
) -> None:
    analysis = st.session_state.logic_initial_analysis
    parsed = st.session_state.logic_initial_parsed
    if not isinstance(analysis, LogicChainInitialAnalysis) or not isinstance(
        parsed,
        LogicChainParseResult,
    ):
        st.error("逻辑链反馈记录不存在，请重新开始本关。")
        _render_logic_recovery_controls(
            scenario,
            key_prefix="missing_logic_initial",
        )
        return

    st.caption("第2关 · 第一次反馈")
    st.title("检查其中一处连接")
    if analysis.used_fallback:
        st.warning(
            analysis.fallback_reason
            or "智能分析暂时不可用，已改用本地检查和备用提示。"
        )

    st.subheader("你的逻辑链")
    _show_parsed_chain(parsed)
    for warning in parsed.parse_warnings:
        st.warning(warning)

    st.subheader("链条结构观察")
    st.text(analysis.overall_observation)
    st.subheader("比较清楚的地方")
    st.text(analysis.strength)

    st.subheader("本轮重点检查的连接")
    focus = analysis.focus_link
    if (
        focus is not None
        and 0 <= focus.from_index < parsed.step_count
        and 0 <= focus.to_index < parsed.step_count
    ):
        from_text = parsed.steps[focus.from_index].text
        to_text = parsed.steps[focus.to_index].text
        st.text(
            f"第{focus.from_index + 1}步“{from_text}”"
            f" → 第{focus.to_index + 1}步“{to_text}”"
        )
        focus_review = next(
            (
                review
                for review in analysis.link_reviews
                if review.from_index == focus.from_index
                and review.to_index == focus.to_index
            ),
            None,
        )
        if focus_review is not None:
            st.text(focus_review.comment)
    else:
        st.text("当前还没有形成可检查的相邻连接。")

    st.subheader("给你一个提示")
    st.info(analysis.hint)

    with st.form("logic_revision_form", clear_on_submit=False):
        revised_chain = st.text_area(
            "根据这一条提示，修改你的逻辑链。",
            key="logic_revised_chain_draft",
            height=220,
            max_chars=MAX_LOGIC_CHAIN_CHARS,
        )
        submitted = st.form_submit_button(
            "提交修改后的逻辑链",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.logic_revision_in_flight,
        )

    if submitted:
        _handle_logic_revision_submission(
            scenario,
            settings,
            revised_chain,
        )

    if st.session_state.logic_revision_error:
        st.error(st.session_state.logic_revision_error)
    if st.session_state.logic_revision_request_status == "failed":
        st.caption("如需重试，请先解除本次失败锁，再提交修改稿。")
        if st.button(
            "允许重新提交修改稿",
            key="retry_logic_revision_failure",
            use_container_width=True,
        ):
            st.session_state.logic_revision_request_status = "idle"
            st.session_state.logic_revision_request_fingerprint = ""
            st.session_state.logic_revision_error = ""
            st.rerun()

    if analysis.used_fallback and analysis.fallback_reason:
        if st.button(
            "重新尝试智能分析",
            key="retry_logic_initial_analysis",
            use_container_width=True,
        ):
            st.session_state.logic_initial_request_status = "idle"
            st.session_state.logic_initial_request_fingerprint = ""
            st.session_state.logic_initial_analysis = None
            st.session_state.logic_initial_error = ""
            st.session_state.logic_initial_chain_draft = (
                st.session_state.logic_initial_chain
            )
            st.session_state.logic_training_step = "initial_answer"
            st.rerun()


def _render_logic_revision_feedback(scenario: TrainingScenario) -> None:
    analysis = st.session_state.logic_revision_analysis
    initial_parsed = st.session_state.logic_initial_parsed
    revised_parsed = st.session_state.logic_revised_parsed
    comparison = st.session_state.logic_comparison
    if (
        not isinstance(analysis, LogicChainRevisionAnalysis)
        or not isinstance(initial_parsed, LogicChainParseResult)
        or not isinstance(revised_parsed, LogicChainParseResult)
        or not isinstance(comparison, ChainComparison)
    ):
        st.error("逻辑链修改反馈记录不存在，请重新开始本关。")
        _render_logic_recovery_controls(
            scenario,
            key_prefix="missing_logic_revision",
        )
        return

    st.caption("第2关 · 修改反馈")
    st.title("你完成了一次逻辑链检查与修改")
    if analysis.used_fallback:
        st.warning(
            analysis.fallback_reason
            or "智能比较暂时不可用，已改用本地对比结果。"
        )

    st.subheader("初始逻辑链")
    st.text(initial_parsed.normalized_chain)
    st.subheader("修改后逻辑链")
    st.text(revised_parsed.normalized_chain)

    st.subheader("新增或调整的步骤")
    has_step_change = False
    for step in analysis.added_steps:
        st.text(f"新增：{step}")
        has_step_change = True
    for step in analysis.removed_or_changed_steps:
        st.text(f"删除或改写：{step}")
        has_step_change = True
    if not has_step_change:
        st.caption("没有识别到可从两版原文核实的新增或删除步骤。")

    st.subheader("箭头或顺序发生的变化")
    st.text(analysis.change_summary)

    st.subheader("哪一处连接变得更清楚")
    if analysis.improved_links:
        for link in analysis.improved_links:
            if (
                0 <= link.from_index < revised_parsed.step_count
                and 0 <= link.to_index < revised_parsed.step_count
            ):
                st.text(
                    f"第{link.from_index + 1}步"
                    f"“{revised_parsed.steps[link.from_index].text}”"
                    f" → 第{link.to_index + 1}步"
                    f"“{revised_parsed.steps[link.to_index].text}”"
                )
                st.text(link.comment)
    else:
        st.caption("暂未从两版文字中确认某一处连接已经变得更清楚。")

    st.subheader("仍可继续思考的一点")
    st.text(analysis.remaining_growth_point)
    st.success(analysis.encouragement)
    st.info(
        "这是一份学习过程反馈，不是正式的心理测量或聚合思维能力鉴定。"
    )

    first_column, second_column = st.columns(2)
    with first_column:
        restart_logic = st.button(
            "重新练习本关",
            key="restart_logic_training",
            use_container_width=True,
        )
    with second_column:
        return_first = st.button(
            "返回第一关",
            key="return_first_training",
            use_container_width=True,
        )

    third_column, fourth_column = st.columns(2)
    with third_column:
        enter_question = st.button(
            "进入第三关：科学问题提出",
            key="enter_question_training",
            type="primary",
            use_container_width=True,
        )
    with fourth_column:
        return_home = st.button(
            "返回首页",
            key="logic_return_home",
            use_container_width=True,
        )

    if enter_question:
        _reset_question_training_state(
            page="question_training",
            scenario=st.session_state.current_scenario,
        )
        st.rerun()
    if return_home:
        st.session_state.current_page = "home"
        st.rerun()

    if analysis.used_fallback and analysis.fallback_reason:
        if st.button(
            "重新尝试修改对比",
            key="retry_logic_revision_analysis",
            use_container_width=True,
        ):
            st.session_state.logic_revision_request_status = "idle"
            st.session_state.logic_revision_request_fingerprint = ""
            st.session_state.logic_revision_analysis = None
            st.session_state.logic_revision_error = ""
            st.session_state.logic_revised_chain_draft = (
                st.session_state.logic_revised_chain
            )
            st.session_state.logic_training_step = "initial_feedback"
            st.rerun()

    if restart_logic:
        _reset_logic_training_state(
            page="logic_training",
            scenario=scenario,
        )
        _abandon_stage_instance_safe("logic")
        st.rerun()
    if return_first:
        st.session_state.current_page = "training"
        st.rerun()
    if return_home:
        st.session_state.current_page = "home"
        st.rerun()


def _render_logic_training(settings: Settings) -> None:
    scenario = st.session_state.current_scenario
    if not isinstance(scenario, TrainingScenario):
        try:
            scenario = load_apple_browning_scenario()
        except ScenarioLoadError as error:
            st.error(str(error))
            if st.button("返回首页", key="logic_error_return_home"):
                st.session_state.current_page = "home"
                st.rerun()
            return
        st.session_state.current_scenario = scenario

    step = st.session_state.logic_training_step
    if step != "intro":
        _resume_stage_instance_safe("logic")
    if step == "intro":
        _render_logic_intro(scenario)
    elif step == "initial_answer":
        _render_logic_initial_answer(scenario, settings)
    elif step == "initial_feedback":
        _render_logic_initial_feedback(scenario, settings)
    elif step == "revision_feedback":
        _render_logic_revision_feedback(scenario)
    else:
        st.error("第二关训练步骤状态不正确，请返回首页后重新开始。")
        _render_logic_recovery_controls(
            scenario,
            key_prefix="invalid_logic_step",
        )


def _render_question_intro(scenario: TrainingScenario) -> None:
    st.caption("第3关 · 科学问题提出")
    st.title("提出一个你真正想研究的问题")
    st.subheader("当前科学情境")
    st.write(scenario.phenomenon)

    concepts = _previous_verified_concepts()
    if concepts:
        st.subheader("这是你在上一关联想到的概念：")
        _show_text_items(concepts, "")

    logic_chain = _previous_logic_chain()
    if logic_chain:
        st.subheader("这是你上一关构建的逻辑链：")
        st.text(logic_chain)

    st.subheader("你的任务")
    st.write(scenario.question_task)
    st.write(scenario.question_instruction)

    if scenario.question_requirements:
        st.subheader("问题基本要求")
        for req in scenario.question_requirements:
            st.text(f"• {req}")

    st.info("系统不会直接替你生成问题，请先独立思考。")

    if st.button(
        "开始提出问题",
        key="begin_question",
        type="primary",
        use_container_width=True,
    ):
        _start_stage_instance_safe("question")
        st.session_state.question_training_step = "initial_answer"
        st.rerun()


def _handle_question_initial_submission(
    scenario: TrainingScenario,
    settings: Settings,
    student_question: str,
) -> None:
    st.session_state.question_initial = student_question
    try:
        parsed = validate_question_input(student_question)
    except (QuestionParseError, QuestionInputError) as error:
        st.session_state.question_initial_parsed = None
        st.session_state.question_initial_error = str(error)
        st.session_state.question_initial_request_status = "idle"
        return
    st.session_state.question_initial_parsed = parsed

    _save_response_safe("question", "initial", student_question)
    _log_event_safe("question", "initial", "first_submission")

    fingerprint = _request_fingerprint(scenario.id, student_question.strip())
    if st.session_state.question_initial_in_flight:
        st.session_state.question_initial_error = "正在分析这个问题，请稍候。"
        return
    if (
        st.session_state.question_initial_request_status == "success"
        and st.session_state.question_initial_request_fingerprint == fingerprint
        and isinstance(
            st.session_state.question_initial_analysis,
            QuestionInitialAnalysis,
        )
    ):
        st.session_state.question_training_step = "initial_feedback"
        st.rerun()
    if (
        st.session_state.question_initial_request_status == "failed"
        and st.session_state.question_initial_request_fingerprint == fingerprint
    ):
        return

    st.session_state.question_initial_in_flight = True
    st.session_state.question_initial_request_fingerprint = fingerprint
    st.session_state.question_initial_request_status = "in_progress"
    st.session_state.question_initial_error = ""
    try:
        with st.spinner("正在分析你的问题，请稍候……"):
            analysis = analyze_initial_question(
                scenario,
                student_question,
                optional_concepts=_previous_verified_concepts(),
                optional_logic_chain=_previous_logic_chain(),
                config=settings,
            )
    except QuestionInputError as error:
        st.session_state.question_initial_request_status = "idle"
        st.session_state.question_initial_error = str(error)
    except Exception:
        st.session_state.question_initial_request_status = "failed"
        st.session_state.question_initial_error = (
            "本次分析暂时没有完成，请稍后重试。"
            "你的问题和本地解析结果已经保留。"
        )
    else:
        st.session_state.question_initial_analysis = analysis
        st.session_state.question_hint = analysis.hint
        st.session_state.question_revised_draft = student_question
        st.session_state.question_initial_request_status = "success"
        st.session_state.question_training_step = "initial_feedback"
        _save_analysis_safe(
            "question", "question_initial", analysis
        )
        _save_hint_safe("question", 1, analysis.hint, analysis.growth_point)
        _log_event_safe(
            "question",
            "initial",
            "hint_shown",
            hint_level=analysis.hint_level,
            hint_type=hint_type_for_module("question"),
            difficulty_type=difficulty_type_for_analysis(
                "question", analysis
            ),
        )
    finally:
        st.session_state.question_initial_in_flight = False

    if st.session_state.question_initial_request_status == "success":
        st.rerun()


def _render_question_initial_answer(
    scenario: TrainingScenario,
    settings: Settings,
) -> None:
    st.caption("第3关 · 独立提出")
    st.title("写下你的第一个科学问题")
    st.write(scenario.phenomenon)

    with st.form("question_initial_form", clear_on_submit=False):
        student_question = st.text_area(
            "根据这个现象，你最想研究的科学问题是什么？",
            key="question_initial_draft",
            height=180,
            max_chars=MAX_QUESTION_CHARS,
            placeholder="本轮只允许提交一个主要问题。",
        )
        submitted = st.form_submit_button(
            "提交我的问题",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.question_initial_in_flight,
        )

    if submitted:
        _handle_question_initial_submission(
            scenario, settings, student_question
        )

    if st.session_state.question_initial_error:
        st.error(st.session_state.question_initial_error)
    if st.session_state.question_initial_request_status == "failed":
        st.caption("如需重试，请先解除本次失败锁，再重新提交问题。")
        if st.button(
            "允许重新提交问题",
            key="retry_question_initial_failure",
            use_container_width=True,
        ):
            st.session_state.question_initial_request_status = "idle"
            st.session_state.question_initial_request_fingerprint = ""
            st.session_state.question_initial_error = ""
            st.rerun()


def _handle_question_revision_submission(
    scenario: TrainingScenario,
    settings: Settings,
    revised_question: str,
) -> None:
    st.session_state.question_revised = revised_question
    try:
        revised_parsed = validate_question_input(
            revised_question,
            answer_name="修改后问题",
        )
        initial_parsed = validate_question_input(
            st.session_state.question_initial,
            answer_name="初始问题",
        )
        comparison = compare_questions(
            st.session_state.question_initial,
            revised_question,
        )
        if comparison.is_identical:
            raise QuestionInputError(
                "修改后的问题与初始问题相同。请先补充、删减或调整内容，"
                "再提交修改。"
            )
    except (QuestionParseError, QuestionInputError) as error:
        st.session_state.question_revised_parsed = None
        st.session_state.question_revision_error = str(error)
        st.session_state.question_revision_request_status = "idle"
        return
    st.session_state.question_revised_parsed = revised_parsed
    st.session_state.question_comparison = comparison

    _save_response_safe("question", "revision", revised_question)
    _log_event_safe("question", "revision", "revision_submission")

    fingerprint = _request_fingerprint(
        scenario.id,
        st.session_state.question_initial.strip(),
        st.session_state.question_hint,
        revised_question.strip(),
    )
    if st.session_state.question_revision_in_flight:
        st.session_state.question_revision_error = (
            "正在比较修改前后的问题，请稍候。"
        )
        return
    if (
        st.session_state.question_revision_request_status == "success"
        and st.session_state.question_revision_request_fingerprint == fingerprint
        and isinstance(
            st.session_state.question_revision_analysis,
            QuestionRevisionAnalysis,
        )
    ):
        st.session_state.question_training_step = "revision_feedback"
        st.rerun()
    if (
        st.session_state.question_revision_request_status == "failed"
        and st.session_state.question_revision_request_fingerprint == fingerprint
    ):
        return

    st.session_state.question_revision_in_flight = True
    st.session_state.question_revision_request_fingerprint = fingerprint
    st.session_state.question_revision_request_status = "in_progress"
    st.session_state.question_revision_error = ""
    try:
        with st.spinner("正在比较两版问题的真实变化，请稍候……"):
            analysis = analyze_revised_question(
                scenario,
                st.session_state.question_initial,
                st.session_state.question_hint,
                revised_question,
                config=settings,
            )
    except QuestionInputError as error:
        st.session_state.question_revision_request_status = "idle"
        st.session_state.question_revision_error = str(error)
    except Exception:
        st.session_state.question_revision_request_status = "failed"
        st.session_state.question_revision_error = (
            "本次比较暂时没有完成，请稍后重试。"
            "两版问题和本地比较结果已经保留。"
        )
    else:
        st.session_state.question_revision_analysis = analysis
        st.session_state.question_revision_request_status = "success"
        st.session_state.question_training_step = "revision_feedback"
        _save_analysis_safe(
            "question", "question_revision", analysis
        )
        _complete_stage_instance_safe("question")
        _log_event_safe("question", "revision", "stage_complete")
    finally:
        st.session_state.question_revision_in_flight = False

    if st.session_state.question_revision_request_status == "success":
        st.rerun()


def _render_question_initial_feedback(
    scenario: TrainingScenario,
    settings: Settings,
) -> None:
    analysis = st.session_state.question_initial_analysis
    parsed = st.session_state.question_initial_parsed
    if not isinstance(analysis, QuestionInitialAnalysis) or not isinstance(
        parsed, QuestionParseResult
    ):
        st.error("问题反馈记录不存在，请重新开始本关。")
        return

    st.caption("第3关 · 第一次反馈")
    st.title("看看你的问题")
    if analysis.used_fallback:
        st.warning(
            analysis.fallback_reason
            or "智能分析暂时不可用，已改用本地检查和备用提示。"
        )

    st.subheader("你的问题")
    st.text(parsed.normalized_text)
    for warning in parsed.parse_warnings:
        st.warning(warning)

    st.subheader("做得较好的地方")
    st.text(analysis.strength)

    if parsed.possible_condition_words:
        st.caption(
            f"识别到的相关词汇："
            f"条件/比较：{'、'.join(parsed.possible_condition_words)}"
        )
    if parsed.possible_observation_words:
        st.caption(
            f"观察相关：{'、'.join(parsed.possible_observation_words)}"
        )

    st.subheader("本轮重点改进方向")
    focus_labels = {
        "relevance": "相关性",
        "specificity": "具体性",
        "testability": "可验证性",
        "variable_clarity": "变量清晰度",
        "exploration": "探索性",
        "expression": "表达",
    }
    st.text(
        f"重点关注：{focus_labels.get(analysis.focus_dimension, analysis.focus_dimension)}"
    )
    st.text(analysis.growth_point)

    st.subheader("给你一个提示")
    st.info(analysis.hint)

    with st.form("question_revision_form", clear_on_submit=False):
        revised_question = st.text_area(
            "根据这一条提示，修改你的问题。",
            key="question_revised_draft",
            height=180,
            max_chars=MAX_QUESTION_CHARS,
        )
        submitted = st.form_submit_button(
            "提交修改后的问题",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.question_revision_in_flight,
        )

    if submitted:
        _handle_question_revision_submission(
            scenario, settings, revised_question
        )

    if st.session_state.question_revision_error:
        st.error(st.session_state.question_revision_error)
    if st.session_state.question_revision_request_status == "failed":
        st.caption("如需重试，请先解除本次失败锁，再提交修改稿。")
        if st.button(
            "允许重新提交修改稿",
            key="retry_question_revision_failure",
            use_container_width=True,
        ):
            st.session_state.question_revision_request_status = "idle"
            st.session_state.question_revision_request_fingerprint = ""
            st.session_state.question_revision_error = ""
            st.rerun()


def _render_question_revision_feedback(
    scenario: TrainingScenario,
) -> None:
    analysis = st.session_state.question_revision_analysis
    initial_parsed = st.session_state.question_initial_parsed
    revised_parsed = st.session_state.question_revised_parsed
    if (
        not isinstance(analysis, QuestionRevisionAnalysis)
        or not isinstance(initial_parsed, QuestionParseResult)
        or not isinstance(revised_parsed, QuestionParseResult)
    ):
        st.error("问题修改反馈记录不存在，请重新开始本关。")
        return

    st.caption("第3关 · 修改反馈")
    st.title("你完成了一次问题修改")
    if analysis.used_fallback:
        st.warning(
            analysis.fallback_reason
            or "智能比较暂时不可用，已改用本地对比结果。"
        )

    st.subheader("初始问题")
    st.text(initial_parsed.normalized_text)
    st.subheader("修改后问题")
    st.text(revised_parsed.normalized_text)

    st.subheader("真实变化")
    if analysis.detected_changes:
        for change in analysis.detected_changes:
            change_labels = {
                "added_condition": "加入了新条件",
                "added_observation": "加入了新观察",
                "narrowed_scope": "缩小了范围",
                "clarified_object": "明确了对象",
                "changed_relationship": "改变了关系",
                "improved_expression": "改进了表达",
                "removed_irrelevant_content": "删除了无关内容",
                "no_substantive_change": "无实质变化",
            }
            label = change_labels.get(change.change_type, change.change_type)
            st.text(f"{label}：{change.description}")
    else:
        st.text(
            analysis.change_summary
            or "本次没有从两版问题的原文中确认出可核实的变化；"
            "你的两版问题都已保留。"
        )

    st.subheader("哪些方面更清楚")
    if analysis.improved_dimensions:
        dim_labels = {
            "relevance": "相关性",
            "specificity": "具体性",
            "testability": "可验证性",
            "variable_clarity": "变量清晰度",
            "exploration": "探索性",
            "expression": "表达",
        }
        for dim in analysis.improved_dimensions:
            st.text(f"• {dim_labels.get(dim, dim)}")
    else:
        st.caption("暂未确认某一方面已经明显改善。")

    st.subheader("仍可继续思考的一点")
    st.text(analysis.remaining_growth_point)
    st.success(analysis.encouragement)

    st.info(
        "这是一份学习过程反馈，不是正式的创造力测量或心理鉴定结果。"
    )

    if st.button(
        "查看三关训练总结",
        key="show_summary",
        type="primary",
        use_container_width=True,
    ):
        st.session_state.question_training_step = "summary"
        st.rerun()

    col1, col2, col3 = st.columns(3)
    with col1:
        if st.button(
            "重新练习本关",
            key="restart_question_training",
            use_container_width=True,
        ):
            _reset_question_training_state(
                page="question_training",
                scenario=scenario,
            )
            _abandon_stage_instance_safe("question")
            st.rerun()
    with col2:
        if st.button(
            "返回第二关",
            key="return_logic_training",
            use_container_width=True,
        ):
            st.session_state.current_page = "logic_training"
            st.rerun()
    with col3:
        if st.button(
            "返回首页",
            key="question_return_home",
            use_container_width=True,
        ):
            st.session_state.current_page = "home"
            st.rerun()


def _get_transfer_scenario() -> TransferScenario | None:
    scenario = st.session_state.transfer_scenario
    if isinstance(scenario, TransferScenario):
        return scenario
    try:
        scenario = load_transfer_scenario()
    except TransferScenarioLoadError as error:
        st.error(str(error))
        return None
    st.session_state.transfer_scenario = scenario
    return scenario


def _start_transfer_stage(stage: str) -> None:
    _start_stage_instance_safe(
        "transfer",
        restart=stage != "concept",
        stage=stage,
    )


def _save_transfer_result_safe(scenario: TransferScenario) -> bool:
    if not _persist_enabled():
        return True
    session_id = st.session_state.session_id
    if not session_id:
        return True
    try:
        db = _get_db()
        if db is None:
            return False
        db.save_transfer_result(
            session_id,
            st.session_state.transfer_concept,
            st.session_state.transfer_logic,
            st.session_state.transfer_question,
            {
                "status": "completed",
                "scenario_id": scenario.id,
                "scenario_status": scenario.status,
            },
        )
        return True
    except Exception:
        return False


def _handle_transfer_concept_submission(
    scenario: TransferScenario,
    answer: str,
) -> None:
    try:
        validated = validate_transfer_concept(answer)
    except TrainingInputError as error:
        st.session_state.transfer_error = str(error)
        return
    st.session_state.transfer_concept = validated
    st.session_state.transfer_error = ""
    _save_response_safe("transfer", "concept", validated)
    _log_event_safe("transfer", "concept", "first_submission")
    _complete_stage_instance_safe("transfer")
    _log_event_safe("transfer", "concept", "stage_complete")
    st.session_state.transfer_step = "logic_intro"
    st.rerun()


def _handle_transfer_logic_submission(
    scenario: TransferScenario,
    chain: str,
) -> None:
    try:
        validated = validate_transfer_logic(chain)
    except ConvergentInputError as error:
        st.session_state.transfer_error = str(error)
        return
    validated_text = validated.raw_text
    st.session_state.transfer_logic = validated_text
    st.session_state.transfer_error = ""
    _save_response_safe("transfer", "logic", validated_text)
    _log_event_safe("transfer", "logic", "first_submission")
    _complete_stage_instance_safe("transfer")
    _log_event_safe("transfer", "logic", "stage_complete")
    st.session_state.transfer_step = "question_intro"
    st.rerun()


def _handle_transfer_question_submission(
    scenario: TransferScenario,
    question: str,
) -> None:
    try:
        validated = validate_transfer_question(question)
    except (QuestionParseError, QuestionInputError) as error:
        st.session_state.transfer_error = str(error)
        return
    validated_text = validated.normalized_text
    st.session_state.transfer_question = validated_text
    st.session_state.transfer_error = ""
    _save_response_safe("transfer", "question", validated_text)
    _log_event_safe("transfer", "question", "first_submission")
    _complete_stage_instance_safe("transfer")
    _log_event_safe("transfer", "question", "stage_complete")
    if not _save_transfer_result_safe(scenario):
        st.session_state.transfer_error = (
            "迁移结果保存未完成，请稍后重试。你的三项回答已经保留。"
        )
        return
    _mark_session_completed()
    st.session_state.transfer_step = "complete"
    st.rerun()


def _render_transfer_intro(scenario: TransferScenario) -> None:
    st.caption("新情境挑战 · 无AI迁移任务")
    st.title(scenario.title)
    st.warning("本任务不提供AI帮助，请独立完成。")
    st.caption(scenario.notes)
    st.subheader("观察到的现象")
    st.write(scenario.phenomenon)
    st.subheader("本任务包含三项内容")
    st.text("1. 概念联想")
    st.text("2. 逻辑链推演")
    st.text("3. 科学问题提出")
    st.info(
        "本任务用于观察独立迁移过程，不提供提示、答案、评价或自动改写。"
    )
    if st.button(
        "开始迁移任务",
        key="begin_transfer",
        type="primary",
        use_container_width=True,
    ):
        _start_transfer_stage("concept")
        st.session_state.transfer_step = "concept"
        st.rerun()


def _render_transfer_concept(scenario: TransferScenario) -> None:
    st.caption("迁移任务 · 概念联想")
    st.title("先独立写下你的联想")
    st.write(scenario.phenomenon)
    with st.form("transfer_concept_form", clear_on_submit=False):
        answer = st.text_area(
            scenario.concept_task,
            key="transfer_concept_draft",
            height=190,
            max_chars=MAX_ANSWER_LENGTH,
        )
        submitted = st.form_submit_button(
            "提交概念联想",
            type="primary",
            use_container_width=True,
        )
    if submitted:
        _handle_transfer_concept_submission(scenario, answer)
    if st.session_state.transfer_error:
        st.error(st.session_state.transfer_error)


def _render_transfer_logic_intro(scenario: TransferScenario) -> None:
    st.caption("迁移任务 · 逻辑链推演")
    st.title("把想法组织成逻辑链")
    if st.session_state.transfer_concept:
        st.subheader("你写下的概念联想")
        st.text(st.session_state.transfer_concept)
    st.subheader("你的任务")
    st.write(scenario.logic_chain_task)
    st.write(scenario.logic_chain_instruction)
    st.code(scenario.logic_chain_example_format, language=None)
    st.warning("示例只表示书写格式，不是本题答案。")
    if st.button(
        "开始逻辑链推演",
        key="begin_transfer_logic",
        type="primary",
        use_container_width=True,
    ):
        _start_transfer_stage("logic")
        st.session_state.transfer_step = "logic"
        st.rerun()


def _render_transfer_logic(scenario: TransferScenario) -> None:
    st.caption("迁移任务 · 逻辑链推演")
    st.title("独立构建你的逻辑链")
    st.write(scenario.phenomenon)
    with st.form("transfer_logic_form", clear_on_submit=False):
        chain = st.text_area(
            scenario.logic_chain_task,
            key="transfer_logic_draft",
            height=210,
            max_chars=MAX_LOGIC_CHAIN_CHARS,
        )
        st.caption(
            "可以使用“→”或换行；至少写出"
            f"{scenario.minimum_steps}个步骤。"
        )
        submitted = st.form_submit_button(
            "提交逻辑链",
            type="primary",
            use_container_width=True,
        )
    if submitted:
        _handle_transfer_logic_submission(scenario, chain)
    if st.session_state.transfer_error:
        st.error(st.session_state.transfer_error)


def _render_transfer_question_intro(scenario: TransferScenario) -> None:
    st.caption("迁移任务 · 科学问题提出")
    st.title("独立提出你的科学问题")
    if st.session_state.transfer_concept:
        st.subheader("你写下的概念联想")
        st.text(st.session_state.transfer_concept)
    if st.session_state.transfer_logic:
        st.subheader("你写下的逻辑链")
        st.text(st.session_state.transfer_logic)
    st.subheader("你的任务")
    st.write(scenario.question_task)
    st.write(scenario.question_instruction)
    if scenario.question_requirements:
        st.subheader("问题基本要求")
        for requirement in scenario.question_requirements:
            st.text(f"• {requirement}")
    if st.button(
        "开始科学问题提出",
        key="begin_transfer_question",
        type="primary",
        use_container_width=True,
    ):
        _start_transfer_stage("question")
        st.session_state.transfer_step = "question"
        st.rerun()


def _render_transfer_question(scenario: TransferScenario) -> None:
    st.caption("迁移任务 · 科学问题提出")
    st.title("独立写下你的科学问题")
    st.write(scenario.phenomenon)
    with st.form("transfer_question_form", clear_on_submit=False):
        question = st.text_area(
            scenario.question_task,
            key="transfer_question_draft",
            height=190,
            max_chars=MAX_QUESTION_CHARS,
        )
        submitted = st.form_submit_button(
            "提交科学问题",
            type="primary",
            use_container_width=True,
        )
    if submitted:
        _handle_transfer_question_submission(scenario, question)
    if st.session_state.transfer_error:
        st.error(st.session_state.transfer_error)


def _render_transfer_complete(scenario: TransferScenario) -> None:
    st.caption("新情境挑战 · 完成")
    st.title("迁移任务完成")
    st.success("三关训练和新情境挑战已完整完成。")
    st.info(
        "本任务不提供AI帮助，也不生成创造力分数或能力鉴定结果。"
    )
    st.subheader("你独立完成的三项任务")
    st.text("1. 概念联想")
    st.text("2. 逻辑链推演")
    st.text("3. 科学问题提出")
    if st.button(
        "返回首页",
        key="transfer_return_home",
        type="primary",
        use_container_width=True,
    ):
        st.session_state.current_page = "home"
        st.rerun()


def _render_transfer(settings: Settings) -> None:
    del settings
    scenario = _get_transfer_scenario()
    if scenario is None:
        if st.button("返回首页", key="transfer_error_home"):
            st.session_state.current_page = "home"
            st.rerun()
        return

    step = st.session_state.transfer_step
    if step in {"concept", "logic", "question"}:
        _resume_stage_instance_safe("transfer")
    if step == "intro":
        _render_transfer_intro(scenario)
    elif step == "concept":
        _render_transfer_concept(scenario)
    elif step == "logic_intro":
        _render_transfer_logic_intro(scenario)
    elif step == "logic":
        _render_transfer_logic(scenario)
    elif step == "question_intro":
        _render_transfer_question_intro(scenario)
    elif step == "question":
        _render_transfer_question(scenario)
    elif step == "complete":
        _render_transfer_complete(scenario)
    else:
        st.error("迁移任务状态不正确，请返回首页后重新开始。")
        if st.button("返回首页", key="transfer_invalid_home"):
            st.session_state.current_page = "home"
            st.rerun()


def _render_training_summary(
    scenario: TrainingScenario,
) -> None:
    del scenario
    st.caption("三关训练总结")
    st.title("你完成了三关科学思考训练")

    st.subheader("第一关：概念联想")
    initial_analysis = st.session_state.initial_analysis
    revision_analysis = st.session_state.revision_analysis
    if isinstance(initial_analysis, InitialAnalysis):
        st.write("**初始联想**")
        _show_text_items(
            initial_analysis.mentioned_concepts,
            "（未记录）",
        )
    if isinstance(revision_analysis, RevisionAnalysis):
        st.write("**修改后联想**")
        _show_text_items(
            revision_analysis.newly_added_content,
            "（无新增）",
        )
        st.write(f"增加的思考角度：{revision_analysis.change_summary}")

    st.subheader("第二关：逻辑链推演")
    if isinstance(st.session_state.logic_initial_parsed, LogicChainParseResult):
        st.write("**初始逻辑链**")
        st.text(st.session_state.logic_initial_parsed.normalized_chain)
    if isinstance(st.session_state.logic_revised_parsed, LogicChainParseResult):
        st.write("**修改后逻辑链**")
        st.text(st.session_state.logic_revised_parsed.normalized_chain)
    if isinstance(st.session_state.logic_comparison, ChainComparison):
        comp = st.session_state.logic_comparison
        parts = []
        if comp.added_steps:
            parts.append(f"新增{len(comp.added_steps)}步")
        if comp.removed_steps:
            parts.append(f"删除{len(comp.removed_steps)}步")
        if comp.order_changed:
            parts.append("调整了顺序")
        if parts:
            st.write(f"**链条变化**：{'、'.join(parts)}")

    st.subheader("第三关：科学问题提出")
    if isinstance(st.session_state.question_initial_parsed, QuestionParseResult):
        st.write("**初始问题**")
        st.text(st.session_state.question_initial_parsed.normalized_text)
    if isinstance(st.session_state.question_revised_parsed, QuestionParseResult):
        st.write("**修改后问题**")
        st.text(st.session_state.question_revised_parsed.normalized_text)
    if isinstance(st.session_state.question_comparison, QuestionComparison):
        qc = st.session_state.question_comparison
        parts = []
        if qc.added_text:
            parts.append("加入了新内容")
        if qc.has_new_condition:
            parts.append("加入了新条件")
        if qc.has_new_observation:
            parts.append("加入了新观察")
        if parts:
            st.write(f"**问题变化**：{'、'.join(parts)}")

    st.success(
        "你完成了概念联想、逻辑链推演和科学问题提出的三关训练。"
    )
    st.info(
        "以上结果只代表本轮练习过程，不属于正式能力鉴定或心理测量结果。"
    )
    if st.button(
        "进入新情境挑战：独立迁移",
        key="enter_transfer",
        type="primary",
        use_container_width=True,
    ):
        _reset_transfer_state(page="transfer")
        st.rerun()

    settings = get_settings()
    if settings.persist_training_data:
        st.divider()
        st.caption("训练记录")
        meta_cols = st.columns(3)
        with meta_cols[0]:
            label = "体验编号" if settings.preview_mode else "匿名编号"
            st.caption(label)
            st.write(st.session_state.student_code or "（未记录）")
        with meta_cols[1]:
            st.caption("会话ID")
            sid = st.session_state.session_id
            st.write(f"{sid[:8]}...（已保存）" if sid else "（未记录）")
        with meta_cols[2]:
            st.caption("完成时间")
            st.write(datetime.now().strftime("%Y-%m-%d %H:%M"))

    col1, col2, col3 = st.columns(3)
    with col1:
        if st.button(
            "开始新训练",
            key="start_new_training_from_summary",
            type="primary",
            use_container_width=True,
        ):
            _reset_all_training_state()
            st.session_state.current_page = "home"
            st.rerun()
    with col2:
        if st.button(
            "重新练习第三关",
            key="restart_question_from_summary",
            use_container_width=True,
        ):
            _reset_question_training_state(
                page="question_training",
                scenario=st.session_state.current_scenario,
            )
            _abandon_stage_instance_safe("question")
            st.rerun()
    with col3:
        if st.button(
            "退出本次训练",
            key="exit_training",
            use_container_width=True,
        ):
            _reset_all_training_state()
            st.session_state.current_page = "home"
            st.rerun()


def _render_question_training(settings: Settings) -> None:
    scenario = st.session_state.current_scenario
    if not isinstance(scenario, TrainingScenario):
        try:
            scenario = load_apple_browning_scenario()
        except ScenarioLoadError as error:
            st.error(str(error))
            if st.button("返回首页", key="question_error_return_home"):
                st.session_state.current_page = "home"
                st.rerun()
            return
        st.session_state.current_scenario = scenario

    step = st.session_state.question_training_step
    if step != "intro":
        _resume_stage_instance_safe("question")
    if step == "intro":
        _render_question_intro(scenario)
    elif step == "initial_answer":
        _render_question_initial_answer(scenario, settings)
    elif step == "initial_feedback":
        _render_question_initial_feedback(scenario, settings)
    elif step == "revision_feedback":
        _render_question_revision_feedback(scenario)
    elif step == "summary":
        _render_training_summary(scenario)
    else:
        st.error("第三关训练步骤状态不正确，请返回首页后重新开始。")
        if st.button("返回首页", key="question_invalid_step_home"):
            st.session_state.current_page = "home"
            st.rerun()


def _render_training(settings: Settings) -> None:
    scenario = st.session_state.current_scenario
    if not isinstance(scenario, TrainingScenario):
        try:
            scenario = load_apple_browning_scenario()
        except ScenarioLoadError as error:
            st.error(str(error))
            if st.button("返回首页", key="scenario_error_return_home"):
                _reset_training_state(page="home")
                st.rerun()
            return
        st.session_state.current_scenario = scenario

    step = st.session_state.training_step
    if step != "observe":
        _resume_stage_instance_safe("divergent")
    if step == "observe":
        _render_scenario_observation(scenario)
    elif step == "initial_answer":
        _render_initial_answer(scenario, settings)
    elif step == "initial_feedback":
        _render_initial_feedback(scenario, settings)
    elif step == "revision_feedback":
        _render_revision_feedback(scenario)
    else:
        st.error("训练步骤状态不正确，请返回首页后重新开始。")


_initialize_session_state()
settings = get_settings()

st.markdown(
    """
    <style>
        :root {
            --ink: #17324d;
            --muted: #5f7285;
            --blue: #2f6fed;
            --blue-soft: #eef5ff;
        }

        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(circle at 12% 8%, #eef6ff 0, transparent 30%),
                radial-gradient(circle at 88% 16%, #effaf5 0, transparent 27%),
                #fbfdff;
        }

        .block-container {
            max-width: 960px;
            padding-top: 3.2rem;
            padding-bottom: 3rem;
        }

        h1 {
            color: var(--ink);
            letter-spacing: -0.02em;
        }

        .hero-subtitle {
            margin-top: -0.65rem;
            margin-bottom: 1.1rem;
            color: var(--blue);
            font-size: 1.28rem;
            font-weight: 650;
        }

        .intro {
            max-width: 760px;
            margin-bottom: 1.8rem;
            color: var(--muted);
            font-size: 1.02rem;
            line-height: 1.85;
        }

        .section-label {
            margin: 0 0 0.85rem;
            color: var(--ink);
            font-size: 1.1rem;
            font-weight: 700;
        }

        .training-card {
            min-height: 220px;
            padding: 1.25rem 1.15rem;
            border: 1px solid #dfe8f2;
            border-radius: 16px;
            background: rgba(255, 255, 255, 0.92);
            box-shadow: 0 8px 24px rgba(34, 76, 120, 0.07);
        }

        .stage-tag {
            display: inline-block;
            margin-bottom: 0.85rem;
            padding: 0.24rem 0.62rem;
            border-radius: 999px;
            background: var(--blue-soft);
            color: var(--blue);
            font-size: 0.78rem;
            font-weight: 700;
        }

        .training-card h3 {
            margin: 0 0 0.7rem;
            color: var(--ink);
            font-size: 1.14rem;
        }

        .training-card p {
            margin: 0;
            color: var(--muted);
            font-size: 0.94rem;
            line-height: 1.72;
        }

        [data-testid="stAlert"] {
            margin-top: 1.35rem;
            border-radius: 12px;
        }

        .stButton > button {
            min-height: 3rem;
            border-radius: 12px;
            font-weight: 700;
        }

        @media (max-width: 640px) {
            .block-container {
                padding-top: 2rem;
            }

            .training-card {
                min-height: auto;
                margin-bottom: 0.65rem;
            }
        }
    </style>
    """,
    unsafe_allow_html=True,
)

_render_sidebar(settings)
if st.session_state.current_page == "home":
    _render_home()
elif st.session_state.current_page == "training":
    _render_training(settings)
elif st.session_state.current_page == "logic_training":
    _render_logic_training(settings)
elif st.session_state.current_page == "question_training":
    _render_question_training(settings)
elif st.session_state.current_page == "transfer":
    _render_transfer(settings)
else:
    st.error("页面状态不正确，请返回首页后重新开始。")

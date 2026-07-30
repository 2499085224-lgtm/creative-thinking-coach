"""应用配置读取。

配置读取优先顺序：
1. 系统环境变量（os.environ）
2. Streamlit secrets（st.secrets，仅在线上运行时可用）
3. 项目根目录的 .env 文件
4. 安全默认值

API Key 只会从上述来源读取，且不会出现在 Settings 的字符串表示中，
避免调试或日志意外泄露。预览模式（PREVIEW_MODE）用于公开演示，
隐藏研究数据导出和内部调试信息。
"""

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-flash"
DEFAULT_PREVIEW_GUEST_CODE = "TEACHER-DEMO"
DEFAULT_DATABASE_PATH = "data/creative_training.db"
_API_KEY_PLACEHOLDERS = {
    "",
    "请在这里填写你的API密钥",
    "your_api_key_here",
}

# 明确从项目根目录读取 .env；系统环境变量优先，不会被文件覆盖。
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _load_streamlit_secrets() -> dict[str, Any]:
    """安全读取 st.secrets；在非 Streamlit 环境（如单元测试）中返回空字典。"""

    try:
        import streamlit as st  # type: ignore[import-not-found]
    except Exception:
        return {}
    try:
        # st.secrets 在脚本上下文之外会抛异常，需全部捕获。
        return dict(st.secrets)
    except Exception:
        return {}


_SECRETS_CACHE: dict[str, Any] | None = None


def _get_secrets() -> dict[str, Any]:
    """获取合并后的配置字典（环境变量优先，其次 st.secrets）。"""

    global _SECRETS_CACHE
    if _SECRETS_CACHE is None:
        _SECRETS_CACHE = _load_streamlit_secrets()
    return _SECRETS_CACHE


def _read_non_empty_env(name: str, default: str = "") -> str:
    """读取字符串配置；环境变量优先于 st.secrets，空白值按未设置处理。"""

    value = os.getenv(name, "").strip()
    if value:
        return value
    secrets = _get_secrets()
    secret_value = str(secrets.get(name, "")).strip()
    return secret_value or default


def _read_bool_env(name: str, default: bool = False) -> bool:
    """读取布尔配置；环境变量优先于 st.secrets。"""

    value = os.getenv(name, "").strip().lower()
    if value in {"true", "1", "yes", "on"}:
        return True
    if value in {"false", "0", "no", "off"}:
        return False
    secrets = _get_secrets()
    secret_value = str(secrets.get(name, "")).strip().lower()
    if secret_value in {"true", "1", "yes", "on"}:
        return True
    if secret_value in {"false", "0", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class Settings:
    """应用配置。

    API Key 被排除在对象的字符串表示之外，避免调试或日志意外泄露。
    预览模式下，研究数据导出入口会被隐藏。
    persist_training_data=False 时，应用不会强制初始化 SQLite。
    """

    api_key: str = field(default="", repr=False)
    base_url: str = DEFAULT_DEEPSEEK_BASE_URL
    model: str = DEFAULT_DEEPSEEK_MODEL
    researcher_export_enabled: bool = False
    preview_mode: bool = False
    preview_guest_code: str = DEFAULT_PREVIEW_GUEST_CODE
    persist_training_data: bool = True
    database_path: str = DEFAULT_DATABASE_PATH
    app_env: str = "development"

    @property
    def api_configured(self) -> bool:
        """返回是否已经填写了可用的 API Key。"""

        return self.api_key not in _API_KEY_PLACEHOLDERS

    @property
    def is_production(self) -> bool:
        """是否为生产环境。"""

        return self.app_env.lower() == "production"


def get_settings() -> Settings:
    """根据当前环境变量和 st.secrets 创建配置对象。"""

    return Settings(
        api_key=_read_non_empty_env("DEEPSEEK_API_KEY"),
        base_url=_read_non_empty_env(
            "DEEPSEEK_BASE_URL",
            DEFAULT_DEEPSEEK_BASE_URL,
        ),
        model=_read_non_empty_env(
            "DEEPSEEK_MODEL",
            DEFAULT_DEEPSEEK_MODEL,
        ),
        researcher_export_enabled=_read_bool_env(
            "RESEARCHER_EXPORT_ENABLED", False
        ),
        preview_mode=_read_bool_env("PREVIEW_MODE", False),
        preview_guest_code=_read_non_empty_env(
            "PREVIEW_GUEST_CODE",
            DEFAULT_PREVIEW_GUEST_CODE,
        ),
        persist_training_data=_read_bool_env(
            "PERSIST_TRAINING_DATA", True
        ),
        database_path=_read_non_empty_env(
            "DATABASE_PATH",
            DEFAULT_DATABASE_PATH,
        ),
        app_env=_read_non_empty_env("APP_ENV", "development"),
    )


settings = get_settings()

"""DeepSeek OpenAI 兼容客户端及最小连接测试。"""

from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    OpenAI,
    OpenAIError,
    PermissionDeniedError,
    RateLimitError,
)

from src.config import Settings, get_settings


CONNECTION_TIMEOUT_SECONDS = 20.0
MAX_CONNECTION_TEST_TOKENS = 64
DEPRECATED_MODELS = {"deepseek-chat", "deepseek-reasoner"}

SYSTEM_TEST_MESSAGE = "你是一个API连接测试助手。只需简洁回复，不要展开解释。"
USER_TEST_MESSAGE = "请只回复：连接成功"

MISSING_API_KEY_MESSAGE = (
    "尚未配置DeepSeek API。请在项目根目录的.env文件中填写DEEPSEEK_API_KEY。"
)


class DeepSeekError(Exception):
    """项目内部 DeepSeek 错误的基类。"""


class DeepSeekConfigError(DeepSeekError):
    """DeepSeek 配置缺失或无效。"""


class DeepSeekConnectionError(DeepSeekError):
    """DeepSeek 连接测试失败，异常消息可安全展示给用户。"""


def _validate_settings(config: Settings) -> None:
    """在请求前验证必要配置，不输出任何密钥内容。"""

    if not config.api_configured:
        raise DeepSeekConfigError(MISSING_API_KEY_MESSAGE)

    if config.model in DEPRECATED_MODELS:
        raise DeepSeekConfigError(
            "当前模型名称已停用。请将DEEPSEEK_MODEL设置为deepseek-v4-flash。"
        )


def create_client(config: Settings | None = None) -> OpenAI:
    """创建 DeepSeek 的 OpenAI 兼容客户端。

    客户端关闭自动重试，并限制单次超时，避免网页长时间无响应。
    """

    current_config = config or get_settings()
    _validate_settings(current_config)

    try:
        return OpenAI(
            api_key=current_config.api_key,
            base_url=current_config.base_url,
            timeout=CONNECTION_TIMEOUT_SECONDS,
            max_retries=0,
        )
    except Exception:
        raise DeepSeekConfigError(
            "DeepSeek客户端初始化失败，请检查DEEPSEEK_BASE_URL配置。"
        ) from None


def _message_for_status_code(status_code: int | None) -> str:
    """把 HTTP 状态码转换为可公开展示的中文提示。"""

    if status_code in {401, 403}:
        return "DeepSeek API认证失败，请检查DEEPSEEK_API_KEY是否正确。"
    if status_code == 402:
        return "DeepSeek账户余额或可用额度不足，请检查账户余额。"
    if status_code == 404:
        return "DeepSeek模型名称错误或当前不可用，请检查DEEPSEEK_MODEL。"
    if status_code == 429:
        return "DeepSeek请求过于频繁，请稍后再试。"
    if status_code in {408, 504}:
        return "DeepSeek请求超时，请检查网络后重试。"
    if status_code in {400, 422}:
        return "DeepSeek请求参数或模型名称不受支持，请检查DEEPSEEK_MODEL。"
    if status_code in {500, 502, 503}:
        return "DeepSeek服务暂时不可用，请稍后再试。"
    if status_code is not None:
        return f"DeepSeek API暂时无法完成请求（HTTP {status_code}），请稍后再试。"
    return "DeepSeek API连接失败，请稍后再试。"


def to_safe_deepseek_error(
    error: Exception,
    *,
    unknown_message: str = "DeepSeek请求发生未知错误，请稍后再试。",
) -> DeepSeekError:
    """把 SDK 异常转换为不包含密钥、请求正文或内部堆栈的项目异常。"""

    if isinstance(error, DeepSeekError):
        return error
    if isinstance(error, AuthenticationError):
        return DeepSeekConnectionError(
            "DeepSeek API认证失败，请检查DEEPSEEK_API_KEY是否正确。"
        )
    if isinstance(error, PermissionDeniedError):
        return DeepSeekConnectionError(
            "DeepSeek API拒绝访问，请检查API Key权限。"
        )
    if isinstance(error, RateLimitError):
        return DeepSeekConnectionError(
            "DeepSeek请求过于频繁，请稍后再试。"
        )
    if isinstance(error, APITimeoutError):
        return DeepSeekConnectionError(
            "DeepSeek请求超时，请检查网络后重试。"
        )
    if isinstance(error, APIConnectionError):
        return DeepSeekConnectionError(
            "无法连接DeepSeek API，请检查网络连接后重试。"
        )
    if isinstance(error, NotFoundError):
        return DeepSeekConnectionError(
            "DeepSeek模型名称错误或当前不可用，请检查DEEPSEEK_MODEL。"
        )
    if isinstance(error, BadRequestError):
        return DeepSeekConnectionError(
            "DeepSeek请求参数或模型名称不受支持，请检查DEEPSEEK_MODEL。"
        )
    if isinstance(error, APIStatusError):
        return DeepSeekConnectionError(
            _message_for_status_code(getattr(error, "status_code", None))
        )
    if isinstance(error, OpenAIError):
        return DeepSeekConnectionError(
            "DeepSeek API连接失败，请稍后再试。"
        )
    return DeepSeekConnectionError(unknown_message)


def _extract_response_text(response: Any) -> str:
    """从 Chat Completions 响应中提取并清理文本。"""

    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError):
        content = None

    if not isinstance(content, str) or not content.strip():
        raise DeepSeekConnectionError(
            "DeepSeek API返回了空内容，请稍后重试。"
        )

    return content.strip()


def test_connection(
    config: Settings | None = None,
    *,
    client: Any | None = None,
) -> str:
    """发送固定、无学生信息的最小消息并返回模型文本。

    ``client`` 参数仅用于测试时注入模拟客户端；正常运行时由
    :func:`create_client` 创建真实客户端。
    """

    current_config = config or get_settings()
    _validate_settings(current_config)

    try:
        active_client = (
            client
            if client is not None
            else create_client(current_config)
        )
        response = active_client.chat.completions.create(
            model=current_config.model,
            messages=[
                {"role": "system", "content": SYSTEM_TEST_MESSAGE},
                {"role": "user", "content": USER_TEST_MESSAGE},
            ],
            temperature=0.1,
            max_tokens=MAX_CONNECTION_TEST_TOKENS,
            stream=False,
            timeout=CONNECTION_TIMEOUT_SECONDS,
        )
        return _extract_response_text(response)
    except Exception as error:
        raise to_safe_deepseek_error(
            error,
            unknown_message="DeepSeek连接测试发生未知错误，请稍后再试。",
        ) from None

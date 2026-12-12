"""诊断模型客户端：真实 DeepSeek 客户端与可编排的脚本客户端。"""

from __future__ import annotations

import os
from typing import Protocol, Sequence

DEFAULT_TIMEOUT_SECONDS = 40.0


class ScaffoldClientError(RuntimeError):
    """模型调用失败；消息不包含密钥，可直接展示或写入日志。"""


class DiagnosisClient(Protocol):
    model_name: str

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 500,
        temperature: float = 0.2,
        timeout: float | None = None,
    ) -> str: ...


def _response_text(response: object) -> str:
    choices = getattr(response, "choices", None) or []
    if not choices:
        return ""
    message = getattr(choices[0], "message", None)
    return str(getattr(message, "content", "") or "")


class DeepSeekDiagnosisClient:
    """用项目已有 create_client 构造，避免提示词模块重复实现鉴权。"""

    def __init__(self, config=None) -> None:
        from src.config import get_settings
        from src.deepseek_client import create_client

        self.config = config or get_settings()
        self.model_name = self.config.model
        self._client = create_client(self.config)
        self._timeout = float(os.environ.get("SCAFFOLD_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 500,
        temperature: float = 0.2,
        timeout: float | None = None,
    ) -> str:
        from src.deepseek_client import to_safe_deepseek_error

        try:
            response = self._client.chat.completions.create(
                model=self.model_name,
                messages=list(messages),
                temperature=temperature,
                max_tokens=max_tokens,
                stream=False,
                timeout=timeout or self._timeout,
            )
        except Exception as error:  # noqa: BLE001 - 需要把任何 SDK 异常转成安全提示
            safe_error = to_safe_deepseek_error(
                error, unknown_message="AI 诊断服务暂时不可用，请稍后重试。"
            )
            raise ScaffoldClientError(str(safe_error)) from None
        return _response_text(response)


class ScriptedDiagnosisClient:
    """测试与本地演示：按顺序返回预设响应，不访问网络。"""

    def __init__(self, responses: Sequence[str]) -> None:
        self._responses = list(responses)
        self.model_name = "scripted"
        self.calls: list[list[dict[str, str]]] = []

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 500,
        temperature: float = 0.2,
        timeout: float | None = None,
    ) -> str:
        self.calls.append(list(messages))
        if not self._responses:
            raise ScaffoldClientError("scripted client 没有剩余响应")
        return self._responses.pop(0)


def build_diagnosis_client(source: str, *, config=None) -> DiagnosisClient | None:
    if source != "real":
        return None
    return DeepSeekDiagnosisClient(config=config)


__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "ScaffoldClientError",
    "DiagnosisClient",
    "DeepSeekDiagnosisClient",
    "ScriptedDiagnosisClient",
    "build_diagnosis_client",
]
"""DeepSeek 客户端的无网络单元测试。"""

from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import httpx
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    NotFoundError,
    RateLimitError,
)

from src.config import Settings
from src.deepseek_client import (
    CONNECTION_TIMEOUT_SECONDS,
    MAX_CONNECTION_TEST_TOKENS,
    SYSTEM_TEST_MESSAGE,
    USER_TEST_MESSAGE,
    DeepSeekConfigError,
    DeepSeekConnectionError,
    create_client,
    test_connection,
)


def _configured_settings(model: str = "deepseek-v4-flash") -> Settings:
    return Settings(
        api_key="unit-test-placeholder",
        base_url="https://api.deepseek.com",
        model=model,
    )


def _mock_client(*, response=None, error: Exception | None = None) -> MagicMock:
    client = MagicMock()
    if error is not None:
        client.chat.completions.create.side_effect = error
    else:
        client.chat.completions.create.return_value = response
    return client


def _text_response(content: str | None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
            )
        ]
    )


def _request() -> httpx.Request:
    return httpx.Request(
        "POST",
        "https://api.deepseek.com/chat/completions",
    )


class DeepSeekClientTest(unittest.TestCase):
    @patch("src.deepseek_client.OpenAI")
    def test_create_client_requires_api_key(self, openai_class: MagicMock) -> None:
        config = Settings()

        with self.assertRaises(DeepSeekConfigError):
            create_client(config)

        openai_class.assert_not_called()

    @patch("src.deepseek_client.OpenAI")
    def test_create_client_uses_safe_configuration(
        self,
        openai_class: MagicMock,
    ) -> None:
        config = _configured_settings()

        created_client = create_client(config)

        self.assertIs(created_client, openai_class.return_value)
        openai_class.assert_called_once_with(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=CONNECTION_TIMEOUT_SECONDS,
            max_retries=0,
        )

    def test_connection_returns_clean_text_and_fixed_request(self) -> None:
        client = _mock_client(response=_text_response("  连接成功 \n"))

        result = test_connection(_configured_settings(), client=client)

        self.assertEqual(result, "连接成功")
        client.chat.completions.create.assert_called_once_with(
            model="deepseek-v4-flash",
            messages=[
                {"role": "system", "content": SYSTEM_TEST_MESSAGE},
                {"role": "user", "content": USER_TEST_MESSAGE},
            ],
            temperature=0.1,
            max_tokens=MAX_CONNECTION_TEST_TOKENS,
            stream=False,
            timeout=CONNECTION_TIMEOUT_SECONDS,
        )

    def test_empty_response_is_rejected(self) -> None:
        empty_responses = (
            SimpleNamespace(choices=[]),
            _text_response(None),
            _text_response("   "),
        )

        for response in empty_responses:
            with self.subTest(response=response):
                client = _mock_client(response=response)
                with self.assertRaisesRegex(
                    DeepSeekConnectionError,
                    "返回了空内容",
                ):
                    test_connection(_configured_settings(), client=client)

    def test_authentication_error_is_sanitized(self) -> None:
        secret_marker = "unit-test-secret-marker"
        response = httpx.Response(401, request=_request())
        sdk_error = AuthenticationError(
            f"认证失败：{secret_marker}",
            response=response,
            body={"message": secret_marker},
        )
        client = _mock_client(error=sdk_error)

        with self.assertRaises(DeepSeekConnectionError) as caught:
            test_connection(_configured_settings(), client=client)

        public_message = str(caught.exception)
        self.assertIn("认证失败", public_message)
        self.assertNotIn(secret_marker, public_message)

    def test_insufficient_balance_error_is_sanitized(self) -> None:
        secret_marker = "unit-test-secret-marker"
        response = httpx.Response(402, request=_request())
        sdk_error = APIStatusError(
            f"余额错误：{secret_marker}",
            response=response,
            body={"message": secret_marker},
        )
        client = _mock_client(error=sdk_error)

        with self.assertRaises(DeepSeekConnectionError) as caught:
            test_connection(_configured_settings(), client=client)

        public_message = str(caught.exception)
        self.assertIn("余额", public_message)
        self.assertNotIn(secret_marker, public_message)

    def test_rate_limit_error_is_sanitized(self) -> None:
        secret_marker = "unit-test-secret-marker"
        response = httpx.Response(429, request=_request())
        sdk_error = RateLimitError(
            f"请求过快：{secret_marker}",
            response=response,
            body={"message": secret_marker},
        )
        client = _mock_client(error=sdk_error)

        with self.assertRaises(DeepSeekConnectionError) as caught:
            test_connection(_configured_settings(), client=client)

        public_message = str(caught.exception)
        self.assertIn("请求过于频繁", public_message)
        self.assertNotIn(secret_marker, public_message)

    def test_network_error_is_sanitized(self) -> None:
        secret_marker = "unit-test-secret-marker"
        sdk_error = APIConnectionError(
            message=f"网络失败：{secret_marker}",
            request=_request(),
        )
        client = _mock_client(error=sdk_error)

        with self.assertRaises(DeepSeekConnectionError) as caught:
            test_connection(_configured_settings(), client=client)

        public_message = str(caught.exception)
        self.assertIn("检查网络连接", public_message)
        self.assertNotIn(secret_marker, public_message)

    def test_timeout_error_has_clear_message(self) -> None:
        client = _mock_client(error=APITimeoutError(_request()))

        with self.assertRaisesRegex(
            DeepSeekConnectionError,
            "请求超时",
        ):
            test_connection(_configured_settings(), client=client)

    def test_model_not_found_error_has_clear_message(self) -> None:
        response = httpx.Response(404, request=_request())
        sdk_error = NotFoundError(
            "model not found",
            response=response,
            body=None,
        )
        client = _mock_client(error=sdk_error)

        with self.assertRaisesRegex(
            DeepSeekConnectionError,
            "模型名称错误",
        ):
            test_connection(_configured_settings(), client=client)

    def test_deprecated_model_is_rejected_before_request(self) -> None:
        client = MagicMock()

        with self.assertRaisesRegex(
            DeepSeekConfigError,
            "模型名称已停用",
        ):
            test_connection(
                _configured_settings("deepseek-chat"),
                client=client,
            )

        client.chat.completions.create.assert_not_called()

    def test_unknown_error_is_sanitized(self) -> None:
        secret_marker = "unit-test-secret-marker"
        client = _mock_client(error=RuntimeError(secret_marker))

        with self.assertRaises(DeepSeekConnectionError) as caught:
            test_connection(_configured_settings(), client=client)

        public_message = str(caught.exception)
        self.assertIn("未知错误", public_message)
        self.assertNotIn(secret_marker, public_message)


if __name__ == "__main__":
    unittest.main()

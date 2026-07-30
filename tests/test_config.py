"""配置读取与密钥保护测试。"""

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from src import config as config_module
from src.config import (
    DEFAULT_DEEPSEEK_BASE_URL,
    DEFAULT_DEEPSEEK_MODEL,
    get_settings,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class SettingsTest(unittest.TestCase):
    def setUp(self) -> None:
        # 每个测试前重置 secrets 缓存，避免测试间互相干扰。
        config_module._SECRETS_CACHE = None

    def test_missing_api_key_is_allowed(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            current_settings = get_settings()

        self.assertFalse(current_settings.api_configured)
        self.assertEqual(
            current_settings.base_url,
            DEFAULT_DEEPSEEK_BASE_URL,
        )
        self.assertEqual(current_settings.model, DEFAULT_DEEPSEEK_MODEL)

    def test_example_placeholder_is_not_treated_as_api_key(self) -> None:
        with patch.dict(
            os.environ,
            {"DEEPSEEK_API_KEY": "请在这里填写你的API密钥"},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertFalse(current_settings.api_configured)

    def test_api_key_is_hidden_from_repr(self) -> None:
        test_value = "temporary-test-value"
        with patch.dict(
            os.environ,
            {"DEEPSEEK_API_KEY": test_value},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertTrue(current_settings.api_configured)
        self.assertNotIn(test_value, repr(current_settings))

    def test_environment_values_override_defaults(self) -> None:
        with patch.dict(
            os.environ,
            {
                "DEEPSEEK_API_KEY": "unit-test-placeholder",
                "DEEPSEEK_BASE_URL": "https://example.invalid",
                "DEEPSEEK_MODEL": "unit-test-model",
            },
            clear=True,
        ):
            current_settings = get_settings()

        self.assertTrue(current_settings.api_configured)
        self.assertEqual(current_settings.base_url, "https://example.invalid")
        self.assertEqual(current_settings.model, "unit-test-model")

    def test_researcher_export_defaults_false(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            current_settings = get_settings()

        self.assertFalse(current_settings.researcher_export_enabled)

    def test_researcher_export_can_be_enabled(self) -> None:
        with patch.dict(
            os.environ,
            {"RESEARCHER_EXPORT_ENABLED": "true"},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertTrue(current_settings.researcher_export_enabled)

    def test_researcher_export_invalid_value_falls_back(self) -> None:
        with patch.dict(
            os.environ,
            {"RESEARCHER_EXPORT_ENABLED": "maybe"},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertFalse(current_settings.researcher_export_enabled)


class PreviewModeTest(unittest.TestCase):
    """预览模式相关配置测试。"""

    def setUp(self) -> None:
        config_module._SECRETS_CACHE = None

    def test_preview_mode_defaults_false(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            current_settings = get_settings()

        self.assertFalse(current_settings.preview_mode)

    def test_preview_mode_can_be_enabled(self) -> None:
        with patch.dict(
            os.environ,
            {"PREVIEW_MODE": "true"},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertTrue(current_settings.preview_mode)

    def test_persist_training_data_defaults_true(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            current_settings = get_settings()

        self.assertTrue(current_settings.persist_training_data)

    def test_persist_training_data_can_be_disabled(self) -> None:
        with patch.dict(
            os.environ,
            {"PERSIST_TRAINING_DATA": "false"},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertFalse(current_settings.persist_training_data)

    def test_preview_guest_code_has_default(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            current_settings = get_settings()

        self.assertEqual(current_settings.preview_guest_code, "TEACHER-DEMO")

    def test_preview_guest_code_can_be_overridden(self) -> None:
        with patch.dict(
            os.environ,
            {"PREVIEW_GUEST_CODE": "PREVIEW-001"},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertEqual(current_settings.preview_guest_code, "PREVIEW-001")


class SecretsFallbackTest(unittest.TestCase):
    """st.secrets 回退测试。

    在非 Streamlit 环境（如单元测试）中，st.secrets 不可用，
    配置应安全回退到环境变量和默认值。
    """

    def setUp(self) -> None:
        config_module._SECRETS_CACHE = None

    def test_secrets_unavailable_falls_back_to_env(self) -> None:
        """st.secrets 不可用时，环境变量仍能正常读取。"""

        with patch.dict(
            os.environ,
            {"DEEPSEEK_API_KEY": "env-key-value"},
            clear=True,
        ):
            current_settings = get_settings()

        self.assertEqual(current_settings.api_key, "env-key-value")

    def test_secrets_cache_returns_empty_dict_outside_streamlit(self) -> None:
        """在非 Streamlit 环境中，_get_secrets 返回空字典而非报错。"""

        config_module._SECRETS_CACHE = None
        secrets = config_module._get_secrets()
        self.assertEqual(secrets, {})

    def test_env_overrides_secrets_when_both_present(self) -> None:
        """环境变量优先于 st.secrets。"""

        # 模拟 st.secrets 返回值
        config_module._SECRETS_CACHE = {
            "DEEPSEEK_API_KEY": "secret-key",
            "PREVIEW_MODE": "true",
        }
        with patch.dict(
            os.environ,
            {"DEEPSEEK_API_KEY": "env-key"},
            clear=True,
        ):
            current_settings = get_settings()

        # 环境变量优先
        self.assertEqual(current_settings.api_key, "env-key")
        # st.secrets 中的 PREVIEW_MODE 仍然生效（环境变量未设置时）
        self.assertTrue(current_settings.preview_mode)

    def test_secrets_used_when_env_not_set(self) -> None:
        """环境变量未设置时，使用 st.secrets 的值。"""

        config_module._SECRETS_CACHE = {
            "PREVIEW_MODE": "true",
            "PERSIST_TRAINING_DATA": "false",
        }
        with patch.dict(os.environ, {}, clear=True):
            current_settings = get_settings()

        self.assertTrue(current_settings.preview_mode)
        self.assertFalse(current_settings.persist_training_data)


class RailwayConfigTest(unittest.TestCase):
    """railway.json 配置格式测试。"""

    def test_railway_json_exists(self) -> None:
        railway_path = PROJECT_ROOT / "railway.json"
        self.assertTrue(railway_path.exists())

    def test_railway_json_is_valid_json(self) -> None:
        railway_path = PROJECT_ROOT / "railway.json"
        with open(railway_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertIsInstance(data, dict)

    def test_start_command_has_correct_address_and_port(self) -> None:
        railway_path = PROJECT_ROOT / "railway.json"
        with open(railway_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        start_command = data["deploy"]["startCommand"]
        self.assertIn("0.0.0.0", start_command)
        self.assertIn("$PORT", start_command)
        self.assertIn("streamlit run app.py", start_command)
        self.assertIn("--server.headless true", start_command)

    def test_healthcheck_configured(self) -> None:
        railway_path = PROJECT_ROOT / "railway.json"
        with open(railway_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["deploy"]["healthcheckPath"], "/_stcore/health")
        self.assertEqual(data["deploy"]["healthcheckTimeout"], 300)

    def test_restart_policy_configured(self) -> None:
        railway_path = PROJECT_ROOT / "railway.json"
        with open(railway_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["deploy"]["restartPolicyType"], "ON_FAILURE")
        self.assertEqual(data["deploy"]["restartPolicyMaxRetries"], 5)

    def test_railway_json_has_no_api_key(self) -> None:
        railway_path = PROJECT_ROOT / "railway.json"
        with open(railway_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("sk-", content)
        self.assertNotIn("API_KEY", content.upper())
        self.assertNotIn("DEEPSEEK_API_KEY", content)


class GitignoreTest(unittest.TestCase):
    """.gitignore 安全测试。"""

    def test_env_is_ignored(self) -> None:
        gitignore_path = PROJECT_ROOT / ".gitignore"
        with open(gitignore_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn(".env", content)

    def test_db_files_are_ignored(self) -> None:
        gitignore_path = PROJECT_ROOT / ".gitignore"
        with open(gitignore_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("data/*.db", content)

    def test_secrets_toml_is_ignored(self) -> None:
        gitignore_path = PROJECT_ROOT / ".gitignore"
        with open(gitignore_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn(".streamlit/secrets.toml", content)

    def test_config_toml_is_not_ignored(self) -> None:
        gitignore_path = PROJECT_ROOT / ".gitignore"
        with open(gitignore_path, "r", encoding="utf-8") as f:
            content = f.read()
        # .streamlit/secrets.toml 被忽略，但 config.toml 不应该被忽略
        self.assertNotIn("config.toml", content)


class RequirementsTest(unittest.TestCase):
    """requirements.txt 依赖完整性测试。"""

    def test_requirements_contains_core_deps(self) -> None:
        req_path = PROJECT_ROOT / "requirements.txt"
        with open(req_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("streamlit", content)
        self.assertIn("openai", content)
        self.assertIn("python-dotenv", content)


if __name__ == "__main__":
    unittest.main()


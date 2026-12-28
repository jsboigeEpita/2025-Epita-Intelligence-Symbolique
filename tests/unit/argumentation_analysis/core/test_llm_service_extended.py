"""
Extended tests for core/llm_service.py.

Covers mock/authentic branching, model substitution, Azure path,
unsupported service type, LLMService class, and error handling.
All tests use mocks — no real API calls.
"""

import pytest
import os
from unittest.mock import patch, MagicMock, PropertyMock

from argumentation_analysis.config.settings import DEFAULT_CHAT_MODEL_ID


class TestCreateLlmServiceMocking:
    """Tests for create_llm_service mock/authentic branching."""

    def _import_create(self):
        from argumentation_analysis.core.llm_service import create_llm_service

        return create_llm_service

    def test_force_mock_returns_mock_service(self):
        """force_mock=True returns MockChatCompletion."""
        create = self._import_create()
        with patch("argumentation_analysis.core.llm_service.logger"):
            service = create("test_svc", force_mock=True)
        assert type(service).__name__ == "MockChatCompletion"

    def test_test_env_returns_mock(self):
        """PYTEST_CURRENT_TEST in env triggers mock path."""
        create = self._import_create()
        with patch.dict(os.environ, {"PYTEST_CURRENT_TEST": "test_file::test_fn"}):
            service = create("test_svc")
        assert type(service).__name__ == "MockChatCompletion"

    def test_force_authentic_overrides_test_env(self):
        """force_authentic=True bypasses mock even in test env."""
        create = self._import_create()
        with patch.dict(
            os.environ,
            {
                "PYTEST_CURRENT_TEST": "test_file::test_fn",
                "OPENAI_API_KEY": "sk-test-fake-key",
                "OPENAI_CHAT_MODEL_ID": "gpt-5-mini",
            },
        ):
            with patch(
                "argumentation_analysis.core.llm_service.AsyncOpenAI"
            ) as mock_client:
                with patch(
                    "argumentation_analysis.services.llm_cache.AccountedOpenAIChatCompletion"
                ) as mock_oai:
                    mock_oai.return_value = MagicMock()
                    service = create("svc", force_authentic=True)
        assert service is not None
        mock_oai.assert_called_once()

    def test_missing_api_key_raises(self):
        """Missing OPENAI_API_KEY raises ValueError."""
        create = self._import_create()
        # Hermetic: sans le couple OpenRouter non plus, sinon la factory
        # bascule sur ce provider (chargé depuis .env sur les machines dev).
        # #3019 carrier: indifferent — this test expects the keys MISSING (an
        # empty re-assertion still counts as no key for the factory), and no
        # env_loader import runs inside the patch to act on the carrier.
        removed = {"OPENAI_API_KEY", "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL"}
        env = {k: v for k, v in os.environ.items() if k not in removed}
        env.pop("PYTEST_CURRENT_TEST", None)
        with patch.dict(os.environ, env, clear=True):
            with pytest.raises(ValueError, match="OPENAI_API_KEY"):
                create("svc", force_authentic=True)


class TestCreateLlmServiceModelSubstitution:
    """Tests for automatic model substitution."""

    def test_gpt4_32k_substituted(self):
        """gpt-4-32k is automatically replaced by DEFAULT_CHAT_MODEL_ID (#1930)."""
        from argumentation_analysis.core.llm_service import create_llm_service

        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-test",
            },
        ):
            # Remove PYTEST_CURRENT_TEST to avoid mock path; hermetic vs the
            # OpenRouter override loaded from .env on dev machines (restored
            # by patch.dict at context exit).
            os.environ.pop("PYTEST_CURRENT_TEST", None)
            for var in (
                "OPENROUTER_API_KEY",
                "OPENROUTER_BASE_URL",
                "OPENROUTER_CHAT_MODEL_ID",
            ):
                os.environ.pop(var, None)
            with patch("argumentation_analysis.core.llm_service.AsyncOpenAI"):
                with patch(
                    "argumentation_analysis.services.llm_cache.AccountedOpenAIChatCompletion"
                ) as mock_oai:
                    mock_oai.return_value = MagicMock()
                    create_llm_service(
                        "svc",
                        model_id="gpt-4-32k",
                        force_authentic=True,
                    )
            # Verify the substituted model was used
            call_kwargs = mock_oai.call_args
            assert call_kwargs[1]["ai_model_id"] == DEFAULT_CHAT_MODEL_ID

    def test_default_model_from_env(self):
        """When model_id is None, reads from OPENAI_CHAT_MODEL_ID."""
        from argumentation_analysis.core.llm_service import create_llm_service

        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-test",
                "OPENAI_CHAT_MODEL_ID": "custom-model",
            },
        ):
            os.environ.pop("PYTEST_CURRENT_TEST", None)
            # Hermetic vs the OpenRouter override (restored by patch.dict).
            for var in (
                "OPENROUTER_API_KEY",
                "OPENROUTER_BASE_URL",
                "OPENROUTER_CHAT_MODEL_ID",
            ):
                os.environ.pop(var, None)
            with patch("argumentation_analysis.core.llm_service.AsyncOpenAI"):
                with patch(
                    "argumentation_analysis.services.llm_cache.AccountedOpenAIChatCompletion"
                ) as mock_oai:
                    mock_oai.return_value = MagicMock()
                    create_llm_service("svc", force_authentic=True)
            call_kwargs = mock_oai.call_args
            assert call_kwargs[1]["ai_model_id"] == "custom-model"


class TestCreateLlmServiceAzure:
    """Tests for Azure service creation path."""

    def test_azure_missing_endpoint_raises(self):
        """Azure path without AZURE_OPENAI_ENDPOINT raises ValueError."""
        from argumentation_analysis.core.llm_service import create_llm_service

        env = {"AZURE_OPENAI_API_KEY": "azure-test"}
        with patch.dict(os.environ, env, clear=False):
            os.environ.pop("PYTEST_CURRENT_TEST", None)
            os.environ.pop("AZURE_OPENAI_ENDPOINT", None)
            with pytest.raises(ValueError, match="AZURE_OPENAI_ENDPOINT"):
                create_llm_service(
                    "svc",
                    model_id="gpt-4",
                    service_type="AzureChatCompletion",
                    force_authentic=True,
                )

    def test_azure_success(self):
        """Azure path builds AzureChatCompletion from Azure's own key (#2711 B).

        The OpenAI key is set too: it used to be the one sent to Azure.
        """
        from argumentation_analysis.core.llm_service import create_llm_service

        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-test",
                "AZURE_OPENAI_API_KEY": "azure-test",
                "AZURE_OPENAI_ENDPOINT": "https://my-resource.openai.azure.com",
            },
        ):
            os.environ.pop("PYTEST_CURRENT_TEST", None)
            with patch(
                "argumentation_analysis.services.llm_cache.AccountedAzureChatCompletion"
            ) as mock_azure:
                mock_azure.return_value = MagicMock()
                service = create_llm_service(
                    "svc",
                    model_id="gpt-4",
                    service_type="AzureChatCompletion",
                    force_authentic=True,
                )
            assert service is not None
            mock_azure.assert_called_once()
            kwargs = mock_azure.call_args.kwargs
            assert kwargs["api_key"] == "azure-test"
            assert kwargs["deployment_name"] == "gpt-4"
            assert kwargs["endpoint"].startswith("https://my-resource.openai.azure.com")


class TestCreateLlmServiceErrors:
    """Tests for error handling."""

    def test_unsupported_service_type(self):
        """Unsupported service_type raises ValueError."""
        from argumentation_analysis.core.llm_service import create_llm_service

        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
            os.environ.pop("PYTEST_CURRENT_TEST", None)
            with pytest.raises(ValueError, match="non supporté"):
                create_llm_service(
                    "svc",
                    model_id="m",
                    service_type="UnknownService",
                    force_authentic=True,
                )

    def test_openai_constructor_exception_wraps_in_runtime(self):
        """Generic exception during OpenAI creation is wrapped in RuntimeError."""
        from argumentation_analysis.core.llm_service import create_llm_service

        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
            os.environ.pop("PYTEST_CURRENT_TEST", None)
            with patch("argumentation_analysis.core.llm_service.AsyncOpenAI"):
                with patch(
                    "argumentation_analysis.services.llm_cache.AccountedOpenAIChatCompletion",
                    side_effect=Exception("connection failed"),
                ):
                    with pytest.raises(RuntimeError, match="Impossible de configurer"):
                        create_llm_service("svc", model_id="m", force_authentic=True)

    def test_org_id_passed_to_client(self):
        """OPENAI_ORG_ID is forwarded to AsyncOpenAI."""
        from argumentation_analysis.core.llm_service import create_llm_service

        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-test",
                "OPENAI_ORG_ID": "org-12345",
            },
        ):
            os.environ.pop("PYTEST_CURRENT_TEST", None)
            with patch(
                "argumentation_analysis.core.llm_service.AsyncOpenAI"
            ) as mock_client:
                with patch(
                    "argumentation_analysis.services.llm_cache.AccountedOpenAIChatCompletion"
                ) as mock_oai:
                    mock_oai.return_value = MagicMock()
                    create_llm_service("svc", model_id="m", force_authentic=True)
            call_kwargs = mock_client.call_args[1]
            assert call_kwargs["organization"] == "org-12345"


class TestLLMServiceClass:
    """Tests for the LLMService wrapper class."""

    def test_llm_property(self):
        from argumentation_analysis.core.llm_service import LLMService

        mock_instance = MagicMock()
        svc = LLMService(mock_instance)
        assert svc.llm is mock_instance

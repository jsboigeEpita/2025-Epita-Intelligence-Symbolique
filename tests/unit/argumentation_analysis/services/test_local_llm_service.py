"""
Tests for the Local LLM Service adapter (integrated from 2.3.6).

Tests validate:
- Module import without errors
- CapabilityRegistry/ServiceDiscovery registration
- Service API contract
- Graceful degradation when endpoint unreachable
"""

import pytest
import httpx
from unittest.mock import AsyncMock, patch, MagicMock


def _unreachable_async_client_factory():
    """#1591 hermeticity: make AsyncClient CONSTRUCTION raise ConnectError —
    the deterministic stand-in for the unreachable endpoint these
    degraded-path tests exercise (was: an invalid port on localhost, which
    still built and sent a request per call). NB: a MockTransport raising
    inside the handler does NOT suffice — the egress counter observes at
    send-entry, so a built request counts even when the transport never
    touches the network. Zero egress means zero built requests."""
    return MagicMock(side_effect=httpx.ConnectError("unreachable (hermetic)"))


class TestLocalLLMImport:
    """Test that the local LLM service can be imported."""

    def test_import_module(self):
        """Local LLM service imports without errors."""
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        assert LocalLLMService is not None

    def test_instantiate_service(self):
        """Service can be instantiated with defaults."""
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        service = LocalLLMService()
        assert service.endpoint == "http://localhost:5001/v1"

    def test_instantiate_custom_endpoint(self):
        """Service accepts custom endpoint configuration."""
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        service = LocalLLMService(
            endpoint="http://localhost:5002/v1",
            model="GLM-4.7-Flash-AWQ",
        )
        assert "5002" in service.endpoint
        assert service.model == "GLM-4.7-Flash-AWQ"


class TestLocalLLMRegistration:
    """Test ServiceDiscovery registration."""

    def test_register_in_service_discovery(self):
        """Local LLM registers correctly in ServiceDiscovery."""
        from argumentation_analysis.core.capability_registry import (
            ServiceDiscovery,
        )

        sd = ServiceDiscovery()
        sd.register_llm_provider(
            "local_vllm",
            endpoint="http://localhost:5001/v1",
            models=["ZwZ-8B-AWQ"],
            priority=10,
        )

        provider = sd.get_best_provider("llm")
        assert provider is not None
        assert provider.name == "local_vllm"

    def test_register_multiple_providers(self):
        """Multiple local LLM providers can coexist."""
        from argumentation_analysis.core.capability_registry import (
            ServiceDiscovery,
        )

        sd = ServiceDiscovery()
        sd.register_llm_provider(
            "local_mini",
            endpoint="http://localhost:5001/v1",
            priority=5,
        )
        sd.register_llm_provider(
            "local_medium",
            endpoint="http://localhost:5002/v1",
            priority=10,
        )

        best = sd.get_best_provider("llm")
        assert best.name == "local_medium"  # higher priority

    def test_register_in_capability_registry(self):
        """Local LLM registers as a service in CapabilityRegistry."""
        from argumentation_analysis.core.capability_registry import (
            CapabilityRegistry,
        )
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        registry = CapabilityRegistry()
        registry.register_service(
            "local_llm",
            service_class=LocalLLMService,
            capabilities=["local_llm_inference", "chat_completion"],
        )

        providers = registry.find_for_capability("local_llm_inference")
        assert len(providers) == 1
        assert providers[0].name == "local_llm"


class TestLocalLLMServiceAPI:
    """Test the service API contract."""

    def test_get_status_details(self):
        """Status details return expected structure."""
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        service = LocalLLMService(endpoint="http://localhost:5001/v1", model="test")
        status = service.get_status_details()

        assert status["service"] == "local_llm"
        assert "endpoint" in status
        assert "model" in status

    @pytest.mark.asyncio
    async def test_is_available_unreachable(self):
        """is_available returns False when endpoint unreachable."""
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        service = LocalLLMService(endpoint="http://localhost:99999/v1")
        with patch("httpx.AsyncClient", _unreachable_async_client_factory()):
            available = await service.is_available()
        assert available is False

    @pytest.mark.asyncio
    async def test_chat_completion_unreachable(self):
        """chat_completion returns error when endpoint unreachable."""
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        service = LocalLLMService(endpoint="http://localhost:99999/v1")
        with patch("httpx.AsyncClient", _unreachable_async_client_factory()):
            result = await service.chat_completion(
                messages=[{"role": "user", "content": "test"}]
            )
        assert "error" in result

    def test_repr(self):
        """repr shows useful debugging info."""
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        service = LocalLLMService(endpoint="http://localhost:5001/v1", model="test")
        repr_str = repr(service)
        assert "LocalLLMService" in repr_str
        assert "5001" in repr_str


class TestOneDefaultLimit:
    """The three callers of the self-hosted engine wait the same time. Two of
    them used to give up after 60 s while the engine still served the request."""

    def test_the_three_callers_share_the_limit(self, monkeypatch):
        from argumentation_analysis.adapters.french_fallacy_adapter import (
            SelfHostedLLMFallacyDetector,
        )
        from argumentation_analysis.orchestration.invoke_callables import (
            _local_llm_timeout_s,
        )
        from argumentation_analysis.services.local_llm_service import LocalLLMService

        monkeypatch.delenv("SELF_HOSTED_LLM_TIMEOUT", raising=False)

        assert (
            LocalLLMService().timeout
            == SelfHostedLLMFallacyDetector()._timeout
            == _local_llm_timeout_s()
            == 300.0
        )

    async def test_a_silent_timeout_is_named_with_its_limit(self):
        """``str(httpx.ReadTimeout(""))`` is empty: the record said nothing."""
        from argumentation_analysis.adapters.french_fallacy_adapter import (
            SelfHostedLLMFallacyDetector,
        )

        detector = SelfHostedLLMFallacyDetector(
            endpoint="http://local-stub.test/v1", model="stub-model"
        )
        with patch("httpx.AsyncClient", MagicMock(side_effect=httpx.ReadTimeout(""))):
            found = await detector.detect_async("Un texte assez long pour être lu.")

        assert found == []
        assert detector.last_degraded is True
        assert detector.last_error == "ReadTimeout after 300 s"

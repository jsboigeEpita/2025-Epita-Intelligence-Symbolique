from config.unified_config import UnifiedConfig

# -*- coding: utf-8 -*-
"""
Tests unitaires pour le module llm_service.
"""

import unittest
import pytest
import asyncio
import logging
from unittest.mock import MagicMock, patch

import os
import semantic_kernel as sk
from semantic_kernel.functions import KernelArguments
from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion
from argumentation_analysis.core.llm_service import (
    create_llm_service,
    substitute_obsolete_model,
)
from argumentation_analysis.config.settings import DEFAULT_CHAT_MODEL_ID
from openai import AsyncOpenAI, AuthenticationError


class TestLLMService:
    """Tests pour la fonction create_llm_service avec de vrais appels API."""

    @pytest.fixture(autouse=True)
    def setup_and_teardown(self):
        """Initialisation et nettoyage pour chaque test."""
        self.original_env = os.environ.copy()
        # #3062 : le loader unique remplace load_dotenv(override=True) — la
        # valeur posée par l'appelant gagne, même vide (#2472), et un run
        # neutralisé ne charge plus les clés réelles du .env.
        from argumentation_analysis.config.env_loader import EnvironmentManager

        EnvironmentManager()

        self.api_key = os.environ.get("OPENAI_API_KEY")
        # Un .env encore sur un modèle retiré (ex: gpt-5-mini) est substitué par
        # la factory — l'attendu doit suivre la même règle (#1930).
        self.model_id = substitute_obsolete_model(
            os.environ.get("OPENAI_CHAT_MODEL_ID", DEFAULT_CHAT_MODEL_ID)
        )

        yield  # C'est ici que le test s'exécute

        os.environ.clear()
        os.environ.update(self.original_env)

    @pytest.mark.skipif(
        not os.getenv("OPENAI_API_KEY"), reason="OPENAI_API_KEY non disponible"
    )
    def test_create_llm_service_openai_authentic(self):
        """Teste la création d'un vrai service LLM OpenAI."""
        if not self.api_key:
            pytest.skip(
                "La variable d'environnement OPENAI_API_KEY est requise pour ce test."
            )

        service = create_llm_service(
            service_id="test_service", model_id=self.model_id, force_authentic=True
        )

        assert service is not None, "Le service LLM ne devrait pas être None."
        # #2849 : le service authentique est toujours enveloppé par la
        # comptabilité d'usage ; le type SK vivant est le service interne.
        inner = getattr(service, "_inner", service)
        assert isinstance(
            inner, OpenAIChatCompletion
        ), "Le service devrait être une instance de OpenAIChatCompletion."

        # Le modèle attendu dépend du provider actif : en mode OpenRouter
        # (OPENROUTER_BASE_URL + OPENROUTER_API_KEY définis), la factory substitue
        # le slug préfixé OPENROUTER_CHAT_MODEL_ID ; sinon le modèle OpenAI demandé.
        use_openrouter = bool(
            os.environ.get("OPENROUTER_BASE_URL")
            and os.environ.get("OPENROUTER_API_KEY")
        )
        expected_model = (
            substitute_obsolete_model(
                os.environ.get("OPENROUTER_CHAT_MODEL_ID", self.model_id),
                "OPENROUTER_CHAT_MODEL_ID",
            )
            if use_openrouter
            else self.model_id
        )
        assert (
            service.ai_model_id == expected_model
        ), f"L'ID du modèle du service ({service.ai_model_id}) ne correspond pas au modèle attendu ({expected_model})."

    def test_create_llm_service_missing_api_key(self):
        """Teste que la création du service échoue sans aucun provider configuré."""
        # Supprimer temporairement toute clé API de l'environnement : ni OpenAI,
        # ni le couple OpenRouter (base_url + api_key) ne doit rester défini,
        # sinon la factory bascule sur le provider encore configuré.
        for var in (
            "OPENAI_API_KEY",
            "OPENROUTER_API_KEY",
            "OPENROUTER_BASE_URL",
        ):
            os.environ.pop(var, None)

        with pytest.raises(ValueError) as excinfo:
            create_llm_service(
                service_id="test_service", model_id=self.model_id, force_authentic=True
            )

        assert "Aucune clé API LLM définie" in str(excinfo.value)

        assert "OPENAI_API_KEY" in str(excinfo.value)

    # Sans ``force_authentic=True``, ``create_llm_service`` rend sous pytest un
    # ``MockChatCompletion`` : ce test de connectivité répondait au mock (#2604).
    # Forcé, il appelle le LLM réel ; ``requires_api`` le sort donc du gate.
    @pytest.mark.requires_api
    @pytest.mark.skipif(
        not os.getenv("OPENAI_API_KEY"), reason="OPENAI_API_KEY non disponible"
    )
    def test_authentic_llm_call(self):
        """Teste un appel authentique à gpt-5-mini pour valider la connectivité."""

        async def _run_async_test():
            try:
                kernel = sk.Kernel()
                llm_service = create_llm_service(
                    service_id="test_service",
                    model_id=self.model_id,
                    force_authentic=True,
                )
                kernel.add_service(llm_service)

                # Création d'une fonction de prompt simple
                prompt_template = "{{$input}}"
                prompt_function = kernel.add_function(
                    function_name="echo", plugin_name="test", prompt=prompt_template
                )

                prompt = "Bonjour, es-tu là ?"
                result = await kernel.invoke(
                    prompt_function, KernelArguments(input=prompt)
                )

                response_str = str(result).strip()
                assert isinstance(response_str, str)
                assert (
                    len(response_str) > 0
                ), "La réponse du LLM ne devrait pas être vide."
                logging.info(
                    f"Réponse authentique du LLM reçue : '{response_str[:50]}...'"
                )

            except Exception as e:
                pytest.fail(f"L'appel LLM authentique a échoué avec l'exception: {e}")

        asyncio.run(_run_async_test())


# Le bloc if __name__ == '__main__': est retiré car pytest et pytest-asyncio
# gèrent l'exécution des tests, y compris les tests asynchrones.

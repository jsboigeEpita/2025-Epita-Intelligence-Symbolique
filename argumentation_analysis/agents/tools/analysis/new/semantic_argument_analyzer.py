import asyncio
import json
import semantic_kernel as sk
from semantic_kernel.functions import KernelArguments
from argumentation_analysis.core.models.toulmin_model import ToulminAnalysisResult
from argumentation_analysis.core.utils.network_utils import build_async_openai_client


class SemanticArgumentAnalyzer:
    def __init__(
        self,
        api_base_url="http://localhost:8000/v1",
        model_name="Qwen3-1.7B-Toulmin-Analyzer",
    ):
        self.kernel = sk.Kernel()

        # Correction: Instancier un client AsyncOpenAI pour configurer l'URL de base
        client = build_async_openai_client(base_url=api_base_url, api_key="EMPTY")

        # Migration API Semantic Kernel: add_chat_service -> add_service.
        # #2849 — wrapped so the service passes through the one accounting
        # point (inert passthrough in off mode, usage still counted).
        from argumentation_analysis.core.llm_service import _wrap_with_llm_cache
        from argumentation_analysis.services.llm_cache import (
            AccountedOpenAIChatCompletion,
        )

        # #4239 — the accounted service counts one MODEL REQUEST: SK runs the
        # auto-invoke loop inside the connector, so one kernel call can hold
        # several requests and only the last one reaches the caller.
        service = _wrap_with_llm_cache(
            AccountedOpenAIChatCompletion(ai_model_id=model_name, async_client=client)
        )
        self.kernel.add_service(service)

        # No plugin detour (#2145): ToulminPlugin's only function raises
        # NotImplementedError, so ordering the LLM to call it could only
        # burn a turn. The finetuned model produces the Toulmin JSON itself;
        # `run()` parses it into ToulminAnalysisResult.
        self.prompt_function = self.kernel.add_function(
            function_name="toulmin_analysis",
            plugin_name="ToulminOrchestrator",
            prompt=(
                "Analyse le texte suivant selon le modèle argumentatif de Toulmin. "
                "Extrais les composants (claim, data, warrant, et si présents "
                "backing, qualifier, rebuttal) avec, pour chacun, le texte, un "
                "score de confiance et les indices des phrases d'origine. "
                "Réponds uniquement en JSON conforme au modèle ToulminAnalysisResult.\n"
                "Texte : {{$input}}"
            ),
        )

    async def run(self, argument_text: str) -> ToulminAnalysisResult:
        result = await self.kernel.invoke(
            self.prompt_function,
            arguments=KernelArguments(input=argument_text),
        )

        # Based on the v3 plan, the native plugin returns a JSON string.
        # The analyzer is responsible for parsing it into the Pydantic model.
        result_str = str(result)
        if isinstance(result_str, str):
            try:
                analysis_dict = json.loads(result_str)
                return ToulminAnalysisResult(**analysis_dict)
            except json.JSONDecodeError:
                # Handle cases where the result is not a valid JSON string
                # This could be an error message or unexpected output from the LLM
                raise ValueError(f"Failed to decode JSON from LLM result: {result_str}")

        # If the result is already a dict or a Pydantic model (if SK handles it magically)
        if isinstance(result_str, dict):
            return ToulminAnalysisResult(**result_str)
        if isinstance(result_str, ToulminAnalysisResult):
            return result_str

        raise TypeError(f"Unexpected result type from kernel: {type(result_str)}")

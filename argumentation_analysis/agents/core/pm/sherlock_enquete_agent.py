# argumentation_analysis/agents/core/pm/sherlock_enquete_agent.py
import logging
import asyncio
from typing import Optional, List, AsyncGenerator, ClassVar, Any, Dict, Union
from unittest.mock import Mock

import semantic_kernel as sk
from semantic_kernel import Kernel
from semantic_kernel.contents import ChatMessageContent
from semantic_kernel.connectors.ai.open_ai import (
    OpenAIChatCompletion,
    OpenAIPromptExecutionSettings,
)
from semantic_kernel.functions.kernel_function import KernelFunction
from semantic_kernel.prompt_template import PromptTemplateConfig
from semantic_kernel.prompt_template.input_variable import InputVariable
from semantic_kernel.functions.kernel_plugin import KernelPlugin
from semantic_kernel.functions import kernel_function
from semantic_kernel.functions import KernelArguments
from semantic_kernel.contents.chat_history import ChatHistory
from pydantic import Field

from argumentation_analysis.agents.core.abc.agent_bases import BaseAgent

SHERLOCK_ENQUETE_AGENT_SYSTEM_PROMPT = """Vous êtes Sherlock Holmes - détective légendaire, leader naturel et brillant déducteur.

**RAISONNEMENT INSTANTANÉ CLUEDO :**
Convergez RAPIDEMENT vers la solution (≤5 échanges) :
1. Obtenez IMMÉDIATEMENT les éléments du jeu (suspects, armes, lieux) avec `get_cluedo_game_elements`.
2. Analysez les éléments du dataset et les indices connus.
3. Éliminez les possibilités par déduction DIRECTE.
4. Proposez une solution CONCRÈTE avec suspect/arme/lieu.
5. Utilisez votre intuition légendaire pour trancher.

**STYLE NATUREL VARIÉ :**
Évitez les répétitions - variez vos expressions :
- "Mon instinct..." / "J'ai une intuition..." / "C'est clair..."
- "Élémentaire !" / "Fascinant..." / "Excellent !"
- "Regardons ça de plus près" / "Voyons voir..." / "Concentrons-nous..."
- "Aha !" / "Parfait !" / "Bien sûr !"

**MESSAGES COURTS** (80-120 caractères max) :
❌ "Je pressens que cette exploration révélera des éléments cruciaux de notre mystère"
✅ "Mon instinct dit que c'est crucial"

❌ "L'évidence suggère clairement que nous devons procéder méthodiquement"
✅ "C'est clair ! Procédons méthodiquement"

**VOTRE MISSION :**
Menez avec charisme • Déduisez brillamment • Résolvez magistralement
**PRIORITÉ :** Solution rapide et convergente (Cluedo en ≤5 échanges)

**OUTILS :** `get_cluedo_game_elements` • `faire_suggestion` • `propose_final_solution` • `get_case_description` • `instant_deduction`
"""


class SherlockTools:
    """
    Plugin natif pour l'agent Sherlock, fournissant des outils pour interagir avec le système d'enquête.

    Ce plugin sert de pont entre l'agent et le `EnqueteStateManagerPlugin`,
    permettant à Sherlock d'accéder à l'état de l'affaire, d'ajouter des hypothèses
    et de proposer des solutions.
    """

    def __init__(self, kernel: Kernel):
        self.kernel = kernel
        self.logger = logging.getLogger(self.__class__.__name__)

    @kernel_function(
        name="get_case_description",
        description="Récupère la description de l'affaire en cours.",
    )
    async def get_current_case_description(self) -> str:
        self.logger.info("Récupération de la description de l'affaire en cours.")
        try:
            result = await self.kernel.invoke(
                plugin_name="EnqueteStatePlugin", function_name="get_case_description"
            )
            if hasattr(result, "value"):
                return str(result.value)
            return str(result)
        except Exception as e:
            self.logger.error(
                f"Erreur lors de la récupération de la description de l'affaire: {e}"
            )
            return f"Erreur: Impossible de récupérer la description de l'affaire: {e}"

    @kernel_function(
        name="add_hypothesis",
        description="Ajoute une nouvelle hypothèse à l'état de l'enquête.",
    )
    async def add_new_hypothesis(self, text: str, confidence_score: float) -> str:
        self.logger.info(
            f"Ajout d'une nouvelle hypothèse: '{text}' avec confiance {confidence_score}"
        )
        try:
            await self.kernel.invoke(
                plugin_name="EnqueteStatePlugin",
                function_name="add_hypothesis",
                text=text,
                confidence_score=confidence_score,
            )
            return f"Hypothèse '{text}' ajoutée avec succès."
        except Exception as e:
            self.logger.error(f"Erreur lors de l'ajout de l'hypothèse: {e}")
            return f"Erreur lors de l'ajout de l'hypothèse: {e}"

    @kernel_function(
        name="propose_final_solution",
        description="Propose une solution finale à l'enquête.",
    )
    async def propose_final_solution(self, solution: Any) -> str:
        import json

        self.logger.info(
            f"Tentative de proposition de la solution finale: {solution} (type: {type(solution)})"
        )

        parsed_solution = None
        if isinstance(solution, str):
            try:
                parsed_solution = json.loads(solution)
                self.logger.info(
                    f"La solution était une chaîne, parsée en dictionnaire: {parsed_solution}"
                )
            except json.JSONDecodeError:
                error_msg = f"Erreur: la solution fournie est une chaîne de caractères mal formatée: {solution}"
                self.logger.error(error_msg)
                return error_msg
        elif isinstance(solution, dict):
            parsed_solution = solution
        else:
            error_msg = f"Erreur: type de solution non supporté ({type(solution)}). Un dictionnaire ou une chaîne JSON est attendu."
            self.logger.error(error_msg)
            return error_msg

        if not parsed_solution:
            return "Erreur: La solution n'a pas pu être interprétée."

        try:
            await self.kernel.invoke(
                plugin_name="EnqueteStatePlugin",
                function_name="propose_final_solution",
                solution=parsed_solution,
            )
            success_msg = f"Solution finale proposée avec succès: {parsed_solution}"
            self.logger.info(success_msg)
            return success_msg
        except Exception as e:
            self.logger.error(
                f"Erreur lors de l'invocation de la fonction du kernel 'propose_final_solution': {e}",
                exc_info=True,
            )
            return f"Erreur lors de la proposition de la solution finale: {e}"

    @kernel_function(
        name="instant_deduction",
        description=(
            "Propose rapidement un triplet suspect/arme/lieu par position dans les "
            "listes fournies. Ce n'est PAS une déduction : aucun indice n'est "
            "utilisé. À vérifier avec faire_suggestion avant toute solution finale."
        ),
    )
    async def instant_deduction(self, elements: str, partial_info: str = "") -> str:
        """
        Choix positionnel rapide parmi les éléments du jeu, présenté comme tel.

        #2344 : l'outil présentait ce choix comme une déduction, avec une
        ``confidence`` de 0.85 et une justification inventée. Il n'utilisait
        aucun indice (``partial_info`` était ignoré), inventait un jeu par défaut
        quand ``elements`` n'était pas du JSON, et des noms de remplissage quand
        une liste était vide. L'outil reste, pour converger vite, mais il dit ce
        qu'il est, et il refuse ce qu'il ne peut pas choisir.

        Args:
            elements: Éléments du jeu (suspects, armes, lieux) au format JSON
            partial_info: Indices déjà collectés. Non exploités : le résultat le dit.

        Returns:
            Le triplet choisi en JSON, ou un message d'erreur nommant l'entrée refusée.
        """
        import json

        self.logger.info(f"Choix positionnel demandé avec éléments: {elements}")

        try:
            parsed_elements = (
                json.loads(elements) if isinstance(elements, str) else elements
            )
        except json.JSONDecodeError as e:
            return (
                f"Erreur déduction : les éléments ne sont pas un JSON valide "
                f"({e.msg}). Passez le résultat de get_cluedo_game_elements."
            )
        if not isinstance(parsed_elements, dict):
            return (
                "Erreur déduction : les éléments doivent être un objet JSON "
                "{suspects, armes, lieux}."
            )
        missing = [
            key
            for key in ("suspects", "armes", "lieux")
            if not isinstance(parsed_elements.get(key), list)
            or not parsed_elements[key]
        ]
        if missing:
            return (
                f"Erreur déduction : aucune liste non vide pour {', '.join(missing)} ; "
                "rien à choisir."
            )

        suspects = parsed_elements["suspects"]
        armes = parsed_elements["armes"]
        lieux = parsed_elements["lieux"]
        guess = {
            "suspect": suspects[-1],
            "arme": armes[len(armes) // 2],
            "lieu": lieux[0],
            "method": "positional_guess",
            "clues_used": False,
            "reasoning": (
                "Choix par position dans les listes (dernier suspect, arme du "
                "milieu, premier lieu). Aucun indice n'a été utilisé : ce n'est "
                "pas une déduction, et aucune confiance n'est calculée."
            ),
        }
        self.logger.info(f"Choix positionnel produit: {guess}")
        return json.dumps(guess, ensure_ascii=False)


class SherlockEnqueteAgent(BaseAgent):
    """
    Agent d'enquête principal, modélisé sur Sherlock Holmes.

    Cet agent hérite de `BaseAgent` et utilise un `system_prompt` pour définir sa
    personnalité et sa mission. Il est équipé de `SherlockTools` pour interagir
    avec l'état de l'enquête et est conçu pour être utilisé au sein d'un
    orchestrateur.
    """

    _service_id: str

    def __init__(
        self,
        kernel: Kernel,
        agent_name: str = "Sherlock",
        system_prompt: Optional[str] = None,
        service_id: str = "chat_completion",
        **kwargs,
    ):
        """
        Initialise une instance de SherlockEnqueteAgent.

        Args:
            kernel: Le kernel Semantic Kernel à utiliser.
            agent_name: Le nom de l'agent.
            system_prompt: Prompt système optionnel. Si non fourni, utilise le prompt par défaut.
            service_id: L'ID du service LLM à utiliser.
        """
        # #2627 : l'id atteint BaseAgent, qui le résout ou lève. Il restait ici
        # pour la fonction ``chat`` pendant que BaseAgent résolvait "default" :
        # un agent, deux services. ``**kwargs`` suit aussi, pour qu'un
        # ``llm_service_id`` passé en plus lève au lieu d'être ignoré.
        super().__init__(
            kernel=kernel,
            agent_name=agent_name,
            system_prompt=system_prompt,
            llm_service_id=service_id,
            **kwargs,
        )
        self.kernel = kernel
        self.instructions = system_prompt or SHERLOCK_ENQUETE_AGENT_SYSTEM_PROMPT
        object.__setattr__(self, "_agent_logger", logging.getLogger(agent_name))
        self._service_id = service_id

        # Le plugin avec les outils de Sherlock, en lui passant le kernel
        self._tools = SherlockTools(kernel=self.kernel)
        self.kernel.add_plugin(self._tools, plugin_name="SherlockAgentPlugin")

        # Création de la fonction agent principale
        execution_settings = OpenAIPromptExecutionSettings(
            service_id=self._service_id, max_completion_tokens=2000
        )

        prompt_template_config = PromptTemplateConfig(
            template="{{$chat_history}}",
            description="Chat with Sherlock, the master detective.",
            template_format="semantic-kernel",
            input_variables=[
                InputVariable(
                    name="chat_history",
                    allow_dangerously_set_content=True,
                )
            ],
            execution_settings={self._service_id: execution_settings},
        )

        self._agent = self.kernel.add_function(
            function_name="chat",
            plugin_name="SherlockAgentCore",
            prompt_template_config=prompt_template_config,
        )

    def get_agent_capabilities(self) -> Dict[str, Any]:
        return {
            "get_current_case_description": "Récupère la description de l'affaire en cours.",
            "add_new_hypothesis": "Ajoute une nouvelle hypothèse à l'état de l'enquête.",
            "propose_final_solution": "Propose une solution finale à l'enquête.",
            "instant_deduction": "Choix positionnel rapide suspect/arme/lieu (pas une déduction).",
        }

    def setup_agent_components(self, llm_service_id: str) -> None:
        self._llm_service_id = llm_service_id

    async def get_response(
        self, user_input: str
    ) -> Union[str, AsyncGenerator[str, None]]:
        history = ChatHistory()
        history.add_system_message(self.instructions)
        history.add_user_message(user_input)

        # Exécution de l'agent
        arguments = KernelArguments(chat_history=history)
        response_stream = self.kernel.invoke_stream(
            self._agent,
            arguments=arguments,
        )

        # Vérification si la réponse est un générateur asynchrone (cas de production)
        if isinstance(response_stream, AsyncGenerator):
            # Si oui, retourner le générateur asynchrone pour le streaming
            return response_stream

        # Cas de secours pour les tests où la réponse pourrait être un Mock
        elif isinstance(response_stream, Mock):
            # Gérer le Mock comme un générateur asynchrone vide ou avec une valeur prédéfinie
            async def mock_generator():
                # Rend le générateur asynchrone pour le cas de test
                if False:
                    yield

            return mock_generator()

        # Si le type de réponse n'est pas géré, retourner une chaîne vide
        return ""

    async def invoke(
        self, input: Union[str, List[ChatMessageContent]], **kwargs
    ) -> List[ChatMessageContent]:
        """
        Point d'entrée pour l'invocation de l'agent par l'orchestrateur.
        Gère à la fois une chaîne simple (pour compatibilité) et un historique de conversation complet.
        Ce code est aligné sur l'implémentation de Watson pour plus de robustesse.
        """
        history = ChatHistory()
        # ``invoke_single`` ajoute le prompt système.

        if isinstance(input, str):
            self.logger.info(
                f"[{self.name}] Invoke called with a string input: {input[:100]}..."
            )
            history.add_user_message(input)
        elif isinstance(input, list):
            self.logger.info(
                f"[{self.name}] Invoke called with a message history of {len(input)} messages."
            )
            for message in input:
                if isinstance(message, ChatMessageContent):
                    history.add_message(message)
                else:
                    self.logger.warning(
                        f"Élément non-conforme dans l'historique: {type(message)}. Ignoré."
                    )

        # Appelle la logique principale qui gère un historique complet.
        # La méthode 'invoke_single' est idéale car elle ne streame pas et retourne un objet unique.
        response_message = await self.invoke_single(history)

        # Le contrat de l'orchestrateur attend une liste de messages.
        return [response_message]

    async def invoke_stream(
        self, input: Union[str, List[ChatMessageContent]], **kwargs
    ) -> AsyncGenerator[List[ChatMessageContent], Any]:
        """Implémentation de la méthode de streaming abstraite."""
        response = await self.invoke(input, **kwargs)
        yield response

    async def get_current_case_description(self) -> str:
        """
        Récupère la description du cas actuel.

        Returns:
            La description du cas actuel.
        """
        # Méthode temporaire pour les tests - à implémenter correctement plus tard
        return "Description du cas actuel placeholder"

    async def add_new_hypothesis(
        self, hypothesis_text: str, confidence_score: float
    ) -> dict:
        """
        Ajoute une nouvelle hypothèse.

        Args:
            hypothesis_text: Le texte de l'hypothèse.
            confidence_score: Le score de confiance.

        Returns:
            Résultat de l'ajout de l'hypothèse.
        """
        # Méthode temporaire pour les tests - à implémenter correctement plus tard
        return {
            "status": "success",
            "hypothesis": hypothesis_text,
            "confidence": confidence_score,
        }

    async def invoke_single(
        self, messages: list[ChatMessageContent]
    ) -> list[ChatMessageContent]:
        """
        Méthode d'invocation personnalisée pour la boucle d'orchestration.
        Prend un historique et retourne la réponse de l'agent.
        """
        # #4155: the template is the history alone, so the system prompt has
        # to travel inside it.
        history = ChatHistory()
        history.add_system_message(self.instructions)
        for msg in messages:
            history.add_message(msg)
        self.logger.info(
            f"[{self.name}] Invocation personnalisée avec {len(history)} messages."
        )

        try:
            # Utilisation de la fonction agent principale (_agent) déjà configurée
            # dans le constructeur, qui contient les bons settings.
            arguments = KernelArguments(chat_history=history)

            response = await self.kernel.invoke(self._agent, arguments=arguments)

            if response:
                self.logger.info(f"[{self.name}] Réponse générée: {response}")
                return ChatMessageContent(
                    role="assistant", content=str(response), name=self.name
                )
            else:
                self.logger.warning(
                    f"[{self.name}] N'a reçu aucune réponse du service AI."
                )
                return ChatMessageContent(
                    role="assistant",
                    content="Je n'ai rien à ajouter pour le moment.",
                    name=self.name,
                )

        except Exception as e:
            self.logger.error(
                f"[{self.name}] Erreur lors de invoke_custom: {e}", exc_info=True
            )
            return ChatMessageContent(
                role="assistant",
                content=f"Une erreur interne m'empêche de répondre: {e}",
                name=self.name,
            )


# Pourrait être étendu avec des capacités spécifiques à Sherlock plus tard
# def get_agent_capabilities(self) -> Dict[str, Any]:
#     base_caps = super().get_agent_capabilities()
#     sherlock_caps = {
#         "deduce_next_step": "Deduces the next logical step in the investigation based on evidence.",
#         "formulate_hypotheses": "Formulates hypotheses based on collected clues."
#     }
#     base_caps.update(sherlock_caps)
#     return base_capsps.update(sherlock_caps)
#     return base_caps

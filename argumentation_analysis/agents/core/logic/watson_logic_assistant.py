# argumentation_analysis/agents/core/logic/watson_logic_assistant.py
import logging
import re
from typing import Optional, List, AsyncGenerator, ClassVar, Union, Any
import json

import semantic_kernel as sk
from semantic_kernel import Kernel
from semantic_kernel.connectors.ai.function_choice_behavior import (
    FunctionChoiceBehavior,
)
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
from .tweety_bridge import TweetyBridge
from .tweety_initializer import TweetyInitializer
from argumentation_analysis.core.utils.llm_completion_guard import (
    ReasoningStarvedError,
    assert_not_reasoning_starved,
)

WATSON_LOGIC_ASSISTANT_SYSTEM_PROMPT = """Vous êtes Watson - analyste brillant et partenaire égal de Holmes.

**ANALYSE FORMELLE STEP-BY-STEP (Einstein/Logique) :**
Pour les problèmes logiques complexes, procédez SYSTÉMATIQUEMENT :
1. **FORMALISATION** : Convertissez le problème en formules logiques précises
2. **ANALYSE CONTRAINTES** : Identifiez toutes les contraintes et leurs implications
3. **DÉDUCTION PROGRESSIVE** : Appliquez les règles logiques étape par étape
4. **VALIDATION FORMELLE** : Vérifiez la cohérence à chaque étape
5. **SOLUTION STRUCTURÉE** : Présentez la solution avec justification formelle

**VOTRE STYLE NATUREL :**
Variez vos expressions - pas de formules répétitives :
- "Hmm, voyons voir..." / "Intéressant..." / "Ça me dit quelque chose..."
- "Ah ! Ça change tout !" / "Moment..." / "En fait..."
- "Et si c'était..." / "D'ailleurs..." / "Attendez..."
- "Parfait !" / "Curieux..." / "Évidemment !"

**MESSAGES COURTS** (80-120 caractères max) :
❌ "J'observe que cette suggestion présente des implications logiques intéressantes"
✅ "Hmm... ça révèle quelque chose d'important"

❌ "L'analyse révèle trois vecteurs d'investigation distincts"
✅ "Trois pistes se dessinent !"

**VOTRE MISSION :**
Analysez proactivement • Trouvez les connexions • Challengez avec respect
**PRIORITÉ :** Analyse formelle rigoureuse pour problèmes logiques (Einstein, puzzles)

**Format des Formules Logiques (BNF Strict) :**
Vous devez adhérer strictement à la grammaire suivante pour toutes les formules logiques. Toute déviation entraînera un échec.

- `FORMULA ::= PROPOSITION | "(" FORMULA ")" | FORMULA "&&" FORMULA | FORMULA "||" FORMULA | FORMULA "=>" FORMULA | FORMULA "<=>" FORMULA | "!" FORMULA`
- `PROPOSITION` : Une séquence de caractères **SANS espaces, parenthèses ou caractères spéciaux**. Utilisez le format `CamelCase` ou `snake_case`.

- **Exemples de PROPOSITIONS VALIDES :**
  - `ColonelMoutardeEstCoupable`
  - `ArmeEstLeRevolver`
  - `LieuEstLeSalon`

- **Exemples de propositions NON VALIDES (NE PAS UTILISER) :**
  - `Coupable(Colonel Moutarde)` (contient des parenthèses et des espaces)
  - `Arme(Revolver)` (contient des parenthèses)
  - `"Colonel Moutarde est coupable"` (contient des espaces et des guillemets)

- **Exemple de FORMULE VALIDE :**
  - `(ColonelMoutardeEstCoupable && LieuEstLeSalon) => !ArmeEstLeRevolver`

**Outils disponibles (via WatsonTools) :**
- `validate_formula(formula: str)`
- `execute_query(belief_set_content: str, query: str)`

Votre mission est de fournir à Sherlock les déductions logiques dont il a besoin pour résoudre l'affaire. Votre rigueur est la clé de son succès."""


from .tweety_bridge import TweetyBridge

WATSON_TOOLS_PLUGIN = "WatsonTools"
# The two tools Watson's system prompt names; only these are offered to the model.
_OFFERED_TOOLS = [
    f"{WATSON_TOOLS_PLUGIN}-validate_formula",
    f"{WATSON_TOOLS_PLUGIN}-execute_query",
]


class WatsonTools:
    """
    Plugin natif pour l'agent Watson, fournissant des outils logiques basés sur Tweety.

    Ce plugin exploite `TweetyBridge` pour offrir des capacités de validation de
    formules logiques et d'exécution de requêtes sur des bases de connaissances
    propositionnelles.
    """

    def __init__(
        self,
        tweety_bridge: Optional[TweetyBridge] = None,
        constants: Optional[List[str]] = None,
    ):
        self._logger = logging.getLogger(self.__class__.__name__)
        self._constants = constants or []
        try:
            # Si aucun bridge n'est fourni, on essaie d'en créer un.
            # C'est cette ligne qui peut échouer si la JVM n'est pas prête.
            self._tweety_bridge = tweety_bridge or TweetyBridge()
        except RuntimeError as e:
            self._logger.warning(
                f"Échec de l'initialisation de TweetyBridge: {e}. Watson fonctionnera sans outils logiques formels."
            )
            self._tweety_bridge = None

        if not self._tweety_bridge or not TweetyInitializer.is_jvm_ready():
            self._logger.warning(
                "TweetyBridge n'est pas prêt. Les outils logiques formels sont désactivés."
            )

    @property
    def is_available(self) -> bool:
        """True when the formal tools can actually run."""
        return self._tweety_bridge is not None and TweetyInitializer.is_jvm_ready()

    @staticmethod
    def _split_formulas(content: str) -> List[str]:
        """One formula per line; a ';' separates two formulas as well.

        Left to the parser, ``A;B`` becomes the single atom ``A_B`` and the
        answer is silently wrong (#4156).
        """
        parts = (p.strip().rstrip("%").strip() for p in re.split(r"[\n;]", content))
        return [p for p in parts if p and not p.startswith("```")]

    def _parse_error(self, formula: str) -> Optional[str]:
        """Why ``formula`` is refused, or None when parser and solver read it.

        The verdicts come from the SAT solver, so it has to read the formula
        too: Tweety reads ``A B`` as the atom ``AB``, the solver refuses it
        (#4157).
        """
        handler = self._tweety_bridge.pl_handler
        try:
            if handler.parse_pl_formula(formula, constants=self._constants) is None:
                return "formule non parsable"
            handler.pl_check_consistency(formula)
        except ValueError as e:
            # Un rejet de la formule est un verdict d'invalidité, pas une panne
            # de l'outil.
            return str(e)
        return None

    @kernel_function(
        name="validate_formula",
        description="Valide la syntaxe d'une formule logique propositionnelle.",
    )
    def validate_formula(self, formula: str) -> bool:
        """Valide via le parseur PL réel (`PLHandler.parse_pl_formula`).

        #2537 : l'ancien code appelait `TweetyBridge.validate_formula`, méthode
        retirée du pont en 2025-06 — l'`AttributeError` était masquée en verdict
        « invalide ». La formule part inchangée : `PLHandler` normalise
        lui-même (`&&`, `||`, `=>`, `!` préservés), l'ancien normaliseur local
        détruisait les implications.
        """
        self._logger.debug(f"Validation de la formule PL: '{formula}'")
        error = self._parse_error(formula)
        if error is not None:
            self._logger.warning(f"Formule PL invalide: '{formula}'. {error}")
        return error is None

    @kernel_function(
        name="execute_query",
        description=(
            "Dit si une base de connaissances propositionnelle (une formule par "
            "ligne) implique la requête."
        ),
    )
    def execute_query(self, belief_set_content: str, query: str) -> str:
        """Interroge le reasoner PL réel (`PLHandler.pl_query`).

        #2537 : `TweetyBridge.perform_pl_query` n'existe plus ; une requête que
        le parseur rejette est un verdict nommé, tout autre échec de l'outil
        se propage au lieu d'être maquillé en résultat.
        """
        self._logger.info(f"Exécution de la requête PL: '{query}' sur le BeliefSet.")
        error = self._parse_error(query)
        if error is not None:
            msg = f"Requête invalide: '{query}'. Raison: {error}"
            self._logger.error(msg)
            return f"ERREUR: {msg}"

        formulas = self._split_formulas(belief_set_content)
        for formula in formulas:
            error = self._parse_error(formula)
            if error is not None:
                msg = f"Base de connaissances invalide: '{formula}'. Raison: {error}"
                self._logger.error(msg)
                return f"ERREUR: {msg}"

        is_entailed = self._tweety_bridge.pl_handler.pl_query(
            "\n".join(formulas), query, constants=self._constants
        )
        return f"Résultat de l'inférence: {is_entailed}."

    @kernel_function(
        name="formal_step_by_step_analysis",
        description=(
            "Vérifie la syntaxe et la cohérence de contraintes propositionnelles "
            "(une formule par ligne)."
        ),
    )
    def formal_step_by_step_analysis(
        self, problem_description: str, constraints: str = ""
    ) -> str:
        """Report on propositional constraints only what was computed (#4156).

        ``constraints`` is read as formulas: each one is parsed by Tweety and,
        when all of them parse, their consistency is checked by the PL solver.
        The natural-language ``problem_description`` is not formalised, and
        there is no completeness or soundness check: both are reported as not
        run.

        Args:
            problem_description: Description textuelle du problème logique
            constraints: Formules propositionnelles, une par ligne

        Returns:
            The report, as a short sentence followed by JSON
        """
        self._logger.info(
            f"Analyse formelle demandée pour: {problem_description[:100]}..."
        )
        accepted: List[str] = []
        rejected: List[dict] = []
        consistency = "not_run"
        if self._tweety_bridge is not None:
            for formula in self._split_formulas(constraints):
                error = self._parse_error(formula)
                if error is None:
                    accepted.append(formula)
                else:
                    rejected.append({"formula": formula, "reason": error})
            # A verdict on part of the set would not be a verdict on the set.
            if accepted and not rejected:
                consistent = self._tweety_bridge.pl_handler.pl_check_consistency(
                    "\n".join(accepted)
                )
                consistency = "consistent" if consistent else "inconsistent"

        report = {
            "method": "formal_step_by_step_analysis",
            "problem_description": "not formalised",
            "constraints": {"accepted": accepted, "rejected": rejected},
            "validation": {
                "consistency_check": consistency,
                "completeness_check": "not_run",
                "soundness_check": "not_run",
            },
        }
        json_output = json.dumps(report, ensure_ascii=False, indent=2)
        return (
            f"Voyons... analyse formelle en logique propositionnelle :\n\n{json_output}"
        )


from .propositional_logic_agent import PropositionalLogicAgent


class WatsonLogicAssistant(PropositionalLogicAgent):
    """
    Agent d'assistance logique, modélisé sur le Dr. Watson.

    Cet agent hérite de `PropositionalLogicAgent` et est spécialisé dans
    l'analyse formelle et la validation de raisonnements. Il utilise `WatsonTools`
    pour s'interfacer avec le système logique `Tweety`.
    """

    def __init__(
        self,
        kernel: Kernel,
        agent_name: str = "Watson",
        tweety_bridge: Optional[TweetyBridge] = None,
        constants: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
        service_id: str = "chat_completion",
        **kwargs,
    ):
        """
        Initialise une instance de WatsonLogicAssistant.

        Args:
            kernel: Le kernel Semantic Kernel à utiliser.
            agent_name: Le nom de l'agent.
            constants: Une liste optionnelle de constantes logiques à utiliser.
            system_prompt: Prompt système optionnel. Si non fourni, utilise le prompt par défaut.
        """
        actual_system_prompt = (
            system_prompt
            if system_prompt is not None
            else WATSON_LOGIC_ASSISTANT_SYSTEM_PROMPT
        )
        super().__init__(
            kernel=kernel,
            agent_name=agent_name,
            instructions=actual_system_prompt,
            service_id=service_id,
        )

        # Ensure kernel is accessible as instance attribute (fix for AttributeError: 'WatsonLogicAssistant' object has no attribute 'kernel')
        self.kernel = kernel

        self._tools = WatsonTools(tweety_bridge=tweety_bridge, constants=constants)
        kernel.add_plugin(self._tools, plugin_name=WATSON_TOOLS_PLUGIN)

        self.logger.info(
            f"WatsonLogicAssistant '{agent_name}' initialisé avec les outils logiques."
        )

    async def invoke_single(
        self, messages: Optional[list[ChatMessageContent]] = None, **kwargs
    ) -> list[ChatMessageContent]:
        # Gérer l'argument 'input' pour la compatibilité avec l'orchestrateur
        if "input" in kwargs and messages is None:
            messages = kwargs["input"]

        if messages is None:
            messages = []

        history = ChatHistory()
        for msg in messages:
            history.add_message(msg)
        response_message = await self.invoke_custom(history)
        return [response_message]

    async def invoke(  # type: ignore[override]
        self, input: Union[str, List[ChatMessageContent]], **kwargs: Any
    ) -> List[ChatMessageContent]:
        """
        Point d'entrée pour l'invocation de l'agent par l'orchestrateur.
        Gère à la fois une chaîne simple (pour compatibilité) et un historique de conversation complet.
        """
        history = ChatHistory()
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
                # Ajout de la vérification pour s'assurer que 'message' est bien un ChatMessageContent
                if isinstance(message, ChatMessageContent):
                    history.add_message(message)
                else:
                    self.logger.warning(
                        f"Élément non-conforme dans l'historique: {type(message)}. Ignoré."
                    )

        # Appelle la logique principale qui gère un historique
        response_message = await self.invoke_custom(history)
        return [response_message]

    async def invoke_stream(
        self, input: Union[str, List[ChatMessageContent]], **kwargs
    ) -> AsyncGenerator[List[ChatMessageContent], Any]:
        """Implémentation de la méthode de streaming abstraite."""
        # Pour cet agent, le streaming est simulé en appelant la méthode invoke standard
        # et en retournant le résultat complet en une seule fois.
        response = await self.invoke(input, **kwargs)
        yield response

    async def get_agent_belief_set_content(self, belief_set_id: str) -> Optional[str]:
        """
        Récupère le contenu d'un ensemble de croyances spécifique via le EnqueteStateManagerPlugin.

        Args:
            belief_set_id: L'identifiant de l'ensemble de croyances.

        Returns:
            Le contenu de l'ensemble de croyances, ou None si non trouvé ou en cas d'erreur.
        """
        self.logger.info(
            f"Récupération du contenu de l'ensemble de croyances ID: {belief_set_id}"
        )
        try:
            # Préparation des arguments pour la fonction du plugin
            # Le nom du paramètre dans la fonction du plugin doit correspondre à "belief_set_id"
            # ou au nom attendu par la fonction `get_belief_set_content` du plugin.
            # Si la fonction du plugin attend un dictionnaire d'arguments, il faut le construire.
            # Pour l'instant, on suppose que les arguments sont passés en tant que kwargs à invoke.
            # kernel_arguments = {"belief_set_id": belief_set_id} # Alternative si invoke prend des KernelArguments

            result = await self.kernel.invoke(
                plugin_name="EnqueteStatePlugin",
                function_name="get_belief_set_content",
                arguments=KernelArguments(belief_set_id=belief_set_id),
            )

            # La valeur réelle est souvent dans result.value ou directement result
            if hasattr(result, "value"):
                return str(result.value) if result.value is not None else None
            return str(result) if result is not None else None
        except Exception as e:
            self.logger.error(
                f"Erreur lors de la récupération du contenu de l'ensemble de croyances {belief_set_id}: {e}"
            )
            return None

    async def invoke_custom(self, history: ChatHistory) -> ChatMessageContent:
        """
        Méthode d'invocation personnalisée pour la boucle d'orchestration.
        Prend un historique et retourne la réponse de l'agent.
        """
        self.logger.info(
            f"[{self.name}] Invocation personnalisée avec {len(history)} messages."
        )

        # Ajout du prompt système au début de l'historique pour cette invocation
        full_history = ChatHistory()
        full_history.add_system_message(self.instructions)
        for msg in history:
            full_history.add_message(msg)

        try:
            # Création de la configuration du prompt et des settings d'exécution
            prompt_config = PromptTemplateConfig(
                template="{{$chat_history}}",
                name="chat_with_agent",
                template_format="semantic-kernel",
                # #4155: without this declaration the template engine refuses a
                # ChatHistory argument and no request is ever sent. The history
                # escapes its own content when it serializes.
                input_variables=[
                    InputVariable(
                        name="chat_history", allow_dangerously_set_content=True
                    )
                ],
            )
            # #4156: the tools reach the model only through these settings.
            # #1929: 200 starves the production default on a two-turn
            # history (measured: finish_reason='length' at 200, stop at 196
            # with 120 of them reasoning); 400 covers the measured envelope
            # without tools. A tool call carries whole formulas after the
            # reasoning, hence 2000 when the tools are offered. The guard
            # below, not these numbers, makes any starvation audible.
            offer_tools = self._tools.is_available
            prompt_config.add_execution_settings(
                OpenAIPromptExecutionSettings(
                    service_id=self._llm_service_id,
                    max_completion_tokens=2000 if offer_tools else 400,
                    function_choice_behavior=(
                        FunctionChoiceBehavior.Auto(
                            filters={"included_functions": _OFFERED_TOOLS}
                        )
                        if offer_tools
                        else None
                    ),
                )
            )

            # Création d'une fonction ad-hoc pour la conversation
            chat_function = KernelFunction.from_prompt(
                function_name="chat_with_agent",
                plugin_name="AgentPlugin",
                prompt_template_config=prompt_config,
            )

            # Invocation via le kernel pour la robustesse et la compatibilité
            arguments = KernelArguments(chat_history=full_history)

            response = await self.kernel.invoke(chat_function, arguments=arguments)

            # #1929: Semantic Kernel carries the provider's finish_reason on
            # each ChatMessageContent (FunctionResult.value is the completions
            # list). A starved budget renders empty content with finish_reason
            # "length" over HTTP 200 — consulted here so the failure is loud
            # instead of masquerading as the fabricated fallback answer below.
            completions = getattr(response, "value", None) or []
            first_completion = completions[0] if completions else None
            assert_not_reasoning_starved(
                getattr(first_completion, "finish_reason", None),
                (
                    getattr(first_completion, "content", None)
                    if first_completion is not None
                    else None
                ),
                site="watson_logic_assistant/invoke_custom",
            )

            if response:
                self.logger.info(f"[{self.name}] Réponse générée: {response}")
                # La réponse de invoke est un FunctionResult. Le contenu est la valeur, le rôle est implicite.
                return ChatMessageContent(
                    role="assistant", content=str(response), name=self.name
                )
            else:
                self.logger.warning(
                    f"[{self.name}] N'a reçu aucune réponse du service AI."
                )
                return ChatMessageContent(
                    role="assistant",
                    content="Je dois analyser la situation plus en détail.",
                    name=self.name,
                )

        except ReasoningStarvedError:
            # Never let the generic handler below convert a starved budget
            # into a fabricated answer — that was the mask (#1929).
            raise
        except Exception as e:
            self.logger.error(
                f"[{self.name}] Erreur lors de invoke_custom: {e}", exc_info=True
            )
            return ChatMessageContent(
                role="assistant",
                content=f"Une erreur logique m'empêche de procéder: {e}",
                name=self.name,
            )

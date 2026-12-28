#!/usr/bin/env python
"""#3741 (item 197) — the unit's own ``[quote: "…"]`` tail in the per-unit asks,
before and after the fix.

    python scripts/panel/replay_quote_tail_3741.py <cycle>/states [<cycle>/states …]
        [--panel-file <panel.txt>] [--before origin/main] [--after HEAD] [--json <gitignored path>]

The state writer stores every extracted unit as ``{text} [quote: "{quote[:100]}"]``
(``orchestration/state_writers.py``), and the per-unit fallacy walk used to hand
that stored text to its asks. On a recorded cycle the walk cannot be replayed
verbatim: no state holds the prompts it sent. What a FREE replay can measure is
what the walk is HANDED — the asks, rebuilt from the recorded units through the
real entry (``FallacyWorkflowPlugin.run_guided_analysis`` with the per-argument
walk's options) under two revisions of the plugin module:

* ``--before`` — the revision the fix is measured against (``origin/main``);
* ``--after``  — the revision that reads the unit without the tail (``HEAD``).

On every unit the per-argument pass recorded it examined (the production
population that reproduces the record — ``resolve_population`` is the fidelity
control), four paths — the ones production can take:

* ``head`` — the wide net names a candidate whose quote is not located: the
  descent reads the whole unit, or its first 500 characters;
* ``centred`` — the quote is located: the window is centred on it (walked only
  past 500 characters, where it differs from ``head``);
* ``no_candidate`` — the wide net names nothing: the walk falls back to one-shot;
* ``one_shot`` — the timeout retry.

The transport is scripted (a synthetic depth-5 taxonomy, no model call, no
network, no JVM), so the NUMBER of asks per walk is the script's, not a
model's: the reading is the per-unit verdict — does any ask carry the unit's
own tail? — and the count of asks is reported to show both arms send the same
number. What it does NOT measure: what the model ANSWERS. Whether a recorded
justification changes once the tail is no longer part of the unit is for a
paid pass to say.

Two more readings ride along, because the fix's premise needs them:

* **survival** — on the after arm, do the tail's words still reach the asks,
  through the frame's own line (« the document's own words where this unit was
  extracted »)? The fix claims the walk loses nothing; this counts it;
* **the record's side** — on the recorded states alone, how many fallacy
  records target a tail-carrying unit, and how many of their justifications
  reproduce the passage the tail carries (the same passage the frame hands
  over on both arms — so this names a population, never a cause).

The instrument refuses what would make its reading mean nothing (exit ``3``):
two arms at one revision; arms that differ in another production file under
``argumentation_analysis/`` (it swaps the plugin module alone); a working tree
that differs from the after revision there (the plugin is read from ``git
show``, everything else from the tree); a positive control that does not see
the tail on the before arm and see it gone on the after arm; a path of the
walk that raises. Exit ``2`` when no state carries a per-argument record — a
zero over no state is not a measurement. Counts and opaque labels only: no
unit text, no document words ever reach the output (``--json`` is refused
outside a gitignored path, and the plugin's own INFO logging — a unit's first
characters — is silenced while the replay runs).

Labels are the panel's own positions (``d<N>``) — ``--panel-file``, or by
default the panel the first cycle recorded — and ``s<N>`` without one (#3910).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import copy
import importlib.util
import json
import logging
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional, Tuple
from unittest.mock import MagicMock, create_autospec, patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel._common import (  # noqa: E402
    REPO_ROOT,
    OutputRefused,
    doc_labels,
    docs_in,
    ensure_gitignored,
    labels_note,
    load_state,
    render_provenance,
    resolve_panel,
)

INSTRUMENT = Path(__file__).resolve()

#: The one production file this replay swaps between its two arms.
PLUGIN_MODULE = "argumentation_analysis.plugins.fallacy_workflow_plugin"
PLUGIN_PATH = "argumentation_analysis/plugins/fallacy_workflow_plugin.py"
PRODUCTION_PACKAGE = "argumentation_analysis"
ARM_CLASS = "FallacyWorkflowPlugin"

#: The writer's tail notation, at the end of a stored unit.
TAIL = re.compile(r'\[quote: "(.*)"\]\s*$', re.DOTALL)
#: #3978's sentence — on an arm that still carries it, a second tail-reading.
MARKER = "THE UNIT'S [quote:"

ARMS = ("before", "after")
KINDS = ("wide_net", "one_shot", "navigation", "leaf", "other")
PATHS = ("head", "centred", "no_candidate", "one_shot")

#: Above this length a located quote moves the descent's window (#3376).
DESCENT_WINDOW = 500
#: Below this a run of the tail's words in a justification is not read as one.
RUN_READ = 28

EXIT_OK = 0
EXIT_NOTHING = 2
EXIT_REFUSED = 3

#: The positive control's unit — synthetic, the born-red witness's own text.
CONTROL_UNIT = (
    "la conclusion s'impose d'elle-meme sans qu'aucune preuve nouvelle soit apportee"
)
CONTROL_INNER = (
    "les mots du document que l unite reprend, tels que le document les ecrit"
)

LEAF_PK = "41111"


class Refused(Exception):
    """The replay cannot mean anything on what it was asked."""


# ---------------------------------------------------------------------------
# The arms
# ---------------------------------------------------------------------------


def _git(repo_root: Path, *query: str) -> "subprocess.CompletedProcess[bytes]":
    return subprocess.run(
        ["git", "-C", str(repo_root), *query], capture_output=True, check=False
    )


def load_arm(rev: str, repo_root: Path = REPO_ROOT) -> Tuple[Any, str]:
    """The plugin's class at ``rev``, and that commit's sha.

    The module is read with ``git show`` — never the working tree — and
    executed under its canonical name (the plugin imports by absolute name);
    the name is given back afterwards to whatever the process held before.
    """
    sha = _git(repo_root, "rev-parse", "--verify", f"{rev}^{{commit}}")
    if sha.returncode != 0:
        raise Refused(f"--before/--after: {rev!r} is not a commit this checkout holds")
    commit = sha.stdout.decode().strip()
    shown = _git(repo_root, "show", f"{commit}:{PLUGIN_PATH}")
    if shown.returncode != 0:
        raise Refused(f"{PLUGIN_PATH} is not in {rev!r}")
    previous = sys.modules.get(PLUGIN_MODULE)
    module: Any = None
    try:
        with tempfile.TemporaryDirectory(prefix="quote-tail-arm-") as folder:
            target = Path(folder) / Path(PLUGIN_PATH).name
            target.write_bytes(shown.stdout)
            spec = importlib.util.spec_from_file_location(PLUGIN_MODULE, target)
            if spec is None or spec.loader is None:
                raise Refused(f"the plugin module at {rev!r} cannot be loaded")
            module = importlib.util.module_from_spec(spec)
            sys.modules[PLUGIN_MODULE] = module
            try:
                spec.loader.exec_module(module)
            except BaseException as exc:
                raise Refused(
                    f"the plugin module at {rev!r} does not import: {type(exc).__name__}"
                ) from exc
    finally:
        if previous is None:
            sys.modules.pop(PLUGIN_MODULE, None)
        else:
            sys.modules[PLUGIN_MODULE] = previous
    cls = getattr(module, ARM_CLASS, None)
    if cls is None:
        raise Refused(f"the plugin module at {rev!r} defines no {ARM_CLASS}")
    return cls, commit


def production_diff(
    before_sha: str, after_sha: str, repo_root: Path = REPO_ROOT
) -> List[str]:
    """The production files two revisions differ in, sorted."""
    done = _git(
        repo_root,
        "diff",
        "--name-only",
        before_sha,
        after_sha,
        "--",
        f"{PRODUCTION_PACKAGE}/",
    )
    return sorted(done.stdout.decode("utf-8").split()) if done.returncode == 0 else []


def tree_diff(after_sha: str, repo_root: Path = REPO_ROOT) -> List[str]:
    """The production files the WORKING TREE differs from a revision in."""
    done = _git(
        repo_root, "diff", "--name-only", after_sha, "--", f"{PRODUCTION_PACKAGE}/"
    )
    return sorted(done.stdout.decode("utf-8").split()) if done.returncode == 0 else []


def arms_refusal(before_sha: str, after_sha: str, changed: List[str]) -> Optional[str]:
    """Why the two arms cannot be read against each other, or ``None``."""
    if before_sha == after_sha:
        return (
            f"the two arms are one revision ({before_sha[:9]}): the tail is handed "
            "on both or on neither — nothing to compare"
        )
    others = [path for path in changed if path != PLUGIN_PATH]
    if changed != [PLUGIN_PATH]:
        first = others[0] if others else "the plugin module is the same on both"
        return (
            f"the arms differ in {len(others)} other production file(s) under "
            f"{PRODUCTION_PACKAGE}/ ({first}): this replay swaps the plugin module "
            "alone — the statements and the frame are built by one arm's code for both"
        )
    return None


def tree_refusal(after_sha: str, changed: List[str]) -> Optional[str]:
    """Why the working tree cannot carry the after arm's rest, or ``None``."""
    if not changed:
        return None
    return (
        f"the working tree differs from the after revision ({after_sha[:9]}) in "
        f"{len(changed)} production file(s) (first: {changed[0]}): the plugin would be "
        "read from the revision and everything else from the tree"
    )


# ---------------------------------------------------------------------------
# The scripted walk
# ---------------------------------------------------------------------------


def _taxonomy() -> List[Dict[str, str]]:
    """A synthetic depth-5 chain: a root, three inner nodes, a leaf."""
    data: List[Dict[str, str]] = []
    for depth, path, pk, wording in [
        (1, "4", "4", "Erreur de raisonnement"),
        (2, "4.1", "41", "Causalité douteuse"),
        (3, "4.1.1", "411", "Pétition de principe"),
        (4, "4.1.1.1", "4111", "Argument circulaire"),
        (5, "4.1.1.1.1", LEAF_PK, "Cercle cartésien"),
    ]:
        data.append(
            {
                "PK": pk,
                "path": path,
                "depth": str(depth),
                "text_fr": wording,
                "text_en": wording,
                "desc_fr": f"desc {pk}",
                "desc_en": f"desc {pk}",
                "Famille": "test",
                "Sous-Famille": wording,
                "nom_vulgarisé": wording,
                "example_fr": "",
                "example_en": "",
            }
        )
    return data


def _root_answer(quote: str = "") -> str:
    """A wide-net reply naming the depth-3 node, with the quote the script gives."""
    return json.dumps(
        [
            {
                "fallacy_name": "Pétition de principe",
                "root_category": "Erreur de raisonnement",
                "confidence": 0.9,
                "quote": quote,
            }
        ]
    )


def _one_shot_answer() -> str:
    return json.dumps(
        {
            "fallacy_name": "Appel à l'autorité",
            "taxonomy_pk": "4",
            "explanation": "witness",
            "confidence": 0.5,
        }
    )


def _call(name: str, **arguments: Any) -> Any:
    from semantic_kernel.contents import FunctionCallContent

    return FunctionCallContent(name=name, arguments=json.dumps(arguments))


def _script() -> List[Any]:
    """The descent the script walks: two navigation asks, then the leaf's."""
    return [
        _call("explore_branch", node_pk="4111"),
        _call("explore_branch", node_pk=LEAF_PK),
        _call(
            "confirm_fallacy",
            node_pk=LEAF_PK,
            justification="Le locuteur commet le geste.",
            confidence="high",
            matches=True,
            move_author="speaker",
        ),
    ]


def paths_for(stored: str) -> Dict[str, Dict[str, Any]]:
    """The production paths, as an arm reading ``stored`` can take them."""
    out: Dict[str, Dict[str, Any]] = {
        "head": {"wide_net_answer": _root_answer()},
        "no_candidate": {"wide_net_answer": "[]"},
        "one_shot": {"use_one_shot": True},
    }
    match = TAIL.search(stored)
    own = stored[: match.start()].rstrip() if match else stored
    if len(stored) > DESCENT_WINDOW and len(own) >= 60:
        middle = len(own) // 2
        # A verbatim slice of the unit's own words: located on both arms, in
        # the unit and not in the tail.
        out["centred"] = {"wide_net_answer": _root_answer(own[middle : middle + 40])}
    return out


def kind_of(prompt: str) -> str:
    """Which ask of the walk a prompt is, read on the prompt's own opening."""
    if prompt.startswith("Analyze this text exhaustively"):
        return "wide_net"
    if prompt.startswith("Analyze the following text:"):
        return "one_shot"
    if "You reached a LEAF node in the fallacy taxonomy" in prompt:
        return "leaf"
    if "You are navigating the fallacy taxonomy" in prompt:
        return "navigation"
    return "other"


def _request_value(value: Any) -> Any:
    """Normalize transport inputs without silently discarding unknown objects."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_request_value(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("request mapping has non-string keys")
        return {key: _request_value(item) for key, item in value.items()}
    from pydantic import BaseModel

    if isinstance(value, BaseModel):
        return _request_value(value.model_dump(mode="json"))
    raise ValueError("unsupported request input")


def _capture_chat_request(
    method: str,
    chat_history: Any,
    settings: Any,
    kwargs: Dict[str, Any],
    kernel: Any = None,
) -> Dict[str, Any]:
    """Capture message objects, settings and explicit transport kwargs in memory.

    This is the service boundary, not the SDK HTTP payload. Kernel metadata
    includes all registered functions, not necessarily the SDK's filtered tools.
    """
    messages = getattr(chat_history, "messages", None)
    if not isinstance(messages, list):
        raise ValueError("chat history has no message list")
    captured = {
        "method": method,
        "messages": _request_value(messages),
        "settings": _request_value(settings),
        "kwargs": _request_value(kwargs),
    }
    if kernel is not None:
        captured["kernel_functions"] = _request_value(
            kernel.get_full_list_of_function_metadata()
        )
        captured["function_choice_behavior"] = _request_value(
            settings.function_choice_behavior
        )
        # Mirror the OpenAI connector's local function-choice configuration.
        # This is still not the eventual HTTP payload or a live transport capture.
        from semantic_kernel.connectors.ai.function_calling_utils import (
            update_settings_from_function_call_configuration,
        )

        configured = copy.deepcopy(settings)
        behavior = configured.function_choice_behavior
        if behavior is not None:
            behavior.configure(
                kernel=kernel,
                update_settings_callback=update_settings_from_function_call_configuration,
                settings=configured,
            )
        captured["configured_settings"] = _request_value(configured)
    return captured


async def walk(
    cls: Any,
    stored: str,
    statements: List[Dict[str, str]],
    frame: Dict[str, str],
    author: Optional[str],
    *,
    use_one_shot: bool = False,
    wide_net_answer: Optional[str] = None,
    captured_requests: Optional[List[Dict[str, Any]]] = None,
    captured_sdk_requests: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Optional[List[str]], str]:
    """The real entry once, on one path: the prompts it sent, or an error's type."""
    from semantic_kernel import Kernel
    from semantic_kernel.contents import AuthorRole

    class _FakePlugins:
        def __contains__(self, name: str) -> bool:
            return True

        def __getitem__(self, name: str) -> Any:
            return MagicMock()

    class _ScriptedTransport:
        """Answers every call with the scripted reply; records the prompts."""

        def __init__(self) -> None:
            self.prompts: List[str] = []
            self._descent = _script()
            self._sdk_service: Any = None
            self._sdk_client: Any = None
            if captured_sdk_requests is not None:
                import httpx2
                from openai import AsyncOpenAI
                from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion

                def refuse_network(request: Any) -> Any:
                    raise RuntimeError("network forbidden in scripted capture")

                http = httpx2.AsyncClient(
                    transport=httpx2.MockTransport(refuse_network)
                )
                self._sdk_client = AsyncOpenAI(
                    api_key="synthetic", max_retries=0, http_client=http
                )
                self._sdk_client.chat.completions.create = self._sdk_create
                self._sdk_service = OpenAIChatCompletion(
                    ai_model_id="synthetic", async_client=self._sdk_client
                )

        async def _sdk_create(self, **kwargs: Any) -> Any:
            from openai.types.chat import ChatCompletion

            assert captured_sdk_requests is not None
            captured_sdk_requests.append(_request_value(kwargs))
            if kwargs.get("tools"):
                call = (
                    self._descent.pop(0)
                    if self._descent
                    else _call("conclude_no_fallacy", reason="script exhausted")
                )
                message: Dict[str, Any] = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "synthetic-call",
                            "type": "function",
                            "function": {
                                "name": call.name,
                                "arguments": call.arguments,
                            },
                        }
                    ],
                }
                reason = "tool_calls"
            else:
                messages = kwargs.get("messages", [])
                prompt = "\n".join(
                    str(m.get("content", ""))
                    for m in messages
                    if m.get("role") == "user"
                )
                content = (
                    (_root_answer() if wide_net_answer is None else wide_net_answer)
                    if prompt.startswith("Analyze this text exhaustively")
                    else _one_shot_answer()
                )
                message = {"role": "assistant", "content": content}
                reason = "stop"
            return ChatCompletion.model_validate(
                {
                    "id": "synthetic",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "synthetic",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": reason,
                            "message": message,
                        }
                    ],
                }
            )

        def _users(self, chat_history: Any) -> List[str]:
            messages = getattr(chat_history, "messages", None) or []
            return [
                str(message.content)
                for message in messages
                if getattr(message, "role", None) == AuthorRole.USER
            ]

        async def get_chat_message_contents(
            self,
            chat_history: Any = None,
            settings: Any = None,
            kernel: Any = None,
            **kw: Any,
        ) -> List[Any]:
            if captured_requests is not None:
                if not isinstance(kernel, Kernel):
                    raise ValueError("capture requires a real kernel")
                captured_requests.append(
                    _capture_chat_request(
                        "get_chat_message_contents", chat_history, settings, kw, kernel
                    )
                )
            self.prompts.append("\n".join(self._users(chat_history)))
            if self._sdk_service is not None:
                response = await self._sdk_service.get_chat_message_contents(
                    chat_history=chat_history, settings=settings, kernel=kernel, **kw
                )
                if not isinstance(response, list):
                    raise ValueError("SDK response is not a list")
                return response
            reply = (
                self._descent.pop(0)
                if self._descent
                else _call("conclude_no_fallacy", reason="script exhausted")
            )
            return [SimpleNamespace(items=[reply])]

        async def get_chat_message_content(
            self,
            chat_history: Any = None,
            settings: Any = None,
            kernel: Any = None,
            **kw: Any,
        ) -> str:
            if captured_requests is not None:
                if not isinstance(kernel, Kernel):
                    raise ValueError("capture requires a real kernel")
                captured_requests.append(
                    _capture_chat_request(
                        "get_chat_message_content", chat_history, settings, kw, kernel
                    )
                )
            prompt = "\n".join(self._users(chat_history))
            self.prompts.append(prompt)
            if self._sdk_service is not None:
                return str(
                    await self._sdk_service.get_chat_message_content(
                        chat_history=chat_history,
                        settings=settings,
                        kernel=kernel,
                        **kw,
                    )
                )
            if prompt.startswith("Analyze this text exhaustively"):
                return _root_answer() if wide_net_answer is None else wide_net_answer
            return _one_shot_answer()

    def _slave_kernel() -> Any:
        kernel = create_autospec(Kernel, instance=True)
        kernel.plugins = {"Exploration": _FakePlugins()}
        return kernel

    service = _ScriptedTransport()
    plugin = cls(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=service,
        taxonomy_data=_taxonomy(),
    )
    if captured_requests is None and captured_sdk_requests is None:
        plugin._create_one_shot_kernel = lambda: (MagicMock(), MagicMock())
        plugin._create_slave_kernel = lambda: (_slave_kernel(), MagicMock())
    try:
        # The scripted transport is not an SK service. Preserve the revision's
        # real kernel/settings factories, but prevent registration of that double.
        scope = (
            patch.object(Kernel, "add_service", return_value=None)
            if captured_requests is not None or captured_sdk_requests is not None
            else contextlib.nullcontext()
        )
        with scope:
            await plugin.run_guided_analysis(
                argument_text=stored,
                use_one_shot=use_one_shot,
                document_statements=statements,
                document_frame=frame,
                allow_no_proposition=True,
                stated_author=author,
            )
    except Exception as error:  # noqa: BLE001 — counted by type, never printed
        return None, type(error).__name__
    finally:
        if service._sdk_client is not None:
            await service._sdk_client.close()
    return service.prompts, ""


# ---------------------------------------------------------------------------
# One unit
# ---------------------------------------------------------------------------


def _blank_arm() -> Dict[str, Any]:
    return {
        "asks": 0,
        "carrying": 0,
        "marker": 0,
        "units": 0,
        "by_kind": {kind: [0, 0, 0] for kind in KINDS},
        "by_path": {path: [0, 0, 0] for path in PATHS},
        "errors": {},
    }


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


@contextlib.contextmanager
def _quiet_plugin() -> Iterator[None]:
    """The plugin logs a unit's first characters at INFO: with logging so
    configured, a ``2>&1`` of this replay would carry document words out. Both
    arms execute under the one logger name."""
    logger = logging.getLogger(PLUGIN_MODULE)
    held = logger.disabled
    logger.disabled = True
    try:
        yield
    finally:
        logger.disabled = held


def _tail_of(stored: str) -> Optional[str]:
    """The writer's tail as the asks would carry it, or ``None``."""
    match = TAIL.search(stored)
    return match.group(0).strip() if match else None


async def replay_unit(
    classes: Dict[str, Any],
    stored: str,
    statements: List[Dict[str, str]],
    frame: Dict[str, str],
    author: Optional[str],
) -> Dict[str, Any]:
    """One stored unit through the real entry, on every path, under every arm.

    ``stored`` is handed to both arms as production hands it — reading the
    unit apart from its tail is the after arm's own act. The prompts stay in
    memory, for the survival reading; nothing here prints them.
    """
    tail = _tail_of(stored)
    counts: Dict[str, Any] = {"tail": tail is not None}
    for arm, cls in classes.items():
        counts[arm] = _blank_arm()
        counts[arm]["prompts"] = []
        for path, options in paths_for(stored).items():
            prompts, error = await walk(
                cls, stored, statements, frame, author, **options
            )
            if prompts is None:
                counts[arm]["errors"][error] = counts[arm]["errors"].get(error, 0) + 1
                continue
            counts[arm]["prompts"].extend(prompts)
            for prompt in prompts:
                kind = kind_of(prompt)
                carries = 1 if (tail is not None and tail in prompt) else 0
                marker = 1 if MARKER in prompt else 0
                for slot in (
                    counts[arm]["by_kind"][kind],
                    counts[arm]["by_path"][path],
                ):
                    slot[0] += 1
                    slot[1] += carries
                    slot[2] += marker
                counts[arm]["asks"] += 1
                counts[arm]["carrying"] += carries
                counts[arm]["marker"] += marker
        counts[arm]["units"] = 1 if counts[arm]["carrying"] else 0
    return counts


def survives(
    counts: Dict[str, Any], arm: str, passage: str, kind: Optional[str] = None
) -> bool:
    """Do a passage's words still reach this arm's asks (optionally one kind's)?"""
    needle = _norm(passage)
    prompts = counts[arm]["prompts"]
    if kind is not None:
        prompts = [prompt for prompt in prompts if kind_of(prompt) == kind]
    return bool(needle) and any(needle in _norm(prompt) for prompt in prompts)


async def positive_control(classes: Dict[str, Any]) -> Optional[str]:
    """Why the instrument's reading would mean nothing, or ``None``.

    On a synthetic unit (never a corpus one): the script must walk the wide
    net, the navigation, the leaf and the one-shot asks on both arms, the
    before arm must hand the tail, the after arm must not, and both must send
    the same number of asks.
    """
    stored = f'{CONTROL_UNIT} [quote: "{CONTROL_INNER}"]'
    counts = await replay_unit(classes, stored, [], {}, None)
    for arm in classes:
        kinds = sorted(kind for kind, row in counts[arm]["by_kind"].items() if row[0])
        if (
            kinds != ["leaf", "navigation", "one_shot", "wide_net"]
            or counts[arm]["errors"]
        ):
            return (
                f"control: the {arm} arm did not walk the scripted descent "
                f"(ask kinds seen: {kinds}, errors: {counts[arm]['errors']})"
            )
    if not counts["before"]["carrying"]:
        return "control: the before arm hands no tail — the instrument does not see it"
    if counts["after"]["carrying"]:
        return (
            "control: the after arm still hands the tail on "
            f"{counts['after']['carrying']} ask(s) — nothing is repaired on this pair"
        )
    if counts["before"]["asks"] != counts["after"]["asks"]:
        return (
            "control: the arms send different numbers of asks "
            f"({counts['before']['asks']} and {counts['after']['asks']}) — a count "
            "would not read against the other"
        )
    return None


# ---------------------------------------------------------------------------
# The recorded states
# ---------------------------------------------------------------------------


def longest_run(passage: str, where: str) -> int:
    """The longest run of ``passage``'s characters found in ``where``."""
    best = 0
    for start in range(len(passage)):
        for stop in range(start + best + 1, len(passage) + 1):
            if passage[start:stop] in where:
                best = stop - start
            else:
                break
    return best


def findings_of(state: Dict[str, Any]) -> Dict[str, int]:
    """The record's side, on the recorded state alone."""
    arguments = state.get("identified_arguments")
    fallacies = state.get("identified_fallacies")
    arguments = arguments if isinstance(arguments, dict) else {}
    rows = {
        "records": 0,
        "with_unit": 0,
        "unit_tail": 0,
        "justification_whole_passage": 0,
        "justification_run": 0,
        "justification_notation": 0,
    }
    for record in (fallacies if isinstance(fallacies, dict) else {}).values():
        if not isinstance(record, dict):
            continue
        rows["records"] += 1
        stored = str(arguments.get(record.get("target_argument_id")) or "")
        if not stored:
            continue
        rows["with_unit"] += 1
        match = TAIL.search(stored)
        if match is None:
            continue
        rows["unit_tail"] += 1
        justification = _norm(str(record.get("justification") or ""))
        passage = _norm(match.group(1))
        rows["justification_notation"] += 1 if "[quote" in justification else 0
        if not passage:
            continue
        run = longest_run(passage, justification)
        # A passage shorter than a run is held whole by any justification that
        # quotes it: that is not the reading this count is for.
        whole = len(passage) >= RUN_READ and run == len(passage)
        rows["justification_whole_passage"] += 1 if whole else 0
        rows["justification_run"] += 1 if run >= RUN_READ else 0
    return rows


def _hydrate(state: Dict[str, Any]) -> Any:
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from scripts.panel.act_replay_live import hydrate

    return hydrate(state, UnifiedAnalysisState)


def _blank_row(population_kind: str) -> Dict[str, Any]:
    return {
        "record": False,
        "population": population_kind,
        "recorded": 0,
        "added_by": 0,
        "walked": 0,
        "tail": 0,
        "own_text_le_20": 0,
        "stripped_empty": 0,
        "survive_any": 0,
        "survive_wide_net": 0,
        "tail_chars": [],
        "findings": {},
        "before": _blank_arm(),
        "after": _blank_arm(),
    }


async def replay_states(directory: Path, classes: Dict[str, Any]) -> Dict[str, Any]:
    """Every state of one cycle: a row per document, keyed by document id.

    A state without a per-argument record (nothing was walked on it) keeps a
    row for the record's side and is not walked.
    """
    from argumentation_analysis.orchestration import invoke_callables as ic
    from scripts.panel import _common as c

    rows: Dict[str, Dict[str, Any]] = {}
    for doc in docs_in(directory):
        state = load_state(directory, doc)
        population, kind = c.resolve_population(state)
        row = _blank_row(kind)
        rows[doc] = row
        row["findings"] = findings_of(state)
        record = (state.get("analysis_coverage") or {}).get("fallacy_per_argument")
        if not isinstance(record, dict) or "unit_ids" not in record:
            continue
        row["record"] = True
        texts = {unit.unit_id: (unit.text or "").strip() for unit in population}
        added = set((record.get("added_by") or {}).keys())
        ns = _hydrate(state)
        for unit_id in record.get("unit_ids") or []:
            row["recorded"] += 1
            row["added_by"] += 1 if unit_id in added else 0
            stored = texts.get(unit_id)
            if not stored:
                continue
            row["walked"] += 1
            counts = await replay_unit(
                classes,
                stored,
                ic._document_statements_for_unit(ns, unit_id, stored),
                ic._document_frame_for_unit(ns, unit_id, stored),
                ic._stated_author_for_unit(ns, unit_id),
            )
            match = TAIL.search(stored)
            if match is not None:
                own = stored[: match.start()].rstrip()
                row["tail"] += 1
                row["tail_chars"].append(len(stored) - len(own))
                row["own_text_le_20"] += 1 if len(own.strip()) <= 20 else 0
                row["stripped_empty"] += 1 if not own else 0
                row["survive_any"] += (
                    1 if survives(counts, "after", match.group(1)) else 0
                )
                row["survive_wide_net"] += (
                    1
                    if survives(counts, "after", match.group(1), kind="wide_net")
                    else 0
                )
            for arm in classes:
                for key in ("asks", "carrying", "marker", "units"):
                    row[arm][key] += counts[arm][key]
                for table in ("by_kind", "by_path"):
                    for name, slot in counts[arm][table].items():
                        for index in range(3):
                            row[arm][table][name][index] += slot[index]
                for name, count in counts[arm]["errors"].items():
                    row[arm]["errors"][name] = row[arm]["errors"].get(name, 0) + count
    return {"docs": list(rows), "rows": rows}


def _add(target: Dict[str, Any], source: Dict[str, Any]) -> None:
    """Sum a numeric tree into another, in place (lists of counts included)."""
    for key, value in source.items():
        if isinstance(value, dict):
            _add(target.setdefault(key, {}), value)
        elif isinstance(value, list) and value and isinstance(value[0], int):
            slot = target.setdefault(key, [0] * len(value))
            for index, number in enumerate(value):
                slot[index] += number
        elif isinstance(value, bool):
            continue
        elif isinstance(value, int):
            target[key] = target.get(key, 0) + value


def totals(cycles: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The sums a report quotes: the walking, then the survival readings."""
    out: Dict[str, Any] = {
        "states": 0,
        "states_with_record": 0,
        "recorded": 0,
        "added_by": 0,
        "walked": 0,
        "tail": 0,
        "own_text_le_20": 0,
        "stripped_empty": 0,
        "survive_any": 0,
        "survive_wide_net": 0,
        "tail_chars": [],
        "findings": {},
        "before": _blank_arm(),
        "after": _blank_arm(),
    }
    for cycle in cycles:
        out["states"] += len(cycle["docs"])
        for row in cycle["rows"].values():
            _add(out["findings"], row["findings"])
            if not row["record"]:
                continue
            out["states_with_record"] += 1
            for key in (
                "recorded",
                "added_by",
                "walked",
                "tail",
                "own_text_le_20",
                "stripped_empty",
                "survive_any",
                "survive_wide_net",
            ):
                out[key] += row[key]
            out["tail_chars"].extend(row["tail_chars"])
            for arm in ARMS:
                _add(out[arm], row[arm])
    return out


def population_kinds(cycle: Dict[str, Any]) -> Dict[str, int]:
    """How many documents each population kind covers in one cycle."""
    kinds: Dict[str, int] = {}
    for row in cycle["rows"].values():
        kinds[row["population"]] = kinds.get(row["population"], 0) + 1
    return dict(sorted(kinds.items()))


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


def _triplets(table: Dict[str, Any]) -> str:
    return " ".join(f"{name}={table[name]}" for name in table if table[name][0])


def _document_line(label: str, row: Dict[str, Any]) -> str:
    tail = row["tail"]
    return (
        f"  {label}: recorded={row['recorded']} (added_by={row['added_by']}) "
        f"walked={row['walked']} carrying the tail={tail} population={row['population']} | "
        f"before: asks={row['before']['asks']} carrying the unit's own tail="
        f"{row['before']['carrying']} on {row['before']['units']}/{tail} unit(s) | "
        f"after: asks={row['after']['asks']} carrying="
        f"{row['after']['carrying']} on {row['after']['units']}/{tail} | "
        f"the tail's words reach the after arm's asks: {row['survive_any']}/{tail} "
        f"(the wide net alone: {row['survive_wide_net']}/{tail})"
    )


def _arm_lines(arm: str, total: Dict[str, Any], sha: str) -> List[str]:
    rows = total[arm]
    return [
        f"arm {arm} (plugin module at {sha[:9]}): asks={rows['asks']} carrying the unit's "
        f"own tail={rows['carrying']} carrying #3978's sentence={rows['marker']} | "
        f"units with at least one ask carrying their own tail: {rows['units']}/{total['tail']}",
        f"   by kind [asks, carrying the tail, carrying the sentence]: {_triplets(rows['by_kind'])}",
        f"   by path [asks, carrying the tail, carrying the sentence]: {_triplets(rows['by_path'])}",
        f"   errors: {rows['errors']}",
    ]


def total_lines(total: Dict[str, Any], before_sha: str, after_sha: str) -> List[str]:
    tail = total["tail"]
    findings = total["findings"]
    lines = [
        f"TOTAL states={total['states']} with a per-argument record={total['states_with_record']} "
        f"recorded units={total['recorded']} (added_by={total['added_by']}) walked={total['walked']} "
        f"carrying the tail={tail} | own text of 20 characters or fewer once the tail is read "
        f"apart: {total['own_text_le_20']} | empty once the tail is read apart: {total['stripped_empty']}"
    ]
    lines.extend(_arm_lines("before", total, before_sha))
    lines.extend(_arm_lines("after", total, after_sha))
    lines.append(
        f"survival on the after arm (tail units): the tail's words reach an ask "
        f"{total['survive_any']}/{tail}; the wide net alone, which carries no frame, "
        f"{total['survive_wide_net']}/{tail}"
    )
    if total["tail_chars"]:
        chars = sorted(total["tail_chars"])
        lines.append(
            f"tail read apart: n={len(chars)} min={chars[0]} "
            f"median={chars[len(chars) // 2]} max={chars[-1]} characters"
        )
    lines.append(
        "the record's side, on the recorded states (not a replay — the frame's own line "
        "hands the same passage to both arms): "
        f"fallacy records={findings.get('records', 0)} with their unit={findings.get('with_unit', 0)} "
        f"on a tail unit={findings.get('unit_tail', 0)} | justification holding the whole "
        f"passage ({RUN_READ} characters or more)={findings.get('justification_whole_passage', 0)} "
        f"a run of {RUN_READ} characters or more of it={findings.get('justification_run', 0)} "
        f"the [quote notation={findings.get('justification_notation', 0)}"
    )
    return lines


def json_document(
    cycles: List[Dict[str, Any]], total: Dict[str, Any], before_sha: str, after_sha: str
) -> Dict[str, Any]:
    """What ``--json`` writes: counts under opaque labels, never a document id."""
    return {
        "arms": {
            "before": before_sha,
            "after": after_sha,
            "production_files_differing": production_diff(before_sha, after_sha),
        },
        "cycles": [
            {
                "directory": str(cycle["directory"]),
                "population": population_kinds(cycle),
                "documents": {
                    label: cycle["rows"][doc] for doc, label in cycle["labels"].items()
                },
            }
            for cycle in cycles
        ],
        "total": total,
    }


async def replay_directories(
    directories: List[Path],
    panel: Optional[List[str]],
    classes: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], int]:
    """Every directory replayed: the cycles, and how many states were loaded.

    A cycle carries its rows by document id, the label of each, and the
    lines its reading is printed as.
    """
    cycles: List[Dict[str, Any]] = []
    loaded = 0
    for directory in directories:
        if not directory.is_dir():
            print(f"== {directory}\n(no such directory)")
            continue
        summary = await replay_states(directory, classes)
        labels = doc_labels(summary["docs"], panel)
        cycle = {
            "directory": directory,
            "docs": summary["docs"],
            "rows": summary["rows"],
            "labels": labels,
        }
        cycles.append(cycle)
        loaded += len(summary["docs"])
        print(f"== {directory}")
        for doc in summary["docs"]:
            print(_document_line(labels[doc], summary["rows"][doc]))
        print(
            f"  states={len(summary['docs'])} population kinds={population_kinds(cycle)}"
        )
    return cycles, loaded


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("states", nargs="+", help="cycle states directories")
    parser.add_argument(
        "--panel-file",
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--before", default="origin/main", help="the revision measured against"
    )
    parser.add_argument("--after", default="HEAD", help="the revision that reads apart")
    parser.add_argument(
        "--json", default=None, help="gitignored path for the same counts as JSON"
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]

    json_path = Path(args.json) if args.json else None
    if json_path is not None:
        try:
            ensure_gitignored(json_path, REPO_ROOT)
        except OutputRefused as exc:
            print(f"refused: --json outside a gitignored path: {exc}")
            return EXIT_REFUSED

    classes: Dict[str, Any] = {}
    refusal: Optional[str] = None
    try:
        before_cls, before_sha = load_arm(args.before)
        after_cls, after_sha = load_arm(args.after)
        refusal = arms_refusal(
            before_sha, after_sha, production_diff(before_sha, after_sha)
        ) or tree_refusal(after_sha, tree_diff(after_sha))
        if refusal is None:
            classes = {"before": before_cls, "after": after_cls}
            with _quiet_plugin():
                refusal = asyncio.run(positive_control(classes))
    except Refused as exc:
        print(f"refused: {exc}")
        return EXIT_REFUSED
    if refusal is not None:
        print(f"refused: {refusal}")
        return EXIT_REFUSED

    try:
        panel, panel_file = resolve_panel(directories[0], args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NOTHING
    with _quiet_plugin():
        cycles, loaded = asyncio.run(replay_directories(directories, panel, classes))
    total = totals(cycles)
    print("\n".join(total_lines(total, before_sha, after_sha)))
    print(
        render_provenance(
            INSTRUMENT,
            sys.argv[1:] if argv is None else argv,
            directories=directories,
            loaded=loaded,
        )
    )
    print(labels_note(panel_file))
    if json_path is not None:
        json_path.write_text(
            json.dumps(json_document(cycles, total, before_sha, after_sha), indent=1),
            encoding="utf-8",
        )
        print("json: the same counts written to the gitignored path")
    if not total["states_with_record"]:
        print(
            "no state carries a per-argument record — a zero over no state is not a measurement"
        )
        return EXIT_NOTHING
    if total["before"]["errors"] or total["after"]["errors"]:
        print(
            "refused: a path of the walk raised on "
            f"{total['before']['errors']} / {total['after']['errors']} — a count over a "
            "path not walked is not a measurement"
        )
        return EXIT_REFUSED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())

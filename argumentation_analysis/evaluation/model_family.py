"""#3375 — which family a model belongs to, and why the judge must differ.

The v1 panel (Epic #3374) compares the pipeline against a zero-shot arm of
the SAME model, and has that comparison judged by a reader of ANOTHER
family. "Another family" has to be a decision a program can make and a
reader can check, so it lives here as a small table rather than as a hope:

- the family is read from the model id's prefix (``gpt-`` → OpenAI,
  ``claude-`` → Anthropic, …);
- an id whose family is unknown **raises**. It is not guessed: a judge whose
  family cannot be established cannot be shown to differ from the pipeline's,
  and the whole point of the blind judge is that it is not the pipeline
  marking its own paper (the grid's opening line, ``GRILLE_JUGE_2841.md``).

Adding a model means adding one prefix here — deliberately a one-line
change, so that "the judge is another family" is never quietly assumed.
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

from argumentation_analysis.services.model_prices import bare_model_id

# id prefixes, longest first at match time so ``gpt-`` never swallows
# ``gpt-oss`` and a vendor rename cannot silently fall through.
_FAMILY_PREFIXES: Tuple[Tuple[str, str], ...] = (
    ("claude-", "anthropic"),
    ("gpt-", "openai"),
    ("chatgpt-", "openai"),
    ("o1-", "openai"),
    ("o3-", "openai"),
    ("o4-", "openai"),
    ("text-", "openai"),
    ("gemini-", "google"),
    ("gemma-", "google"),
    ("mistral-", "mistral"),
    ("mixtral-", "mistral"),
    ("ministral-", "mistral"),
    ("devstral-", "mistral"),
    ("qwen", "qwen"),
    ("glm-", "zhipu"),
    ("deepseek-", "deepseek"),
    ("minimax-", "minimax"),
    ("llama-", "meta"),
    ("grok-", "xai"),
    # The model served on the seat, writer of the free cycles (#3374). Its base
    # model is not established here: before a judge of another open-weight
    # family reads its texts, check that the two do not share one.
    ("swift-", "swift"),
)


class UnknownModelFamily(ValueError):
    """The id carries no known family — refusing beats guessing (#3375)."""


def _family_of(normalised: str) -> Optional[str]:
    """The family of an already-normalised id, or ``None`` when it has none.

    Longest prefix first — sorted HERE, not trusted from the table's
    declaration order, so adding ``x-`` above ``x-long-`` cannot silently
    shadow the longer row.
    """
    for prefix, family in sorted(
        _FAMILY_PREFIXES, key=lambda row: len(row[0]), reverse=True
    ):
        if normalised.startswith(prefix):
            return family
    return None


def _routed_model(normalised: str) -> str:
    """The model a routed id names — ``cx@gpt-6-luna`` → ``gpt-6-luna``.

    A claudish route id (#3852) is ``<route>@<model>``: the route is a seat,
    not a model, so the family is the one of the model it names. Only for an
    id that does not resolve whole: a version suffix
    (``claude-3-5-sonnet@20240620``, the Vertex form) resolves as itself, so
    its ``@`` is never read as a route.
    """
    _, separator, tail = normalised.partition("@")
    return tail if separator and tail else ""


def named_model(model_id: str) -> str:
    """The model an id names, as two served ids are compared (#3887).

    The bare id (``bare_model_id``: lowercased, provider path dropped), read
    past a claudish route when the whole does not resolve a family — the
    rule ``model_family`` follows — so ``gc@glm-5.4`` requested and
    ``glm-5.4`` served name the same model. A version suffix that resolves
    whole (``claude-3-5-sonnet@20240620``) keeps its ``@``.
    """
    normalised = bare_model_id(model_id)
    if not normalised or _family_of(normalised):
        return normalised
    return _routed_model(normalised) or normalised


def model_family(model_id: str) -> str:
    """Return the family of ``model_id``, or raise ``UnknownModelFamily``.

    The id is lowercased and stripped, so a provider that echoes its own
    casing (``GPT-5.6-LUNA``) resolves to the same row as the lowercase form.
    A routed id (``openai/gpt-5.6-luna``, the form OpenRouter records) is read
    through the price table's own ``bare_model_id``, so the family and the
    price of one call are read from one key and cannot disagree.

    A claudish route id (#3852) — ``cx@gpt-6-luna`` — names its model after
    the ``@``: the route is read past only when the id does not resolve whole,
    and the family then is the model's, not the route's. A routed id whose
    model has no known family still raises, and the message names the bare
    form: a reader has to see which model the route meant.
    """
    normalised = bare_model_id(model_id)
    if not normalised:
        raise UnknownModelFamily(
            "empty model id: the judge's family cannot be established, and a "
            "verdict from a model that cannot be shown to differ from the "
            "pipeline is not a blind judgement (#3375)"
        )
    family = _family_of(normalised)
    if family:
        return family
    routed = _routed_model(normalised)
    if routed:
        family = _family_of(routed)
        if family:
            return family
    from argumentation_analysis.services.model_prices import PRICE_TABLE

    known = sorted({row.model_id for row in PRICE_TABLE})
    raise UnknownModelFamily(
        f"unknown model family for {model_id!r}"
        + (f" — read as the bare model {routed!r}" if routed else "")
        + " — add its prefix to "
        f"argumentation_analysis/evaluation/model_family.py; the priced ids "
        f"are {known}. An unknown family cannot be shown to differ from the "
        f"pipeline's, so the judge would not be blind (#3375)."
    )


def assert_judge_differs(
    judge_model: str,
    pipeline_model: str,
    arm_models: Sequence[str] = (),
) -> Tuple[str, str]:
    """Return ``(judge_family, pipeline_family)`` or raise ``ValueError``.

    Raised with the two families named: the caller prints why the run
    stopped, and a reader can check the two ids for themselves.

    ``arm_models`` (#3816) — the models the ENGINE arms measured on the wire.
    The v1 bar's exclusion is between the judge and the arm that produced
    the text it grades, not only the zero-shot baseline: an arm of the
    judge's family passes the zero-shot comparison whenever the zero-shot
    is a third family, and the judge then marks a text its own family wrote.
    An arm model whose family is unknown raises, like the judge's own id:
    "cannot be shown to differ" is not "differs".
    """
    judge_family = model_family(judge_model)
    pipeline_family = model_family(pipeline_model)
    if judge_family == pipeline_family:
        raise ValueError(
            f"the judge {judge_model!r} and the pipeline {pipeline_model!r} "
            f"are both {judge_family} — a same-family judge marks the "
            f"pipeline's own paper, which the v1 bar forbids (#3374/#3375; "
            f"GRILLE_JUGE_2841.md opens on exactly this exclusion)"
        )
    for arm_model in sorted(set(arm_models)):
        try:
            arm_family = model_family(arm_model)
        except UnknownModelFamily as exc:
            raise UnknownModelFamily(
                f"the arm's model {arm_model!r} has no known family, so the "
                f"judge cannot be shown to differ from it: {exc}"
            ) from exc
        if arm_family == judge_family:
            raise ValueError(
                f"the judge {judge_model!r} and the arm's model "
                f"{arm_model!r} are both {judge_family} — the judge would "
                f"mark the arm's own paper even though the zero-shot "
                f"pipeline is {pipeline_family} (#3816/#3374/#3375)"
            )
    return judge_family, pipeline_family

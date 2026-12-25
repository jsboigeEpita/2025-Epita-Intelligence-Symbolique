"""#3833 — the ASPIC+ undercut gloss must not promise a naming the statement never performs.

Found by the 64c eye reading (#3560): the Act III sentence for an undercut
renders ``1 « undercut » (… « règle attaquée nommément » …)`` and names no
rule. ``_aspic_attack_statement`` renders a distribution of scopes; it never
renders ``attacker_rule`` or ``target`` (the target atoms are source-derived,
privacy HARD — #1649, coord R781). The gloss therefore promised the reader an
information the report does not give.

The guard below is LEXICAL, on a closed list of tokens that assert a naming or
a citation. It catches the wording observed on the c22a panel; it does not
catch every paraphrase. The eye reading on the panel is the other half of the
measure, and the DoD says so.

No JVM, no LLM, no network: the plugin reads a ``SimpleNamespace``/dict.
"""

from __future__ import annotations

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _ASPIC_ATTACK_SCOPES,
    _ASPIC_SCOPE_GLOSS,
    _aspic_attack_statement,
)

#: Tokens that promise the reader a name or a quote the scope statement never
#: renders. "règle attaquée" is listed apart from "nommément" because the
#: observed wording carried both halves of the same promise.
_NAMING_CLAIM_TOKENS = ("nommément", "règle attaquée", "citée", "citation")


def test_no_gloss_claims_a_naming_the_statement_never_renders() -> None:
    for scope in _ASPIC_ATTACK_SCOPES:
        gloss = _ASPIC_SCOPE_GLOSS[scope].lower()
        offenders = [token for token in _NAMING_CLAIM_TOKENS if token in gloss]
        assert not offenders, (
            f"{scope}: the gloss claims {offenders} but "
            f"_aspic_attack_statement renders scope counts only — {gloss!r}"
        )


def test_the_undercut_statement_stays_a_full_sentence() -> None:
    """The fix deletes a promise, not the axis's singular contribution."""
    statement = _aspic_attack_statement(
        {"undercut": 1, "rebut": 0, "undermine": 0, "unresolved": 0}
    )
    assert statement.startswith("le cadre ASPIC+")
    assert "1 « undercut »" in statement
    # #4115 — and nothing about our own stack: the reader has no stack.
    assert "l'inférence elle-même est contestée à la racine" in statement
    assert "stack" not in statement
    assert statement.endswith(".")


def test_the_undercut_gloss_is_idiomatic() -> None:
    """The observed text carried the misspelling "racice" on the same line."""
    assert "racice" not in _ASPIC_SCOPE_GLOSS["undercut"]

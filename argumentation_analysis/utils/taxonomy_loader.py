"""
Chargement de la taxonomie des sophismes Argumentum.

La taxonomie est vendorée dans ``argumentation_analysis/data/`` et sa provenance
est épinglée dans ``argumentum_taxonomy_provenance.json``.
``get_taxonomy_path()`` rend ce fichier. S'il manque, il le télécharge depuis le
dépôt Argumentum, au commit épinglé. ``validate_taxonomy_file()`` en vérifie l'en-tête, et
``TaxonomyLoader`` le lit en une liste de dictionnaires.

Le module n'a pas de mode simulé (#2346). Il en avait un, commandé par un global
``USE_MOCK`` que rien n'écrivait : ce mode rendait un échantillon de cinq
sophismes inventés, et ``TaxonomyLoader`` y retombait en silence quand la
lecture du vrai fichier échouait. Un test qui veut une autre taxonomie remplace
``get_taxonomy_path``.
"""

import codecs
import csv
import hashlib
import json
import os
import logging
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote
from typing import Dict, List, Optional
from argumentation_analysis.paths import DATA_DIR
from argumentation_analysis.utils.taxonomy_local_overrides import REGISTER_FIXES

logger = logging.getLogger(__name__)

# La copie vendorée
TAXONOMY_FILE = DATA_DIR / "argumentum_fallacies_taxonomy.csv"
# Le commit amont, le chemin et l'empreinte de la copie vendorée
PROVENANCE_FILE = DATA_DIR / "argumentum_taxonomy_provenance.json"
# Borne du téléchargement, en secondes
DOWNLOAD_TIMEOUT = 60


def pinned_taxonomy_source():
    """L'URL du fichier au commit amont épinglé, et l'empreinte attendue.

    ``(url, sha1)``. ``sha1`` est celle du contenu sans BOM, la forme sous
    laquelle la copie vendorée est stockée (``upstream_content_sha1_no_bom``).
    """
    pin = json.loads(PROVENANCE_FILE.read_text(encoding="utf-8"))["fallacies"]
    url = "https://raw.githubusercontent.com/{}/{}/{}".format(
        pin["upstream_repo"], pin["upstream_commit"], quote(pin["upstream_path"])
    )
    return url, pin["upstream_content_sha1_no_bom"]


def get_taxonomy_path() -> Path:
    """
    Le chemin du fichier de taxonomie des sophismes.

    Rend la copie vendorée si elle existe. Sinon, la télécharge au commit
    amont épinglé dans ``PROVENANCE_FILE`` (bibliothèque ``requests``),
    retire le BOM, vérifie que le contenu a l'empreinte de la provenance,
    puis l'écrit et la rend. Un contenu d'une autre empreinte n'est pas
    écrit (#2346) : ``master`` amont évolue, et la copie écrite doit être
    celle que garde ``tests/unit/scripts/test_argumentum_taxonomy_integrity.py``.

    Returns:
        Path: Chemin vers le fichier de taxonomie

    Raises:
        ImportError: ``requests`` n'est pas installé et le fichier manque
        ValueError: Le contenu téléchargé n'a pas l'empreinte épinglée
        Exception: Le téléchargement a échoué
    """
    if TAXONOMY_FILE.exists():
        logger.info(
            f"Fichier de taxonomie par défaut trouvé localement: {TAXONOMY_FILE}"
        )
        return TAXONOMY_FILE

    url, expected_sha1 = pinned_taxonomy_source()
    logger.info(f"Téléchargement de la taxonomie depuis {url}")
    try:
        import requests

        response = requests.get(url, timeout=DOWNLOAD_TIMEOUT)
        response.raise_for_status()

        content = response.content
        if content.startswith(codecs.BOM_UTF8):
            content = content[len(codecs.BOM_UTF8) :]
        sha1 = hashlib.sha1(content).hexdigest()
        if sha1 != expected_sha1:
            raise ValueError(
                f"Taxonomie téléchargée depuis {url} : empreinte {sha1}, "
                f"la provenance épingle {expected_sha1}. Fichier non écrit."
            )

        # Écrit à côté puis remplace : une écriture interrompue ne laisse pas
        # un fichier tronqué que le prochain appel prendrait pour la copie.
        partial = TAXONOMY_FILE.with_name(TAXONOMY_FILE.name + ".part")
        try:
            partial.write_bytes(content)
            os.replace(partial, TAXONOMY_FILE)
        finally:
            partial.unlink(missing_ok=True)

        logger.info(f"Taxonomie téléchargée avec succès: {TAXONOMY_FILE}")
        return TAXONOMY_FILE

    except ImportError:
        logger.error(
            "La bibliothèque 'requests' n'est pas installée. Installation requise pour le téléchargement."
        )
        raise ImportError("Installation manquante: pip install requests")
    except Exception as e:
        logger.error(f"Erreur lors du téléchargement de la taxonomie: {e}")
        raise


# #2141 temps 2: the wide-net funnel is a parameter, not a silent assumption.
# What makes the master/slave funnel real is its *taxonomy source*: without one
# the navigator resolves no candidate and every call degenerates to a one-shot
# full-taxonomy prompt. This selector decides whether a call site runs the
# funnel. The default reproduces the behaviour that predates the parameter, so
# selecting "funnel" is a deliberate, measured opt-in — it turns one call into a
# wide-net plus up to MAX_BRANCHES descents. Since #4040 the self-hosted tier
# reads the regime itself and keeps the taxonomy in both cases; the web
# service's agent still withholds it under "one_shot".
TAXONOMY_REGIME_ENV = "TAXONOMY_REGIME"
TAXONOMY_REGIMES = ("one_shot", "funnel")
DEFAULT_TAXONOMY_REGIME = "one_shot"


def get_taxonomy_regime() -> str:
    """The retained fallacy-analysis regime, from ``TAXONOMY_REGIME``.

    ``"one_shot"`` (default) — one prompt per chunk of the text, no funnel.
    ``"funnel"`` — the call site hands the funnel the resolved taxonomy, so the
    wide-net candidate selection and its parallel descent actually run.

    An unrecognised value is *ignored, not honoured*: it warns naming the
    variable and the accepted values, then falls back to the default. Silently
    degrading an unknown selector would make a typo look like a working config.
    """
    raw = os.environ.get(TAXONOMY_REGIME_ENV, "").strip().lower()
    if not raw:
        return DEFAULT_TAXONOMY_REGIME
    if raw not in TAXONOMY_REGIMES:
        logger.warning(
            "%s=%r is not a known regime (accepted: %s) — falling back to %r",
            TAXONOMY_REGIME_ENV,
            raw,
            ", ".join(TAXONOMY_REGIMES),
            DEFAULT_TAXONOMY_REGIME,
        )
        return DEFAULT_TAXONOMY_REGIME
    return raw


def get_taxonomy_source_for_regime(regime: Optional[str] = None) -> Optional[str]:
    """The taxonomy path a call site should hand the funnel, or ``None``.

    ``one_shot`` yields ``None`` — the call site passes no source, exactly as it
    did before this parameter existed. ``funnel`` yields the resolved path.
    Read by the web service's agent. The self-hosted tier no longer goes
    through here (#4040): its one-shot needs the taxonomy in its prompt.
    """
    if regime is None:
        regime = get_taxonomy_regime()
    if regime != "funnel":
        return None
    return str(get_taxonomy_path())


# --- #3224 — a fallacy label that names the taxonomy branch -----------------
#
# The Act III prompt rebuilt from the R1110 state carried the detection as
# « Effet cigogne (famille Erreur de raisonnement) » — the leaf and the root,
# but not the branch « Causalité douteuse » (4.1) that names the category the
# Act I question asked about, so the reader could answer the causal half "no"
# while the evidence held a causal detection. One father for the three label
# sites (act3_conclusion_plugin, act2_narrative_plugin ×2) and for the reading
# check that catches the contradiction: resolve the stored dotted path against
# the vendored taxonomy and render the node NAMES — the dotted address itself
# still never enters the evidence (#2031).


@lru_cache(maxsize=4)
def _taxonomy_node_names(csv_path: str) -> Dict[str, str]:
    """``path`` -> the node's French name (``text_fr``), read once per file.

    Keyed by the resolved file path, so a test swapping ``get_taxonomy_path``
    to another file reads that file, not a stale cache. The returned dict is
    shared through the cache — callers must not mutate it.
    """
    index: Dict[str, str] = {}
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                path = (row.get("path") or "").strip()
                name = (row.get("text_fr") or "").strip()
                if path and name:
                    index[path] = name
    except OSError as exc:
        logger.debug("taxonomy node names unreadable at %s: %s", csv_path, exc)
    return index


#: A stored taxonomy path is dotted and numeric; the synthesizer also builds
#: ``fallacy/<family>/<type>`` strings (deep_synthesis_agent) which are not
#: addresses in this file.
_DOTTED_PATH_RE = re.compile(r"\d+(?:\.\d+)*")


def taxonomy_chain(taxonomy_path: str) -> Optional[List[str]]:
    """The node NAMES a detection sits under: root, branch, leaf.

    The chain is capped at three levels — root (first segment), branch
    (second), leaf (the full path); a deeper path drops its middles, which
    still names the category the reader needs. A path that resolves to no
    row, or that is not a dotted numeric address, yields ``None``: the caller
    keeps its own label rather than a guess.
    """
    raw = (taxonomy_path or "").strip()
    if not raw or not _DOTTED_PATH_RE.fullmatch(raw):
        return None
    try:
        index = _taxonomy_node_names(str(get_taxonomy_path()))
    except Exception:
        # A label or a reading check must never crash a render on taxonomy
        # I/O (a missing file triggers the loader's download path). The
        # caller keeps its own label — the same no-guess fallback as an
        # unknown path.
        logger.warning("taxonomy unavailable; keeping the two-level label")
        return None
    if not index:
        return None
    segments = raw.split(".")
    wanted = [segments[0]]
    if len(segments) >= 2:
        wanted.append(".".join(segments[:2]))
    wanted.append(raw)
    names: List[str] = []
    for node_path in wanted:
        name = index.get(node_path)
        if not name:
            return None
        # A depth-2 path's branch IS its leaf — the chain says it once.
        if not names or names[-1] != name:
            names.append(name)
    return names


# --- #3394 — the taxonomy's one-line definition for a detected label ----------


#: The definition cell's render cap: one line, cut at a word boundary. The
#: CSV's ``desc_fr`` is a sentence (« Votre discours vise à tromper votre
#: auditoire. »); a multi-line cell or a runaway entry must not balloon a
#: briefing line that carries it as a note.
_DEFINITION_CAP = 240


def _register_fixed_desc_fr(row: Dict[str, str]) -> str:
    """The row's ``desc_fr`` with the #3394 truncation repairs applied.

    The vendored CSV is a byte-faithful mirror of upstream (integrity guard
    #1956) — the 2 cells whose leading « V » upstream cut off are repaired
    at load, addressed by PK, the same discipline as the #2036 editorial
    purges. Upstream register is not rewritten (R1143 rework).
    """
    pk = (row.get("PK") or "").strip()
    if pk.isdigit() and int(pk) in REGISTER_FIXES:
        return REGISTER_FIXES[int(pk)]
    return (row.get("desc_fr") or "").strip()


@lru_cache(maxsize=4)
def _taxonomy_node_definitions(csv_path: str) -> Dict[str, str]:
    """``path`` -> the node's one-line French definition (``desc_fr``).

    Keyed by the resolved file path, same discipline as
    :func:`_taxonomy_node_names` — a test swapping ``get_taxonomy_path`` reads
    the swapped file, not a stale cache. The returned dict is shared through
    the cache; callers must not mutate it.
    """
    index: Dict[str, str] = {}
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                path = (row.get("path") or "").strip()
                desc = _register_fixed_desc_fr(row)
                if path and desc:
                    index[path] = desc
    except OSError as exc:
        logger.debug("taxonomy definitions unreadable at %s: %s", csv_path, exc)
    return index


@lru_cache(maxsize=4)
def _taxonomy_name_definitions(csv_path: str) -> Dict[str, str]:
    """Casefolded node NAME -> definition, for detections without a stored path.

    Both name columns are indexed (``text_fr`` first, ``nom_vulgarisé``
    second) so a label recorded under either spelling resolves. A name that
    designates two nodes keeps the FIRST row's definition only when both rows
    carry the same sentence — otherwise the name is dropped from the index:
    a definition borrowed from a sibling node would be invention, not lookup
    (anti-#1019).
    """
    index: Dict[str, str] = {}
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                desc = _register_fixed_desc_fr(row)
                if not desc:
                    continue
                for column in ("text_fr", "nom_vulgarisé"):
                    name = (row.get(column) or "").strip().casefold()
                    if not name:
                        continue
                    if name in index and index[name] != desc:
                        index.pop(name, None)
                        continue
                    index[name] = desc
    except OSError as exc:
        logger.debug("taxonomy name definitions unreadable at %s: %s", csv_path, exc)
    return index


@lru_cache(maxsize=4)
def _taxonomy_name_definition_choices(csv_path: str) -> Dict[str, tuple[str, ...]]:
    """All distinct definitions for an exact name, without choosing a node."""
    choices: Dict[str, List[str]] = {}
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                definition = _register_fixed_desc_fr(row)
                if not definition:
                    continue
                for column in ("text_fr", "nom_vulgarisé"):
                    name = (row.get(column) or "").strip().casefold()
                    if name:
                        definitions = choices.setdefault(name, [])
                        if definition not in definitions:
                            definitions.append(definition)
    except OSError as exc:
        logger.debug("taxonomy definitions unreadable at %s: %s", csv_path, exc)
    return {name: tuple(definitions) for name, definitions in choices.items()}


def taxonomy_definition_choices(fallacy_type: str) -> tuple[str, ...]:
    """Exact-name meanings, only when several distinct rows remain possible."""
    try:
        choices = _taxonomy_name_definition_choices(str(get_taxonomy_path())).get(
            fallacy_type.strip().casefold(), ()
        )
        return tuple(_capped(choice) for choice in choices) if len(choices) > 1 else ()
    except Exception:
        logger.warning("taxonomy unavailable; the label stays without definition")
        return ()


def taxonomy_definition(fallacy_type: str, taxonomy_path: Optional[str]) -> str:
    """The one-line definition of a detected fallacy's node (#3394).

    Cycle 0 printed taxonomy labels bare — « sophisme métonymique » reached
    the reader with nothing to read it against. The label now carries the
    taxonomy's own ``desc_fr`` line on its first mention to the reader.

    Resolution order, most exact first: the stored dotted ``taxonomy_path``
    (the leaf node's own row), then the recorded type name matched EXACTLY
    (casefolded) against the name columns. A substring match is deliberately
    NOT tried: a partial name can designate a sibling node, and a definition
    read off the wrong node is invention, not lookup. ``""`` when nothing
    resolves — the label stays bare rather than borrowing a meaning
    (anti-#1019). A label or reading check must never crash a render on
    taxonomy I/O (a missing file triggers the loader's download path).
    """
    raw_path = (taxonomy_path or "").strip()
    try:
        csv_path = str(get_taxonomy_path())
        if raw_path and _DOTTED_PATH_RE.fullmatch(raw_path):
            by_path = _taxonomy_node_definitions(csv_path)
            if by_path.get(raw_path):
                return _capped(by_path[raw_path])
        name = (fallacy_type or "").strip().casefold()
        if name:
            by_name = _taxonomy_name_definitions(csv_path)
            if by_name.get(name):
                return _capped(by_name[name])
    except Exception:
        logger.warning("taxonomy unavailable; the label stays without definition")
    return ""


def _capped(text: str) -> str:
    """One line, at most :data:`_DEFINITION_CAP` chars, cut on a word boundary."""
    line = " ".join(str(text).split())
    if len(line) <= _DEFINITION_CAP:
        return line
    cut = line[:_DEFINITION_CAP]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "…"


#: #3224 — a node token NAMES a category only when it is distinctive within
#: the taxonomy: at most this many of the vendored node names carry it.
#: Measured over the 1 408 ``text_fr`` names (word extraction ``[A-Za-zÀ-ÿ]{4,}``
#: lowercased): 1 536 of 1 575 tokens (97,5 %) sit at df ≤ 5 — the taxonomy's
#: own vocabulary is a long tail — then 31 tokens live between 6 and 11 and
#: eight spikes stand alone above (question 13, preuve 18, erreur 21,
#: argument 46, biais 58, sophisme 79, effet 86, appel 123; re-measured on
#: the #3764 resync). The bar keeps the carriers
#: the true positive rode (causalité 5, généralisation 4, dilemme 1,
#: cigogne 1, douteuse 2) and drops every word one ordinary sentence away
#: from a false flag: the R1110b render flagged « aucun … identifié » on the
#: node « Sophisme psychogénétique » through « sophisme » alone — a class
#: word, not a category name. The bar is DERIVED from the file (document
#: frequency over its own names), not from an enumerated stoplist.
DISTINCTIVE_NODE_DF_MAX = 5

_NODE_WORD_RE = re.compile(r"[A-Za-zÀ-ÿ]{4,}")


@lru_cache(maxsize=4)
def _taxonomy_node_token_df(csv_path: str) -> Dict[str, int]:
    """Token -> how many node names carry it, read once per file.

    A stopword is left in on purpose: its df is high, so the bar drops it
    without this module re-encoding the reader's stoplist — the join filters
    node tokens through the READER's tokenizer first, this map only measures
    the file.
    """
    df: Dict[str, int] = {}
    index = _taxonomy_node_names(csv_path)
    for name in index.values():
        for token in {t.lower() for t in _NODE_WORD_RE.findall(name)}:
            df[token] = df.get(token, 0) + 1
    return df


def taxonomy_token_df(token: str) -> Optional[int]:
    """How many of the taxonomy's node names carry ``token`` (#3224).

    ``None`` when the taxonomy is unreadable — the caller then treats the
    token as NOT distinctive (a check that cannot measure says nothing),
    which is unreachable in practice: nodes only exist once the index read.
    """
    try:
        df = _taxonomy_node_token_df(str(get_taxonomy_path()))
    except Exception:
        return None
    if not df:
        return None
    return df.get((token or "").lower(), 0)


#: #3493 — a taxonomy leaf whose NAME embeds an example in guillemets
#: (``Appel à « la France qui se lève tôt »``). Four of the 1 408 rows carry
#: one; the rule is the SHAPE, never a list of ids, so a taxonomy update that
#: adds a fifth is covered the day it lands.
_QUOTED_SEGMENT_RE = re.compile(r"«[^»]*»")


def generic_fallacy_name(fallacy_type: str, taxonomy_path: Optional[str] = None) -> str:
    """The name a WRITER may print for one detection (#3493).

    A leaf name carrying an example in guillemets is not a quotation from the
    document. Cycle 4b's judge read « la France qui se lève tôt » as the
    speaker's own appeal on a document that never uses the slogan (M2, 4/6):
    the writer had received the taxonomy's name for the procedure and wrote it
    as the text's words. At the writers' entry the fix is subtraction — the
    leaf's generic line (``desc_fr``, measured present for all four rows)
    replaces the name, and the label's chain still names the branch. The
    slogan never reaches a prompt.

    Every other name is returned unchanged, byte for byte. The detector, the
    state and the export keep the taxonomy's real name: only this
    writer-facing view changes, and the CSV stays untouched (it is upstream
    Argumentum data, integrity guard #1956 — a renaming proposal goes to the
    partner).
    """
    name = str(fallacy_type or "")
    if not _QUOTED_SEGMENT_RE.search(name):
        return name
    generic = taxonomy_definition(name, taxonomy_path)
    if generic:
        return generic
    chain = taxonomy_chain(str(taxonomy_path or "")) or []
    if len(chain) > 1 and not _QUOTED_SEGMENT_RE.search(chain[-2]):
        return chain[-2]
    # Unreachable on the vendored file (all four resolve above); a frame
    # without its example is still true, and the slogan stays out either way.
    return _QUOTED_SEGMENT_RE.sub("", name).strip(" «»()")


def fallacy_taxonomy_label(
    fallacy_type: str,
    family: str,
    taxonomy_path: Optional[str],
    *,
    quoted: bool = False,
) -> str:
    """The label the three evidence sites print for one detection.

    A resolvable path renders the type under its taxonomy ancestors —
    « Effet cigogne (Erreur de raisonnement > Causalité douteuse) » — so the
    branch names the category. A detection without a usable path keeps
    today's label, with no guess.

    The record's own ``family`` is never silenced: when it says something the
    taxonomy's root does not (a reconciled or free-text family), both travel —
    « (famille X — Erreur de raisonnement > …) ». When it merely repeats the
    root, it is not printed twice. ``quoted`` is typography only (the Act II
    movement line quotes the name); it never changes what is named.

    #3493: the head is the WRITER-facing name (:func:`generic_fallacy_name`),
    so a leaf named by a slogan reaches the writer as the procedure's generic
    line. A substituted line is a definition, not a name — it is not wrapped
    in guillemets even where the site quotes names.
    """
    writer_name = generic_fallacy_name(fallacy_type, taxonomy_path)
    quote_head = quoted and not _QUOTED_SEGMENT_RE.search(str(fallacy_type or ""))
    head = f"« {writer_name} »" if quote_head else writer_name
    chain = taxonomy_chain(taxonomy_path or "")
    if not chain:
        return f"{head} (famille {family})"
    ancestors = chain[:-1]
    if not ancestors:
        return f"{head} (famille {chain[0]})"
    chain_text = " > ".join(ancestors)
    recorded = str(family or "").strip()
    if (
        not recorded
        or recorded.lower() in ("inconnu", "unknown")
        or recorded.lower() == chain[0].strip().lower()
    ):
        return f"{head} ({chain_text})"
    return f"{head} (famille {recorded} — {chain_text})"


def validate_taxonomy_file():
    """
    Valide le fichier de taxonomie des sophismes.

    - Vérifie que le fichier existe et n'est pas vide
    - Valide la présence des colonnes requises dans l'en-tête
    - Vérifie qu'il y a au moins une ligne de données

    Returns:
        bool: True si le fichier est valide, False sinon
    """
    try:
        taxonomy_path = get_taxonomy_path()

        if os.path.getsize(taxonomy_path) == 0:
            logger.error("Le fichier de taxonomie est vide")
            return False

        with open(taxonomy_path, "r", encoding="utf-8") as f:
            header = f.readline().strip()
            required_columns = ["PK", "nom_vulgarisé", "text_fr"]
            if not all(col in header for col in required_columns):
                logger.error(f"Format d'en-tête incorrect: {header}")
                logger.error(
                    f"Colonnes requises manquantes: {[col for col in required_columns if col not in header]}"
                )
                return False

            data_line = f.readline().strip()
            if not data_line:
                logger.error("Aucune donnée trouvée dans le fichier")
                return False

        logger.info("Validation du fichier de taxonomie réussie")
        return True

    except Exception as e:
        logger.error(f"Erreur lors de la validation du fichier de taxonomie: {e}")
        return False


class TaxonomyLoader:
    """
    Lit la taxonomie des sophismes en une liste de dictionnaires.

    Attributs:
        taxonomy_path (Path): Chemin vers le fichier de taxonomie

    Méthodes:
        load_taxonomy(): Charge la taxonomie des sophismes
    """

    def __init__(self):
        """
        Initialise le chargeur de taxonomie.

        Le chemin du fichier sera déterminé par get_taxonomy_path().
        """
        self.taxonomy_path = None

    def load_taxonomy(self):
        """
        Charge la taxonomie des sophismes depuis le fichier que rend
        ``get_taxonomy_path()``.

        Returns:
            list: Une entrée par ligne non vide du fichier, clés et valeurs
            vides ignorées

        Raises:
            OSError: Le fichier ne se lit pas. L'erreur remonte : une taxonomie
            inventée à sa place passerait pour la vraie (#2346).
        """
        import csv

        logger.info("Chargement de la taxonomie depuis le fichier")
        taxonomy_path = get_taxonomy_path()
        entries = []

        with open(taxonomy_path, "r", encoding="utf-8") as f:
            # Détecter le délimiteur automatiquement
            sample = f.read(1024)
            f.seek(0)
            sniffer = csv.Sniffer()
            delimiter = sniffer.sniff(sample).delimiter

            reader = csv.DictReader(f, delimiter=delimiter)
            for row in reader:
                # Normaliser les clés des colonnes
                normalized_row = {}
                for key, value in row.items():
                    if key and value:  # Ignorer les colonnes/valeurs vides
                        normalized_row[key.strip()] = value.strip()

                if normalized_row:  # Seulement ajouter les lignes non-vides
                    entries.append(normalized_row)

        logger.info(f"Taxonomie chargée avec succès: {len(entries)} entrées")
        return entries


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    # Test du module
    try:
        taxonomy_path = get_taxonomy_path()
        print(f"Chemin vers la taxonomie: {taxonomy_path}")

        is_valid = validate_taxonomy_file()
        print(f"Fichier valide: {is_valid}")
    except Exception as e:
        print(f"Erreur: {e}")

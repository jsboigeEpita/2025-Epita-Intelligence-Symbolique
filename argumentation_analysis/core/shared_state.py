# core/shared_state.py
import json
import re
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Any, Optional, Sequence, Tuple, cast
import logging

# #3390 — the closed ``move_author`` vocabulary lives in ONE place; both
# gates below (arguments, fallacies) read it, so extending it (#3390 adds
# ``character`` and ``audience``) cannot drift between the two.
from .fallacy_attribution import (
    AUTHOR_DISAGREEMENT_KEY,  # #3747
    MOVE_AUTHORS,
    move_author_disagreement,  # #3747
    move_author_on_document,
    normalize_register_test,
)

# #4284 — the closed vocabulary of a passage's origin, in the place the
# rule lives; the gate below stores only a value it names.
from .detection_placement import PASSAGE_ORIGINS

# Logger spécifique pour l'état
state_logger = logging.getLogger("RhetoricalAnalysisState")
# Assurer qu'un handler de base est présent si non configuré globalement tôt
if not state_logger.handlers and not state_logger.propagate:
    handler = logging.StreamHandler()
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(name)s] %(message)s", datefmt="%H:%M:%S"
    )
    handler.setFormatter(formatter)
    state_logger.addHandler(handler)
    state_logger.setLevel(logging.INFO)


# #4236 — the producer name of a unit an AGENT wrote through the kernel
# functions. The pipeline's two names were ``llm_extract`` (the structured
# extraction writer) and ``kb_heuristic`` (the splitter); a unit an agent
# added by hand had NO name, so ``add_argument`` wrote no provenance at all
# and the reader read that absence as "the analysis rests on the opening".
# The name lives here so the two kernel surfaces and the readers share it.
PRODUCER_AGENT_EXTRACT = "agent_extract"


def locate_unit_offset(unit_key: str, raw_text: str) -> Tuple[Optional[int], str]:
    """#2850 slice A — THE offset rule for argument provenance.

    Same predicate as the assert anchor (``_record_assert_move``): a unique
    ``find`` hit gives the offset; anything else is a NAMED absence — never
    ``0``, which is a real position, and never a guessed one (#1019). The
    basis string is the provenance's own vocabulary, reused verbatim by the
    trace writer so one rule serves both readers.

    #2973 — la recherche exacte reste la première marche, mais elle n'est
    plus la seule : le producteur heuristique joint des phrases strippées
    par une seule espace, donc son texte diffère du texte source par les
    espaces seules — sur le run du 06/10, 33 unités sur 94 étaient
    ``offset: None`` pour cette seule raison. La cascade complète vit dans
    ``locate_unit_span`` ; cette fonction en rend la position de départ.
    """
    span, _basis = locate_unit_span(unit_key, raw_text)
    if span is None:
        # les absences nommées de locate_unit_span portent déjà leur motif
        reason = _basis
        return None, reason
    return span[0], f"offset {span[0]}{_basis}"


#: #2973 — longueur minimale d'un préfixe de secours. Quand même la
#: recherche à espaces flexibles échoue, un préfixe d'au moins cette
#: longueur qui n'apparaît qu'une fois reste localisable (mesuré sur le run
#: du 06/10 : un préfixe de 40 caractères retrouvait l'unité que la
#: recherche exacte perdait). En dessous, un préfixe unique ne prouve pas
#: l'unité — c'est une coincidence de texte, pas une localisation.
_UNIT_PREFIX_MIN = 40


def _flexible_pattern(key: str) -> "re.Pattern[str]":
    """Le motif qui retrouve ``key`` malgré la normalisation du producteur.

    Chaque espace de la clé accepte toute suite d'espaces du texte source
    (le producteur heuristique joint des phrases par une seule espace ;
    le texte source porte souvent des sauts de ligne). Le reste est
    échappé tel quel — aucun autre écart n'est toléré.
    """
    parts = [re.escape(part) for part in key.split(" ") if part]
    if not parts:
        # une clé sans aucun caractère non-blanc n'est pas une clé
        return re.compile(r"(?!)")
    return re.compile(r"\s+".join(parts))


def locate_unit_span(
    unit_key: str, raw_text: str
) -> Tuple[Optional[Tuple[int, int]], str]:
    """#2973 — LA règle de localisation d'une unité, en trois marches.

    1. Recherche exacte unique (la plus précise, inchangée) ;
    2. recherche à espaces flexibles unique — l'écart exact que le
       producteur heuristique introduit (phrases strippées jointes par une
       seule espace) ;
    3. préfixe unique d'au moins ``_UNIT_PREFIX_MIN`` caractères, à espaces
       flexibles aussi.

    Jamais une correspondance non unique : une clé qui apparaît deux fois
    (à quelque marche que ce soit) est une position ambiguë, nommée comme
    telle. Rend ``((start, end), tag)`` — le span est dans les coordonnées
    du TEXTE SOURCE (la longueur flexible diffère de celle de la clé) — ou
    ``(None, motif)`` où le motif nomme ce qui a été essayé (#1019).
    """
    if not unit_key or not raw_text:
        return None, "sans offset (clé ou texte source absent)"
    first = raw_text.find(unit_key)
    if first != -1:
        if raw_text.count(unit_key) == 1:
            return (first, first + len(unit_key)), ""
        return None, "sans offset (occurrences multiples, position ambiguë)"
    pattern = _flexible_pattern(unit_key)
    hits = [m for m in pattern.finditer(raw_text)]
    if len(hits) == 1:
        return (hits[0].start(), hits[0].end()), " (espaces flexibles)"
    if len(unit_key) >= _UNIT_PREFIX_MIN:
        prefix_hits = [
            m for m in _flexible_pattern(unit_key[:_UNIT_PREFIX_MIN]).finditer(raw_text)
        ]
        if len(prefix_hits) == 1:
            return (
                (prefix_hits[0].start(), prefix_hits[0].end()),
                f" (préfixe {_UNIT_PREFIX_MIN} caractères unique)",
            )
        if len(prefix_hits) > 1:
            return None, "sans offset (préfixe non unique, position ambiguë)"
    if hits:  # flexible non unique et préfixe trop court pour trancher
        return None, "sans offset (occurrences multiples à espaces flexibles)"
    return None, "sans offset (introuvable, même à espaces flexibles)"


def _unit_field(entry: Any, name: str) -> Any:
    """#3502 — un champ, deux porteurs : un dict de provenance, ou un objet
    qui expose ``offset``/``source_quote`` (``SelectableUnit``)."""
    if isinstance(entry, dict):
        return entry.get(name)
    return getattr(entry, name, None)


def unit_extent(entry: Any, text: str) -> Optional[Tuple[int, int]]:
    """#3502 — LA règle d'étendue d'une unité, portée par un seul helper.

    Le décalage est celui que l'écrivain de provenance a localisé, et la
    LONGUEUR est celle de la clé qu'il a localisée : la citation source
    quand la provenance en porte une, le texte sinon. Mesuré sur les 10
    états du panel (R1156) : pour 643 unités porteuses d'une citation, la
    paraphrase dépasse le vrai passage en médiane de ×2,62, et 156
    positions tombées juste après le passage étaient attribuées à la
    mauvaise unité par la règle ``offset + len(texte)``. Pour les unités
    ``kb_heuristic`` — sans citation, décalage enregistré par le
    producteur — le texte EST le fragment du document, donc sa longueur
    est la bonne étendue : le repli reste, il est nommé.

    C'est la règle que ``reading_record.py`` (#3393) appliquait déjà seul
    (``source_quote or text``) ; les autres sites s'y convertissent par
    ce helper. La porteuse est un dict de provenance ou un objet à champs
    ``offset``/``source_quote``. Rend ``(offset, offset + len(clé))``, ou
    ``None`` sans décalage entier — pas d'étendue affirmée.
    """
    offset = _unit_field(entry, "offset")
    if isinstance(offset, bool) or not isinstance(offset, int):
        return None
    quote = _unit_field(entry, "source_quote")
    key = quote if isinstance(quote, str) and quote else str(text)
    return (offset, offset + len(key))


# #3491 — caractères de queue derrière lesquels un « ? » peut se cacher
# (guillemets français, apostrophes droites/typographiques, parenthèse
# fermante) après rstrip des espaces.
_QUESTION_TAIL = " \t\r\n\"'”’«»)]"

#: #3499 — la fenêtre d'extension s'arrête à la FRONTIÈRE DE TOUR. Mesuré sur
#: le panel : 15 des 27 extensions la franchissaient, 12 en avalant la ligne du
#: locuteur suivant et 3 une didascalie ou une réaction du public — la réponse
#: citée était alors la parole d'un AUTRE. La ligne vide seule ne suffit pas
#: (un document du panel sépare ses tours ainsi, les autres non).
_TURN_LABEL_MAX = 60
_BLANK_LINE = re.compile(r"\n[ \t\r]*\n")


def _is_speaker_designation(label: str) -> bool:
    """Une désignation de locuteur — « Jean Dupont », « Le Maire ».

    Pas une phrase qui contient deux-points : la ponctuation de phrase
    l'exclut, le nombre de mots la borne, et chaque mot commence par une
    majuscule. Le prix d'un faux positif est une extension NON faite (la
    citation reste byte-identique), jamais une parole attribuée au mauvais
    locuteur.
    """
    label = label.strip()
    if not label or len(label) > _TURN_LABEL_MAX:
        return False
    if any(ch in label for ch in "!?;…,"):
        return False
    words = [word for word in label.split() if word]
    if not 1 <= len(words) <= 4:
        return False
    return all(word[0].isupper() for word in words)


def _turn_boundary_offset(window: str) -> Optional[int]:
    """L'index où le tour du locuteur s'arrête dans ``window``, sinon ``None``.

    Trois marqueurs, ceux que la mesure a trouvés : la ligne vide, la ligne
    du locuteur suivant, et la didascalie (parenthèse ou crochet en tête de
    ligne — « (Applaudissements) », « [Rires] »). Le premier rencontré borne
    la fenêtre.
    """
    offsets: List[int] = []
    blank = _BLANK_LINE.search(window)
    if blank is not None:
        offsets.append(blank.start())
    position = 0
    for index, line in enumerate(window.splitlines(keepends=True)):
        stripped = line.lstrip()
        head = position + (len(line) - len(stripped))
        if stripped[:1] in ("(", "["):
            offsets.append(head)
            break
        # Un tiret de dialogue en tête de LIGNE ouvre un autre locuteur ; le
        # tiret au début de la fenêtre, lui, prolonge la phrase du locuteur.
        if index > 0 and stripped[:1] in ("—", "–"):
            offsets.append(head)
            break
        label, sep, _rest = stripped.partition(":")
        if sep and _is_speaker_designation(label):
            offsets.append(head)
            break
        position += len(line)
    return min(offsets) if offsets else None


def ends_as_question(quote: str) -> bool:
    """#3491 — True quand la citation verbatim EST une question.

    Recensement mesuré sur les 10 états c4b (1406 unités) : 38 unités dont
    la source contient « ? », et 38/38 reprises comme paraphrase
    déclarative — l'extracteur gardait le contenu et perdait la force.
    Ce prédicat est la moitié déterministe du correctif : il décide depuis
    la CITATION, pas depuis une déclaration du modèle, donc toute unité
    sourcée-question est marquée quoi que le modèle ait dit.
    """
    return quote.rstrip(_QUESTION_TAIL).endswith("?")


def extend_question_quote(
    quote: str, raw_text: str, max_answer_chars: int = 160
) -> str:
    """#3491 — porte la réponse devant laquelle la citation s'arrête.

    Défaut mesuré : le ``source_quote`` d'une unité s'arrête au « ? » donc
    la réponse explicite du locuteur est dans les caractères SUIVANTS du
    texte, invisible pour toute lentille qui lit la citation. Cette fenêtre
    déterministe (même courtoisie que #3428 a donnée à la descente)
    étend la citation stockée par la phrase qui suit quand cette phrase
    est une RÉPONSE COURTE **du même tour** : non vide, d'au plus
    ``max_answer_chars``, et terminée par une ponctuation de phrase qui
    n'EST PAS un autre « ? » (une deuxième question n'est pas une réponse).
    Tout le reste — continuation longue, autre question, fin de texte,
    citation introuvable — laisse la citation byte-identique.

    #3499 — la fenêtre est d'abord BORNÉE au tour du locuteur
    (``_turn_boundary_offset``) : sans cela 15 des 27 extensions du panel
    citaient la ligne du locuteur suivant ou une didascalie comme la réponse
    du locuteur. Une réponse à cheval sur deux tours n'est pas une réponse.
    """
    span, _tag = locate_unit_span(quote, raw_text)
    if span is None:
        return quote
    window = raw_text[span[1] : span[1] + max_answer_chars + 2]
    boundary = _turn_boundary_offset(window)
    if boundary is not None:
        window = window[:boundary]
    stripped = window.lstrip()
    if not stripped:
        return quote
    cut = None
    for i, ch in enumerate(stripped):
        if ch in ".!?…":
            cut = i + 1
            break
    if cut is None:
        return quote  # pas de fin de phrase dans la fenêtre : pas une réponse courte
    answer = stripped[:cut]
    if answer.endswith("?") or len(answer) > max_answer_chars:
        return quote
    lead = window[: len(window) - len(stripped)]
    return quote + lead + answer


# #3584 — classes de forme d'une unité NON propositionnelle. Le recensement
# gratuit sur les états c6–c10 (50 docs-cycles) mesure la classe : 2 unités
# par run (une ligne de scène, une note de transcription) sont des unités
# « argument » dont la passe par argument dépose ensuite une détection à
# 0,98–0,99 dont la justification dit elle-même que le passage ne contient
# « ni proposition argumentative ni raisonnement ». La détection voyage
# ensuite dans les contre-arguments, le JTMS et l'Acte II. La réparation est
# PAR LA FORME, COMME UNE CLASSE (#3584) : jamais une liste de mots pris du
# corpus (règle 7 privacy), jamais un seuil de longueur (une phrase courte
# peut être un argument). Ce qui RESTE une unité : tout texte portant des
# lettres hors crochets/étiquette — y compris une unité qui OUVRE sur un
# crochet mais porte la phrase du locuteur derrière (9 unités de ce type sur
# un même doc du panel, mesurées).
_NON_PROP_BRACKET_SPAN = re.compile(r"\[[^\[\]]*\]")
# Étiquette de locuteur : préfixe sans minuscule ni chiffre (convention
# théâtre/transcription), ≤ 40 caractères. #3623 — UNE définition de la
# forme, DEUX terminateurs : « : » (la forme de #3584, où la réplique suit
# sur la même ligne) et « . » (la forme mesurée par #3623, où l'étiquette
# clôt la pièce et ouvre le tour suivant). Le splitheur
# (``text_to_kb_plugin``) et la porte ci-dessous lisent tous deux
# ``speaker_tag_form`` — jamais un mot du corpus, jamais une longueur.
_SPEAKER_TAG_BODY = r"[^a-zà-ÿ0-9\n]{1,40}"
_NON_PROP_SPEAKER_TAG = re.compile(rf"^{_SPEAKER_TAG_BODY}:")
_NON_PROP_SPEAKER_TAG_PERIOD = re.compile(rf"^{_SPEAKER_TAG_BODY}\.\s*$")
_NON_PROP_TIMESTAMP = re.compile(
    r"^\d{1,2}[:hH]\d{2}([:.]\d{2})?" r"\s*(?:[-–]\s*\d{1,2}[:hH]\d{2}([:.]\d{2})?)?$"
)
_NON_PROP_LETTERS = re.compile(r"[A-Za-zÀ-ÿœŒ]")


def speaker_tag_form(text: str) -> str:
    """#3623 — la forme d'étiquette de locuteur d'un texte, ``""`` sinon.

    Rend ``"tag_only"`` (le texte EST une étiquette : ``NOM.`` ou ``NOM:``),
    ``"tag_prefix"`` (le texte OUVRE sur une étiquette suivie de sa réplique,
    convention ``NOM:``) ou ``""``. Un seul prédicat pour deux lecteurs : le
    splitheur (``text_to_kb_plugin._split_sentences_with_offsets``), où une
    étiquette nue ouvre le tour SUIVANT, et la porte de forme
    (``non_propositional_form``), où une unité réduite à une étiquette ne
    porte aucune proposition (#3584). Le test ne lit que la forme — pas de
    mot du corpus, pas de longueur propre : le corps ``{1,40}`` est celui de
    ``_NON_PROP_SPEAKER_TAG``, et ``tag_only`` pour ``NOM:`` exige que le
    résidu après l'étiquette ne porte aucune lettre.
    """
    raw = (text or "").strip()
    if not raw:
        return ""
    if _NON_PROP_SPEAKER_TAG_PERIOD.match(raw):
        return "tag_only"
    match = _NON_PROP_SPEAKER_TAG.match(raw)
    if not match:
        return ""
    residue = raw[match.end() :]
    return "tag_only" if not _NON_PROP_LETTERS.search(residue) else "tag_prefix"


def speaker_tag_head(text: str) -> str:
    """#3557 — l'étiquette de locuteur en tête d'un texte, ``""`` sinon.

    Le complément de :func:`speaker_tag_form` pour le cadre de descente
    (#3557) : la FORME dit si un texte ouvre sur une étiquette, la TÊTE
    dit quelle étiquette — le texte jusqu'au terminateur inclus
    (``NOM.`` entier pour la forme point, ``NOM:`` pour les deux formes
    colon). Même vocabulaire, même frontière : jamais un mot du corpus,
    jamais une longueur propre.
    """
    raw = (text or "").strip()
    if not raw:
        return ""
    if _NON_PROP_SPEAKER_TAG_PERIOD.match(raw):
        return raw
    match = _NON_PROP_SPEAKER_TAG.match(raw)
    if not match:
        return ""
    return raw[: match.end()]


def non_propositional_form(unit_text: str) -> str:
    """#3584 — la classe de forme d'une unité, ``""`` si elle est propositionnelle.

    Rend ``""`` (l'unité reste une unité d'argument) ou le nom de la classe :
    ``bracket_only`` (didascalie / ligne de scène / note de transcription
    entièrement entre crochets), ``speaker_tag_only`` (étiquette de locuteur
    seule), ``timestamp_only`` (horodatage seul), ``no_letter_residue`` (une
    fois retirés crochets et étiquette, il ne reste aucune lettre). Le test
    ne lit QUE la forme — pas de mot du corpus, pas de longueur.

    Détail mesuré : l'extracteur peut transformer le crochet fermant en point
    (« [Un lieu, une scène. ») — la restauration est un fait de forme, pas une
    conjecture sur le contenu.
    """
    raw = (unit_text or "").strip()
    if not raw:
        return "empty"
    if raw.startswith("[") and raw.endswith("."):
        raw = raw[:-1] + "]"
    if raw.startswith("[") and raw.endswith("]"):
        if not _NON_PROP_BRACKET_SPAN.sub("", raw).strip():
            return "bracket_only"
    # #3623 — la forme période de l'étiquette de locuteur entre dans la
    # porte : une unité RÉDUITE à une étiquette (``NOM.``, ``NOM:``) ne porte
    # aucune proposition, quel que soit son terminateur. Mesuré : 3 unités de
    # ce type étaient mûes silencieusement sur un doc du panel (c17), et le
    # splitheur en produit désormais aux frontières de chunk.
    if speaker_tag_form(raw) == "tag_only":
        return "speaker_tag_only"
    # Résidu : le texte moins les spans entre crochets, moins l'étiquette de
    # locuteur de tête. Des lettres dans le résidu = une proposition possible.
    residue = _NON_PROP_SPEAKER_TAG.sub(
        "", _NON_PROP_BRACKET_SPAN.sub(" ", raw).strip()
    ).strip()
    if not _NON_PROP_LETTERS.search(residue):
        if _NON_PROP_SPEAKER_TAG.match(raw):
            return "speaker_tag_only"
        if _NON_PROP_TIMESTAMP.match(residue):
            return "timestamp_only"
        if not residue:
            return "bracket_only"
        return "no_letter_residue"
    return ""


# #3590 — un document peut DÉCLARER une partie de lui-même non établie : une
# note entre crochets qui dit que le passage n'a pas de transcription
# canonique, ou que sa langue est délibérément inventée. Mesuré au cycle 13 :
# sur un document du panel, la passe d'extraction fabrique un contenu
# DÉTERMINÉ pour une ligne que le document lui-même appelle charabia —
# l'unité tirée du passage déclaré porte une paraphrase précise, et la
# détection, les contre-arguments puis l'Acte II héritent de cette précision
# fabriquée. Le lecteur ci-dessous trouve les zones déclarées PAR LA FORME
# de la note, avec le vocabulaire PUBLIC de l'indétermination (fr+en) —
# jamais un mot pris au corpus (règle 7 privacy), jamais une longueur.
_INDET_NOTE_SPAN = re.compile(r"\[[^\[\]]*\]")
_INDET_SENTENCE = re.compile(r"[^.!?]+[.!?]?")
# La négation est BORNÉE au texte : « no canonical transcript », « aucun
# texte canonique », « pas de transcription » déclarent ; les mêmes mots sans
# négation (« the canonical transcript », « la transcription officielle »)
# disent le contraire et ne déclarent rien.
_INDET_NEGATION = re.compile(
    r"\b(?:no|not|non|aucun\w*|aucune\w*|pas\s+de|sans)(?![\w-])", re.IGNORECASE
)
_INDET_CANON_NOUN = re.compile(
    r"\b(?:canonical|canonique|transcript\w*|transcription\w*|verbatim|"
    r"reliable|fiable)\b",
    re.IGNORECASE,
)
# L'indétermination NOMMÉE : la langue est fabriquée, pseudo-, délibérée, ou
# la reconstitution est incertaine — une déclaration qui n'a pas besoin d'une
# négation pour se lire.
_INDET_INVENTION = re.compile(
    r"\b(?:pseudo[-\w]+|invent(?:é|ée|és|ées|ed|ion|ions)|fabriqu\w+|"
    r"fabricat\w+|délibér\w+|deliberate\w*|imaginar\w+|made[-\s]?up|"
    r"gibberish|charabia|incertain\w*|uncertain\w*|approximati\w*|"
    r"reconstitu\w*|reconstructi\w*)\b",
    re.IGNORECASE,
)
# Le signal d'annonce : une note déclarante qui ANNONCE ce qui suit ouvre une
# zone jusqu'au crochet suivant (forme à note unique en tête de document).
_INDET_ANNOUNCE = re.compile(
    r"\b(?:the\s+following|below|ci-dessous|ci-après|ce\s+qui\s+suit)\b",
    re.IGNORECASE,
)
# R1170 (#3590 rework) — le vocabulaire public de l'ÉTABLI : une note peut
# ANNONCER que ce qui suit est la portion établie, citable, de l'adresse.
# Lue avec un nom canonique NON nié dans la même phrase, cette annonce dit
# le CONTRAIRE d'une déclaration d'indétermination sur le passage qu'elle
# ouvre : l'échange annoncé stable n'est pas une zone non établie. Les
# flexions françaises restent bornées aux formes accordées du vocabulaire
# (revue 2 : jamais le préfixe ouvert, qui attraperait des mots plus longs).
_INDET_SETTLED = re.compile(
    r"\b(?:stable|citable|quotable|reliable|fiable|sûre?s?|établie?s?|settled"
    r"|only\s+(?:portion|part)|seule\s+partie)\b",
    re.IGNORECASE,
)
# Fenêtre maximale entre la négation et le nom nié, DANS la même phrase :
# assez large pour une négation qui précède le nom canonique de quelques
# mots, trop courte pour attraper un « not » sans rapport.
_INDET_NEGATION_WINDOW = 80


@dataclass(frozen=True)
class DeclaredIndeterminateSpan:
    """#3590 — un passage que le document lui-même déclare non établi.

    ``quote`` est la PHRASE de la note qui déclare (c'est elle que l'Acte II
    rend, pas la paraphrase extraite), ``offset`` sa position dans le texte
    source. ``start``/``end`` bornent la zone couverte par la déclaration.
    """

    start: int
    end: int
    quote: str
    offset: int


@dataclass(frozen=True)
class DeclaredIndeterminateDeclaration:
    """#3590 rework — une phrase par laquelle le document DÉCLARE une
    indétermination sur ses propres lignes (R1170).

    La déclaration SURVIT à la mort de la zone : un échange annoncé établi
    n'est pas un passage non établi, mais la langue inventée que la note
    nomme reste une déclaration — c'est elle que le prompt d'extraction et
    le bloc documentaire de l'Acte II rendent. ``rank`` : 2 = non-canonique
    nié, 1 = indétermination nommée.
    """

    quote: str
    offset: int
    rank: int


def _declaring_sentence(
    note_text: str, note_start: int
) -> Optional[Tuple[str, int, int]]:
    """La phrase qui déclare dans une note, son offset absolu, son rang.

    Rang 2 : le non-canonique est NIÉ dans la phrase (la déclaration la plus
    forte, celle qui nomme la zone). Rang 1 : l'indétermination est nommée
    sans négation (langue inventée, reconstitution incertaine).
    """
    best: Optional[Tuple[str, int, int]] = None
    for match in _INDET_SENTENCE.finditer(note_text or ""):
        raw = match.group(0)
        sentence = raw.strip()
        if not sentence:
            continue
        negated = False
        for negation in _INDET_NEGATION.finditer(sentence):
            window = sentence[negation.end() : negation.end() + _INDET_NEGATION_WINDOW]
            if _INDET_CANON_NOUN.search(window):
                negated = True
                break
        if not (negated or _INDET_INVENTION.search(sentence)):
            continue
        rank = 2 if negated else 1
        if best is None or rank > best[2]:
            lead = len(raw) - len(raw.lstrip())
            best = (sentence, note_start + match.start() + lead, rank)
    return best


def _unnegated_canon_noun(sentence: str) -> bool:
    """Un nom canonique de la phrase qui n'est PAS nié (liaison #3590).

    La négation est la même fenêtre avant le nom que celle de la
    déclaration : un « no canonical transcript » n'annonce rien d'établi,
    seul un nom canonique SANS négation dans sa fenêtre le peut.
    """
    for noun in _INDET_CANON_NOUN.finditer(sentence):
        for negation in _INDET_NEGATION.finditer(sentence):
            if 0 <= noun.start() - negation.end() <= _INDET_NEGATION_WINDOW:
                break
        else:
            return True
    return False


def _settled_announce(note_text: str) -> bool:
    """R1170 (#3590 rework) — la note ANNONCE ce qui suit comme ÉTABLI.

    Une phrase de la note porte le signal d'annonce, un marqueur d'établi
    (stable, citable, seule portion…), et un nom canonique NON nié : la
    note dit alors le CONTRAIRE d'une déclaration d'indétermination sur le
    passage qui la suit — elle ne peut ouvrir aucune zone non établie.
    Mesuré : l'ouverture de l'échange mesuré annonce l'échange qui vient
    comme la portion établie et citable de l'adresse — l'échange couvert
    n'est PAS déclaré non établi, seule la langue d'un parti l'est.
    """
    for match in _INDET_SENTENCE.finditer(note_text or ""):
        sentence = match.group(0).strip()
        if not sentence:
            continue
        if not _INDET_ANNOUNCE.search(sentence):
            continue
        if not _INDET_SETTLED.search(sentence):
            continue
        if _unnegated_canon_noun(sentence):
            return True
    return False


def declared_indeterminate_spans(text: str) -> List[DeclaredIndeterminateSpan]:
    """#3590 — les zones que le document lui-même déclare non établies.

    Deux formes, mesurées sur l'état enregistré du cycle 13 :

    (a) le passage ENTRE deux notes déclarantes consécutives — une note qui
        ouvre en nommant la langue fabriquée, une qui ferme en niant la
        transcription canonique, encadrent le corps déclaré. La zone est
        nommée par la déclaration la plus forte (non-canonique nié) des
        deux ;
    (b) une note déclarante dont la phrase de déclaration ANNONCE ce qui
        suit (« the following », « below », « ci-dessous », « ci-après »,
        « ce qui suit ») : la zone court de la fin de la note au crochet
        suivant (ou à la fin du texte). Le signal doit vivre dans la PHRASE
        qui déclare — une note qui décrit une scène puis annonce ailleurs ne
        ouvre rien : mesuré sur le document du cycle 13, la note d'ouverture
        décrit la langue fabriquée dans une phrase et annonce dans une autre,
        et c'est la note de fermeture — le non-canonique nié, forme (a) — qui
        nomme le passage.

    R1170 (rework) — une note qui ANNONCE ce qui suit comme ÉTABLI (une
    phrase d'ouverture qui dit de l'échange qui vient qu'il est la portion
    établie et citable de l'adresse) n'ouvre AUCUNE zone : le passage
    annoncé est celui que le document dit établi, pas un passage non établi.
    Ce qui reste de la note est sa déclaration de langue
    (rendue par ``declared_indeterminate_declarations``), jamais une zone.
    Sur l'échange mesuré — deux tours, la langue inventée d'un parti puis la
    ligne en clair d'un autre — la marque ne tombe donc sur AUCUN tour : le
    document ne déclare non établi ni l'un ni l'autre.

    Une note n'est JAMAIS sa propre zone : ses mots sont la DÉCLARATION, pas
    le passage déclaré. Rend les zones ordonnées, sans recouvrement.

    Un ``raw_text`` qui n'est pas une chaîne (un état mocké, #1290 : le
    writer y lit ``getattr(state, "raw_text", "") or ""`` qui rend le mock
    tel quel) n'est pas un document : aucune zone, jamais une exception.
    """
    source = text if isinstance(text, str) else ""
    notes: List[Tuple[int, int, str, int, int, bool]] = []
    for match in _INDET_NOTE_SPAN.finditer(source):
        found = _declaring_sentence(match.group(0), match.start())
        if found is None:
            continue
        sentence, offset, rank = found
        settled = _settled_announce(match.group(0))
        notes.append((match.start(), match.end(), sentence, offset, rank, settled))
    if not notes:
        return []
    zones: List[DeclaredIndeterminateSpan] = []
    for first, second in zip(notes, notes[1:]):
        if second[0] <= first[1]:
            continue
        # R1170 — une note qui annonce ce qui suit comme ÉTABLI n'ouvre pas
        # de zone : le passage qu'elle ouvre est celui qu'elle dit établi.
        if first[5]:
            continue
        declaring = second if second[4] >= first[4] else first
        zones.append(
            DeclaredIndeterminateSpan(
                start=first[1],
                end=second[0],
                quote=declaring[2],
                offset=declaring[3],
            )
        )
    brackets = [match.start() for match in _INDET_NOTE_SPAN.finditer(source)]
    for _note_start, note_end, sentence, offset, _rank, settled in notes:
        if not _INDET_ANNOUNCE.search(sentence):
            continue
        if settled:
            continue
        following = next((pos for pos in brackets if pos >= note_end), len(source))
        if following <= note_end:
            continue
        zones.append(
            DeclaredIndeterminateSpan(
                start=note_end, end=following, quote=sentence, offset=offset
            )
        )
    zones.sort(key=lambda zone: (zone.start, zone.end))
    kept: List[DeclaredIndeterminateSpan] = []
    for zone in zones:
        if kept and kept[-1].start <= zone.start and zone.end <= kept[-1].end:
            continue
        kept.append(zone)
    return kept


def declared_indeterminate_declarations(
    text: str,
) -> List[DeclaredIndeterminateDeclaration]:
    """#3590 rework — les phrases par lesquelles le document DÉCLARE.

    Rend chaque note déclarante par sa phrase déclarante (la plus forte de
    la note), dans l'ordre du document. Contrairement aux zones, les
    déclarations SURVIVENT à l'annonce d'établi : la note qui dit à la fois
    « langue inventée » et « l'échange qui suit est établi » ne ouvre pas de
    zone, mais sa déclaration de langue reste à rendre — au prompt
    d'extraction (ask 1) et au bloc documentaire de l'Acte II.

    Même garde qu'ailleurs : un ``raw_text`` qui n'est pas une chaîne n'est
    pas un document — liste vide, jamais une exception.
    """
    source = text if isinstance(text, str) else ""
    found: List[DeclaredIndeterminateDeclaration] = []
    for match in _INDET_NOTE_SPAN.finditer(source):
        declaring = _declaring_sentence(match.group(0), match.start())
        if declaring is None:
            continue
        sentence, offset, rank = declaring
        found.append(
            DeclaredIndeterminateDeclaration(quote=sentence, offset=offset, rank=rank)
        )
    return found


def declared_indeterminate_span_at(
    offset: Optional[int], spans: List[DeclaredIndeterminateSpan]
) -> Optional[DeclaredIndeterminateSpan]:
    """#3590 — la zone déclarée qui contient ``offset``, s'il y en a une.

    ``None`` (position nommée absente, #1019) n'est jamais dans une zone :
    une absence de position ne prouve pas l'appartenance au passage déclaré.
    """
    if offset is None:
        return None
    for span in spans:
        if span.start <= offset < span.end:
            return span
    return None


@dataclass
class ArgumentProfile:
    """Aggregated view of all analysis data for a single argument."""

    arg_id: str
    description: str
    fallacies: List[Dict[str, Any]] = field(default_factory=list)
    quality_score: Optional[Dict[str, Any]] = None
    counter_arguments: List[Dict[str, Any]] = field(default_factory=list)
    jtms_beliefs: List[Dict[str, Any]] = field(default_factory=list)
    formal_results: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class DesignationRecord:
    """Trace d'une désignation motivée du PM conversationnel (CONV-C #1334).

    Une structure commune servent trois consommateurs : (1) les métriques
    CONV-A/C (conduite non-round-robin démontrable), (2) l'audit anti-runaway
    #708 (cap respecté, fail-loud sur breach), (3) l'Acte II de CONV-D
    (restitution de la délibération — ne doit narrer QUE des events tracés).

    Attributes:
        turn: Index du tour pipeline-global (auto si None : len(trace)+1).
        designated_agent: Nom exact de l'agent convoqué (ex. "FormalAgent").
        motivation: 1-2 phrases du PM sur POURQUOI maintenant (obligatoire).
        trigger: "initial" | "deepening" | "synergy" | "convergence".
        state_fingerprint_before: Empreinte de l'état avant l'appel (counts).
        state_fingerprint_after: Empreinte après le retour de l'agent (backfill
            par ``_run_phase``), None tant que l'agent n'a pas répondu.
        delta_summary: Résumé humain du delta observé (backfill ``_run_phase``).
    """

    designated_agent: str
    motivation: str
    trigger: str
    turn: Optional[int] = None
    state_fingerprint_before: Optional[Dict[str, Any]] = None
    state_fingerprint_after: Optional[Dict[str, Any]] = None
    delta_summary: Optional[str] = None


def count_designation_turns(trace: Any) -> int:
    """Number of genuine PM designations in a deliberation trace (#1765).

    A :class:`DesignationRecord` carries **no** ``record_type`` (it is the
    ``asdict`` of the dataclass); every non-designation entry declares one.
    Counting by allow-list — "a designation is a record with no marker" —
    instead of by exclusion list ("everything that is not a ``cap_breach``")
    is what keeps this number honest when a marker type is added.

    #1765: this is the single definition. #1751 flipped the orchestrator's
    copy to the allow-list and left the state snapshot's copy on the exclusion
    list, so the same field name reported two different numbers — and the
    inflated one was the one handed to the agents (``get_current_state_snapshot``
    defaults to ``summarize=True``). One name, one calculation, two callers.
    """
    return sum(
        1 for r in trace or [] if isinstance(r, dict) and r.get("record_type") is None
    )


def record_unresolved_designation(
    state: Any,
    requested_agent: str,
    present_agents: List[str],
    selection_path: str = "",
) -> None:
    """Guarded entry point for :meth:`UnifiedAnalysisState.record_designation_unresolved`.

    #1751. The selectors that can absorb a designation
    (``DelegatingSelectionStrategy``,
    ``conversational_orchestrator._select_next_agent``; the third,
    ``BalancedParticipationStrategy``, was retired with its class in #2699)
    only ever type-check the
    ``RhetoricalAnalysisState`` **base**, which carries no deliberation trace.
    Recording is therefore best-effort: on a state without the trace this is a
    no-op and selection proceeds exactly as before. Making it mandatory would
    turn every non-conversational caller into an ``AttributeError`` — a louder
    absorption is not worth a new crash site.
    """
    recorder = getattr(state, "record_designation_unresolved", None)
    if recorder is None:
        return
    try:
        recorder(
            requested_agent=requested_agent,
            present_agents=present_agents,
            selection_path=selection_path,
        )
    except Exception:  # pragma: no cover - never let bookkeeping break selection
        state_logger.debug("record_designation_unresolved failed", exc_info=True)


class RhetoricalAnalysisState:
    """Représente l'état partagé d'une analyse rhétorique collaborative."""

    # ... (Le code complet de la classe RhetoricalAnalysisState tel que fourni dans la réponse précédente va ici) ...
    # Structure des données de l'état (pour référence)
    raw_text: str
    analysis_tasks: Dict[str, str]  # {task_id: description}
    identified_arguments: Dict[str, str]  # {arg_id: description}
    identified_fallacies: Dict[
        str, Dict[str, str]
    ]  # {fallacy_id: {type:..., justification:..., target_argument_id?:...}}
    belief_sets: Dict[
        str, Dict[str, Any]
    ]  # {bs_id: {logic_type:..., content:..., propositions?:[...]}}
    query_log: List[
        Dict[str, str]
    ]  # [{log_id:..., belief_set_id:..., query:..., raw_result:...}]
    answers: Dict[
        str, Dict[str, Any]
    ]  # {task_id: {author_agent:..., answer_text:..., source_ids:[...]}}
    final_conclusion: Optional[str]
    _next_agent_designated: Optional[
        str
    ]  # Nom de l'agent désigné pour le prochain tour

    def __init__(self, initial_text: str):
        """Initialise un état vide avec le texte brut."""
        self.raw_text = initial_text
        self.analysis_tasks = {}
        self.identified_arguments = {}
        self.identified_fallacies = {}
        self.belief_sets = {}
        self.query_log = []
        self.answers = {}
        self.extracts: List[Dict[str, Any]] = []
        self.errors: List[Dict[str, Any]] = []
        self.final_conclusion = None
        self._next_agent_designated = None
        # #1737: dernière sélection de fenêtre de lecture par site —
        # {site: {"status": ..., "offset": ..., "window": ...}}. Écrit par
        # reading_window.selected_text, lu par le rapport (build_narrative).
        self.reading_window_status: Dict[str, Dict[str, Any]] = {}
        # #2850 slice A — provenance de chaque unité d'identified_arguments :
        # {arg_id: {"producer": "llm_extract"|"kb_heuristic"|"agent_extract"
        #           (#4236), "offset": int|None,
        #           "offset_basis": str, "source_quote": str}}. Side-table :
        # la VALEUR d'identified_arguments reste le texte seul (~20 lecteurs
        # la lisent telle quelle). Écrite par add_argument(producer=...),
        # lue par le sélecteur de couverture et le rendu des Actes.
        self.argument_provenance: Dict[str, Dict[str, Any]] = {}
        state_logger.debug(
            f"Nouvelle instance RhetoricalAnalysisState créée (id: {id(self)}) avec texte (longueur: {len(initial_text)})."
        )

    def record_reading_window(
        self, site: str, selection: Any, extra: Optional[Dict[str, Any]] = None
    ) -> None:
        """#1737 — enregistre la sélection de fenêtre d'un site de lecture.

        Le statut tri-état (selected / no_punctuated_span_found / empty_input
        / short_input) doit rester visible jusqu'au rapport : un statut que
        personne ne relit est la forme #1019.

        ``extra`` (#3105) porte la forme d'un site qui ne lit pas UNE fenêtre
        mais un ensemble d'unités : ``units`` lues, ``unit_total`` de la
        population, ``span_lo``/``span_hi`` en offsets. Les clés de base
        restent identiques — un site à fenêtre n'ajoute rien.
        """
        entry: Dict[str, Any] = {
            "status": getattr(selection, "status", str(selection)),
            "offset": getattr(selection, "offset", 0),
            "window": getattr(selection, "window", 0),
        }
        if extra:
            entry.update(extra)
        self.reading_window_status[site] = entry

    def _generate_id(self, prefix: str, current_dict_or_list: Any) -> str:
        """Génère un ID simple basé sur la taille actuelle."""
        index = 0
        try:
            if isinstance(current_dict_or_list, (dict, list)):
                index = len(current_dict_or_list)
            else:
                index = 0
                state_logger.warning(
                    f"_generate_id: Type inattendu '{type(current_dict_or_list)}' pour prefix '{prefix}'. Index sera 0."
                )
        except Exception as e:
            state_logger.error(
                f"Erreur dans _generate_id pour prefix '{prefix}': {e}", exc_info=True
            )
            index = 999
        safe_index = min(index, 9999)
        return f"{prefix}_{safe_index + 1}"

    def _refuse_field_name_as_content(self, writer: str, value: Any) -> None:
        """#3268/#3275 — un texte n'est pas le nom d'un champ de cet état.

        Le défaut mesuré (#3268, distillation jsboige/CoursIA#18395) : un
        producteur qui écrit ce qu'il lit de sa propre structure enregistre une
        entrée fantôme (``arg_1 = "analysis_state"``), et tous les lecteurs aval
        la comptent — la garde de croissance prend ``len()``, donc le run se
        valide sans qu'aucun contenu n'existe.

        **Une seule source de vocabulaire pour les six writers** : les noms que
        CETTE instance porte (``vars``). Une liste noire codée en dur est un
        contrepoids — elle périme au premier champ renommé et ne couvre que les
        noms qu'on a pensé à y mettre ; les témoins anti-pendule de #3268 et de
        #3275 mesurent exactement ce coût (un champ de sous-classe accepté sur
        la base, refusé sur la sous-classe).

        Refuse un NOM DE CHAMP, pas une non-citation : la paraphrase reste un
        contenu (témoins dédiés dans les deux suites), sinon la porte casserait
        les extractions honnêtes et se substituerait à la provenance, qui traite
        déjà la traçabilité.

        Mesures avant écriture : #3268 — 829 littéraux atteignant un
        ``add_argument``, 0 collision ; #3275 — 168 littéraux sur les cinq
        writers frères (``add_task`` 31, ``add_fallacy`` 90,
        ``add_belief_set`` 18, ``add_extract`` 4, ``add_counter_argument`` 25),
        0 collision avec le vocabulaire des deux classes.
        """
        if isinstance(value, str) and value.strip() in vars(self):
            raise ValueError(
                f"{writer}: '{value.strip()}' est le nom d'un champ de l'état, "
                "pas un contenu du texte (#3268, #3275)"
            )

    def add_task(self, description: str) -> str:
        """Ajoute une tâche d'analyse et retourne son ID.

        #3275 — la tâche EST un fragment du texte : un nom de champ de l'état
        est refusé par la porte partagée (#3268), comme pour les autres writers.
        """
        self._refuse_field_name_as_content("add_task", description)
        task_id = self._generate_id("task", self.analysis_tasks)
        self.analysis_tasks[task_id] = description
        state_logger.info(f"Tâche ajoutée: {task_id} - '{description[:60]}...'")
        state_logger.debug(f"État tasks après ajout {task_id}: {self.analysis_tasks}")
        return task_id

    def add_argument(
        self,
        description: str,
        producer: Optional[str] = None,
        source_quote: Optional[str] = None,
        offset: Optional[int] = None,
        move_author: Optional[str] = None,
    ) -> str:
        """Ajoute un argument identifié et retourne son ID.

        #2850 slice A — ``producer`` ("llm_extract" | "kb_heuristic" |
        "agent_extract", #4236) enregistre
        la provenance dans ``argument_provenance``, avec l'offset calculé par
        LA règle unique (``locate_unit_offset``) : la clé cherchée est la
        citation source quand elle existe, le texte sinon. Absence d'offset =
        nommée (jamais 0). Sans ``producer``, aucun enregistrement : les
        appelants hors couverture gardent le comportement d'avant.

        #4236 — ``PRODUCER_AGENT_EXTRACT`` est ce que portent les fonctions
        noyau : une unité qu'un agent a écrite porte son producteur et, si
        l'agent a donné le passage, sa position ; sinon une absence NOMMÉE
        d'offset. Une unité sans producteur n'est pas une unité sans
        provenance : le lecteur ne peut plus lire l'absence de provenance
        comme « l'ouverture du document ».

        #2973 (Expected 2) — quand le producteur a enregistré la position à
        laquelle il a extrait (``offset`` : le splitter kb_heuristic la connaît
        exactement au moment du découpage), elle est utilisée TELLE QUELLE
        (base ``"producer-recorded"``) : la recherche par ``locate_unit_offset``
        n'est plus que le fallback (producteur sans position, ou position hors
        bornes du texte source).

        #3162 item 2 — ``move_author`` dit À QUI est la position portée par
        l'unité, dans le vocabulaire fermé de #3180 (``speaker`` | ``reported``),
        et suit la MÊME porte que ``add_fallacy`` : une valeur hors vocabulaire
        n'est pas écrite, une valeur absente n'est pas défautée (#1019). Le
        champ vit dans ``argument_provenance[arg_id]``, donc seulement quand
        ``producer`` en a ouvert l'entrée.

        #3491 — la FORCE d'une unité sourcée-question ne demande aucun champ :
        la citation étendue (``extend_question_quote``) la porte, et le
        lecteur qui veut la force lit la citation. Le champ ``form`` de la
        première version n'avait aucun lecteur — retiré plutôt que gardé
        (#3499).
        """
        # #3268, porte partagée depuis #3275 : vocabulaire dérivé de
        # ``vars(self)`` dans ``_refuse_field_name_as_content`` — rationale,
        # mesures et anti-pendule documentés là-bas, une seule fois.
        self._refuse_field_name_as_content("add_argument", description)
        arg_id = self._generate_id("arg", self.identified_arguments)
        self.identified_arguments[arg_id] = description
        if producer:
            entry: Dict[str, Any] = {"producer": producer}
            stated = (
                offset
                if isinstance(offset, int) and not isinstance(offset, bool)
                else None
            )
            if (
                stated is not None
                and self.raw_text
                and 0 <= stated < len(self.raw_text)
            ):
                entry["offset"] = stated
                entry["offset_basis"] = "producer-recorded"
            else:
                key = str(source_quote) if source_quote else description
                found, basis = locate_unit_offset(key, self.raw_text or "")
                entry["offset"] = found
                entry["offset_basis"] = basis
            if source_quote:
                entry["source_quote"] = str(source_quote)
            if move_author in MOVE_AUTHORS:
                entry["move_author"] = str(move_author)
            self.argument_provenance[arg_id] = entry
        state_logger.info(f"Argument ajouté: {arg_id} - '{description[:60]}...'")
        state_logger.debug(
            f"État arguments après ajout {arg_id}: {self.identified_arguments}"
        )
        return arg_id

    def add_fallacy(
        self,
        fallacy_type: str,
        justification: str,
        target_arg_id: Optional[str] = None,
        family: str = "",
        taxonomy_path: str = "",
        confidence: Optional[float] = None,
        problematic_quote: Optional[str] = None,
        passage_origin: str = "",
        confidence_note: str = "",
        detection_paths: Optional[List[str]] = None,
        move_author: Optional[str] = None,
        move_author_label: Optional[str] = None,
        register_test: str = "",
        unreadable_fields: Optional[Dict[str, str]] = None,
        phase_index: Optional[int] = None,
        widenet_occurrence_key: str = "",
    ) -> str:
        """Ajoute un sophisme identifié et retourne son ID.

        ``confidence`` et ``problematic_quote`` sont des CHAMPS, pas de la
        prose (#2972). Le writer de la descente hiérarchique repliait la
        confiance dans la justification (``[confidence:0.90]``) : aucun
        lecteur ne pouvait filtrer dessus, et un lecteur qui voulait trier
        les confirmations devait parser du texte. Mesuré avant le
        déplacement : zéro lecteur de ce marqueur dans le dépôt.

        ``None`` et ``0.0`` restent distincts : une lane qui n'a pas mesuré
        de confiance n'en déclare pas une nulle (famille #1019).

        #3054 — ``confidence_note`` voyage à côté de la confiance : la raison
        pour laquelle elle est absente (note #3034) atteint l'état, pas
        seulement le JSON de descente. Stockée seulement si non vide — une
        lecture fidèle n'a pas de note, et une clé vide serait du bruit.

        #3180 — ``move_author`` dit À QUI est le geste, ``move_author_label``
        nomme le tiers quand il est nommé. La définition des valeurs est
        DISCRIMINANTE et n'existe qu'à un seul endroit,
        ``fallacy_attribution.MOVE_AUTHOR_DEFINITIONS_FR`` (#3429, #3754) :
        elle se lit là, elle ne se résume pas ici. Sans ce
        champ, l'attribution passait implicitement par ``target_argument_id``
        et tout lecteur créditait le locuteur d'un sophisme que le détecteur
        avait localisé dans une parole RAPPORTÉE. Vide = non dit : le champ
        n'est alors pas stocké, et les lecteurs gardent l'attribution au
        locuteur sans inventer de tiers (famille #1019).

        #3275 — la justification EST un fragment du texte : un nom de champ de
        l'état y est refusé par la porte partagée de #3268.

        #3391 — ``register_test`` est le test de proportionnalité que la
        famille émotion / loyauté / drapeau porte : ``disproportionate`` (l'appel
        dépasse ce que le texte énonce, le drapeau tient) ou ``proportionate``
        (légitime dans son registre — la descente ne le confirme alors PAS comme
        sophisme, et enregistre ce verdict sur l'issue de branche). Seul le
        vocabulaire fermé est stocké, via la même porte que ``move_author`` : une
        valeur inconnue est une absence, jamais une mesure (#3029), et les
        lecteurs impriment l'absence de test au lieu de supposer qu'il a eu lieu.

        #3919 — ``move_author="editorial"`` exige un cadre éditorial : la note
        de l'éditeur ou du traducteur doit exister dans le document à l'endroit
        de l'unité. La règle est symétrique de #3741 (qui règle l'auteur SUR une
        note) et s'applique ici, où tous les écrivains aboutissent ; quand
        l'unité n'est pas entièrement dans une note, la valeur déclarée est
        refusée, remplacée par l'auteur de la provenance de l'unité s'il est
        déclaré, et ``move_author_refusal`` nomme ce qui a été fait. Le défaut
        « locuteur » n'est jamais inventé pour combler le vide (#1019).

        #3747 — ``author_disagreement`` dit que la lecture de la walk DIVERGE
        de celle de l'extraction : ``{"unit_stated": …, "answered": …}`` quand
        l'auteur ÉNONCÉ par la walk (``move_author``, tel qu'il entre ici,
        avant toute règle de cadre) diffère de l'auteur que la provenance de
        l'unité déclare. La porte le DÉRIVE — aucun paramètre ne l'écrit, un
        appelant qui en passe un est refusé comme tout mot-clé inconnu.
        Silence, valeur hors vocabulaire ou même auteur ⇒ pas de champ : une
        absence n'est pas un désaccord (#3029).

        #3917 — ``phase_index`` est le rang du record dans la LISTE de la
        phase qui l'a produit. Le state garde les sophismes dans un dict, dont
        l'ordre n'est pas celui de la phase : sans ce rang, un rejeu libre ne
        peut pas reconstruire la tête de six que la phase JTMS a réellement
        appliquée (mesuré : un document c25 sur dix divergere). Absent =
        producteur qui ne l'a pas déclaré ; aucun rang n'est inventé.
        """
        self._refuse_field_name_as_content("add_fallacy", justification)
        fallacy_id = self._generate_id("fallacy", self.identified_fallacies)
        entry: Dict[str, Any] = {"type": fallacy_type, "justification": justification}
        if widenet_occurrence_key:
            entry["widenet_occurrence_key"] = widenet_occurrence_key
        if phase_index is not None:
            entry["phase_index"] = int(phase_index)
        if family:
            entry["family"] = family
        if taxonomy_path:
            entry["taxonomy_path"] = taxonomy_path
        if confidence is not None:
            entry["confidence"] = float(confidence)
        if problematic_quote:
            entry["problematic_quote"] = str(problematic_quote)
        # #4284 — l'origine de la citation : ``justification`` quand le
        # passage a été LOCALISÉ dans le document à partir des fragments
        # que la justification cite, et non donné par le détecteur. Seule
        # une valeur du vocabulaire fermé est stockée : une valeur
        # inconnue est une absence, jamais une mesure (#3029). Vide = le
        # détecteur a donné la citation lui-même — l'absence se lit comme
        # telle.
        if passage_origin in PASSAGE_ORIGINS:
            entry["passage_origin"] = passage_origin
        if confidence_note:
            entry["confidence_note"] = str(confidence_note)
        # #3105 — la provenance du sophisme voyage jusqu'à l'état : le
        # registre de lecture crédite chaque site avec ce que SON chemin a
        # produit, jamais le total de la population.
        if detection_paths:
            entry["detection_paths"] = [str(p) for p in detection_paths]
        # #3180 — dont le geste est le sophisme, quand le détecteur l'a dit.
        # Seules les valeurs du vocabulaire fermé sont stockées : une valeur
        # inconnue n'est pas une mesure, et un lecteur ne doit pas la lire
        # « locuteur ». #3919 — ``editorial`` est un fait du CADRE, pas de la
        # phrase du détecteur : sur un cadre qui ne nomme aucune note,
        # l'appareil du texte ne peut pas commettre le geste, donc la valeur
        # déclarée n'est pas stockable. Elle cède la place à l'extraction de
        # l'unité quand celle-ci énonce un auteur, et le champ reste absent
        # (raison nommée) sinon — jamais le défaut « locuteur ». Cadre non
        # mesurable (pas de texte, pas d'offset) ⇒ la paire voyage inchangée.
        _provenance_author = ""
        _provenance = getattr(self, "argument_provenance", None)
        _prov_entry = (
            _provenance.get(target_arg_id)
            if target_arg_id and isinstance(_provenance, dict)
            else None
        )
        if isinstance(_prov_entry, dict):
            _stated_prov = _prov_entry.get("move_author")
            if isinstance(_stated_prov, str):
                _provenance_author = _stated_prov
        # #3747 — hors note, un ``reported`` qui ne nomme aucun tiers, ou qui
        # nomme l'orateur lui-même, cède aussi la place à l'extraction.
        _author, _author_label, _author_refusal = move_author_on_document(
            self, target_arg_id, move_author, move_author_label
        )
        if _author:
            entry["move_author"] = _author
            if _author_label:
                entry["move_author_label"] = _author_label
        if _author_refusal:
            entry["move_author_refusal"] = _author_refusal
        # #3747 — la réponse ÉNONCÉE de la walk contre l'auteur déclaré par
        # l'unité, lues toutes deux avant que la règle de cadre ne déplace
        # la paire : hors note, un ``editorial`` énoncé cède la place à
        # l'auteur de l'unité (#3919), et le désaccord est bien entre ce que
        # la walk a répondu et ce que l'extraction a déclaré.
        _disagreement = move_author_disagreement(move_author, _provenance_author)
        if _disagreement is not None:
            entry[AUTHOR_DISAGREEMENT_KEY] = {
                "unit_stated": _disagreement[0],
                "answered": _disagreement[1],
            }
        # #3391 — the register test, through the closed vocabulary's own gate:
        # an unknown value is absence, never a measurement (#3029).
        _register_test = normalize_register_test(register_test)
        if _register_test:
            entry["register_test"] = _register_test
        # #3789 — la note d'un champ de réponse que le modèle a énoncé dans un
        # type que le contrat ne demande pas (``{"explanation": "objet"}``) :
        # le champ se vide, la note nomme le type REÇU et voyage avec la
        # détection, pour qu'un lecteur ne prenne pas le vide pour une
        # omission (#3029, sur les autres champs). Stockée telle que
        # l'écrivain la donne — des noms, jamais la valeur énoncée (sortie du
        # modèle, #1019) ; ici rien n'est converti en texte par force. Vide =
        # lecture fidèle, et la clé n'existe alors pas. Les lecteurs passent
        # par ``unreadable_reply_fields`` (plugins.identification_models),
        # la porte qui ne retient que des noms.
        if isinstance(unreadable_fields, dict) and unreadable_fields:
            entry["unreadable_fields"] = dict(unreadable_fields)
        log_target_info = ""
        if target_arg_id:
            if target_arg_id not in self.identified_arguments:
                state_logger.warning(
                    f"ID argument cible '{target_arg_id}' pour sophisme '{fallacy_id}' non trouvé dans les arguments identifiés ({list(self.identified_arguments.keys())})."
                )
            entry["target_argument_id"] = target_arg_id
            log_target_info = f" (cible: {target_arg_id})"
        self.identified_fallacies[fallacy_id] = entry
        state_logger.info(
            f"Sophisme ajouté: {fallacy_id} - Type: {fallacy_type}{log_target_info}"
        )
        state_logger.debug(
            f"État fallacies après ajout {fallacy_id}: {self.identified_fallacies}"
        )
        return fallacy_id

    def add_belief_set(
        self,
        logic_type: str,
        content: str,
        propositions: Optional[List[str]] = None,
    ) -> str:
        """Ajoute un belief set formel et retourne son ID.

        ``propositions`` (PL) est conservé quand il est fourni : l'agent
        propositionnel n'interroge que des propositions déclarées, donc un
        belief set reconstruit sans elles ne donne aucune requête (#2643).

        #3275 — le contenu EST du texte formel, pas le nom d'un champ : la
        porte partagée de #3268 le refuse.
        """
        self._refuse_field_name_as_content("add_belief_set", content)
        normalized_type = logic_type.strip().lower().replace(" ", "_")
        bs_id = self._generate_id(f"{normalized_type}_bs", self.belief_sets)
        entry: Dict[str, Any] = {"logic_type": logic_type, "content": content}
        if propositions is not None:
            entry["propositions"] = list(propositions)
        self.belief_sets[bs_id] = entry
        state_logger.info(f"Belief Set ajouté: {bs_id} - Type: {logic_type}")
        state_logger.debug(f"État belief_sets après ajout {bs_id}: {self.belief_sets}")
        return bs_id

    def log_query(self, belief_set_id: str, query: str, raw_result: str) -> str:
        """Enregistre une requête formelle et son résultat brut."""
        log_id = self._generate_id("qlog", self.query_log)
        if belief_set_id not in self.belief_sets:
            state_logger.warning(
                f"ID Belief Set '{belief_set_id}' pour query log '{log_id}' non trouvé dans les belief sets ({list(self.belief_sets.keys())})."
            )
        log_entry = {
            "log_id": log_id,
            "belief_set_id": belief_set_id,
            "query": query,
            "raw_result": raw_result,
        }
        self.query_log.append(log_entry)
        state_logger.info(
            f"Requête loggée: {log_id} (sur BS: {belief_set_id}, Query: '{query[:60]}...')"
        )
        state_logger.debug(
            f"État query_log après ajout {log_id} (taille: {len(self.query_log)}): {self.query_log}"
        )
        return log_id

    def add_answer(
        self, task_id: str, author_agent: str, answer_text: str, source_ids: List[str]
    ) -> None:
        """Ajoute la réponse d'un agent à une tâche spécifiques."""
        if task_id not in self.analysis_tasks:
            state_logger.warning(
                f"ID Tâche '{task_id}' pour réponse de '{author_agent}' non trouvé dans les tâches définies ({list(self.analysis_tasks.keys())})."
            )
        self.answers[task_id] = {
            "author_agent": author_agent,
            "answer_text": answer_text,
            "source_ids": source_ids,
        }
        state_logger.info(
            f"Réponse ajoutée pour tâche '{task_id}' par agent '{author_agent}'."
        )
        state_logger.debug(
            f"État answers après ajout réponse pour {task_id}: {self.answers}"
        )

    def set_conclusion(self, conclusion: str) -> None:
        """Enregistre la conclusion finale de l'analyse."""
        self.final_conclusion = conclusion
        state_logger.info(f"Conclusion finale enregistrée : '{conclusion[:60]}...'")
        state_logger.debug(
            f"État final_conclusion après enregistrement: {self.final_conclusion is not None}"
        )

    def add_identified_arguments(
        self, arguments: List[str], producer: Optional[str] = None
    ) -> None:
        """Ajoute une liste d'arguments identifiés.

        #4236 — ``producer`` nomme le producteur de la série : sans lui les
        unités n'ont aucune provenance (le lecteur y lit « l'ouverture »),
        avec lui elles portent au moins leur origine et l'absence NOMMÉE
        d'offset. La forme de masse ne peut pas porter les passages
        (l'outil noyau garde UN paramètre, #3744) : l'absence y est donc
        nommée, jamais devinée.
        """
        state_logger.info(f"Ajout de {len(arguments)} arguments identifiés...")
        for arg_desc in arguments:
            self.add_argument(arg_desc, producer=producer)

    def add_identified_fallacies(self, fallacies: List[Dict[str, str]]) -> None:
        """Ajoute une liste de sophismes identifiés."""
        state_logger.info(f"Ajout de {len(fallacies)} sophismes identifiés...")
        for fallacy_data in fallacies:
            # #3180 — le batch ne perd pas l'auteur du geste : la paire
            # voyage sous ses propres clés anglaises (mêmes noms que
            # ``add_fallacy``), et le writer y applique la même règle —
            # seules les deux valeurs connues sont stockées, l'absence
            # reste l'absence.
            self.add_fallacy(
                fallacy_type=fallacy_data.get("nom", "Type Inconnu"),
                justification=fallacy_data.get(
                    "explication", "Justification manquante"
                ),
                family=fallacy_data.get("famille", ""),
                taxonomy_path=fallacy_data.get("taxonomy_path", ""),
                move_author=fallacy_data.get("move_author"),
                move_author_label=fallacy_data.get("move_author_label"),
            )

    def mark_task_as_answered(
        self, task_id: str, answer: str, author: str = "Unknown"
    ) -> None:
        """Marque une tâche comme terminée en lui ajoutant une réponse."""
        if task_id not in self.analysis_tasks:
            state_logger.warning(
                f"Tentative de marquer comme répondue une tâche inexistante: '{task_id}'"
            )
            return
        self.answers[task_id] = {"answer_text": answer, "author_agent": author}
        state_logger.info(f"Tâche '{task_id}' marquée comme répondue.")

    def get_last_task_id(self) -> Optional[str]:
        """Retourne l'ID de la dernière tâche non répondue."""
        defined_tasks = set(self.analysis_tasks.keys())
        answered_tasks = set(self.answers.keys())
        unanswered_tasks = list(defined_tasks - answered_tasks)
        if not unanswered_tasks:
            return None
        # On pourrait avoir une logique plus complexe, mais pour l'instant on prend la dernière créée
        return unanswered_tasks[-1]

    def designate_next_agent(self, agent_name: str) -> None:
        """Désigne l'agent qui doit parler au prochain tour."""
        self._next_agent_designated = agent_name
        state_logger.info(f"Prochain agent désigné: '{agent_name}'")
        state_logger.debug(
            f"État _next_agent_designated après désignation: '{self._next_agent_designated}'"
        )

    def add_extract(self, name: str, content: str) -> str:
        """Ajoute un extrait de texte et retourne son ID.

        #3275 — ``content`` est le texte extrait ; ``name`` reste une
        étiquette libre (ce n'est pas une position de contenu). La porte
        partagée de #3268 ne porte donc que sur ``content``.
        """
        self._refuse_field_name_as_content("add_extract", content)
        if not hasattr(self, "extracts"):
            self.extracts = []
        extract_id = self._generate_id("extract", self.extracts)
        extract = {"id": extract_id, "name": name, "content": content}
        self.extracts.append(extract)
        state_logger.info(f"Extrait ajouté: {extract_id} - '{name}'")
        state_logger.debug(f"État extracts après ajout {extract_id}: {self.extracts}")
        return extract_id

    def log_error(self, agent_name: str, message: str) -> str:
        """Enregistre une erreur et retourne son ID."""
        if not hasattr(self, "errors"):
            self.errors = []
        error_id = self._generate_id("error", self.errors)
        error = {
            "id": error_id,
            "agent_name": agent_name,
            "message": message,
            "timestamp": None,
        }
        self.errors.append(error)
        state_logger.warning(
            f"Erreur enregistrée: {error_id} - Agent: {agent_name} - '{message}'"
        )
        state_logger.debug(f"État errors après ajout {error_id}: {self.errors}")
        return error_id

    def consume_next_agent_designation(self) -> Optional[str]:
        """Récupère le nom de l'agent désigné et réinitialise la désignation."""
        agent_name = self._next_agent_designated
        self._next_agent_designated = None
        if agent_name:
            state_logger.info(f"Désignation pour '{agent_name}' consommée.")
        return agent_name

    def reset_state(self) -> None:
        """Réinitialise l'état à son état initial (vide sauf texte brut)."""
        state_logger.info(">>> Réinitialisation de l'état d'analyse...")
        initial_text = self.raw_text
        self.__init__(initial_text)  # type: ignore[misc]
        assert not self.analysis_tasks, "Reset analysis_tasks failed"
        assert not self.identified_arguments, "Reset identified_arguments failed"
        assert not self.identified_fallacies, "Reset identified_fallacies failed"
        assert not self.belief_sets, "Reset belief_sets failed"
        assert not self.query_log, "Reset query_log failed"
        assert not self.answers, "Reset answers failed"
        assert self.final_conclusion is None, "Reset final_conclusion failed"
        assert (
            self._next_agent_designated is None
        ), "Reset _next_agent_designated failed"
        # Réinitialiser les attributs extracts et errors s'ils existent
        if hasattr(self, "extracts"):
            self.extracts = []
        if hasattr(self, "errors"):
            self.errors = []
        state_logger.info("<<< Réinitialisation de l'état terminée et vérifiée.")

    def get_state_snapshot(self, summarize: bool = False) -> Dict[str, Any]:
        """Retourne un dictionnaire représentant l'état actuel (complet ou résumé)."""
        if summarize:
            # Assurer que le texte est tronqué dans le résumé
            truncated_text = (
                self.raw_text[:50] + "..." if len(self.raw_text) > 50 else self.raw_text
            )
            return {
                "raw_text": (
                    self.raw_text[:150] + "..."
                    if len(self.raw_text) > 150
                    else self.raw_text
                ),
                "raw_text_snippet": (
                    self.raw_text[:150] + "..."
                    if len(self.raw_text) > 150
                    else self.raw_text
                ),
                "task_count": len(self.analysis_tasks),
                "tasks_defined": list(self.analysis_tasks.keys()),
                "argument_count": len(self.identified_arguments),
                "fallacy_count": len(self.identified_fallacies),
                "belief_set_count": len(self.belief_sets),
                "query_log_count": len(self.query_log),
                "answer_count": len(self.answers),
                "extract_count": len(getattr(self, "extracts", [])),
                "error_count": len(getattr(self, "errors", [])),
                "tasks_answered": list(self.answers.keys()),
                "conclusion_present": self.final_conclusion is not None,
                "next_agent_designated": self._next_agent_designated,
                # CONV-C #1334: deliberation trace (count only in the summary;
                # full records via the non-summarized snapshot / direct field).
                # #1765: allow-list, via the single definition. This snapshot is
                # what ``get_current_state_snapshot`` hands the agents, so an
                # exclusion list here made the PM read its own absorbed
                # designations (#1751 markers) as conduction turns it had spent.
                "deliberation_turn_count": count_designation_turns(
                    getattr(self, "deliberation_trace", [])
                ),
            }
        else:
            return cast(Dict[str, Any], json.loads(self.to_json(indent=None)))

    def to_json(self, indent: Optional[int] = 2) -> str:
        """Sérialise l'état actuel en chaîne JSON."""
        state_dict = {
            k: v
            for k, v in self.__dict__.items()
            if not callable(v) and not k.startswith("_logger")
        }
        try:
            return json.dumps(
                state_dict, indent=indent, ensure_ascii=False, default=str
            )
        except TypeError as e:
            state_logger.error(f"Erreur de sérialisation JSON de l'état: {e}")
            safe_dict = {k: repr(v) for k, v in state_dict.items()}
            return json.dumps(
                {
                    "error": f"JSON serialization failed: {e}",
                    "safe_state_repr": safe_dict,
                },
                indent=indent,
            )

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RhetoricalAnalysisState":
        """Crée une instance d'état à partir d'un dictionnaire."""
        state = cls(data.get("raw_text", ""))
        state.analysis_tasks = data.get("analysis_tasks", {})
        state.identified_arguments = data.get("identified_arguments", {})
        state.identified_fallacies = data.get("identified_fallacies", {})
        state.belief_sets = data.get("belief_sets", {})
        state.query_log = data.get("query_log", [])
        state.answers = data.get("answers", {})
        state.extracts = data.get("extracts", [])
        state.errors = data.get("errors", [])
        state.final_conclusion = data.get("final_conclusion", None)
        if isinstance(state, UnifiedAnalysisState):
            check = data.get("speaker_party_check", {})
            state.speaker_party_check = check if isinstance(check, dict) else {}
            armed = data.get("speaker_party_check_armed", "")
            state.speaker_party_check_armed = armed if isinstance(armed, str) else ""
            cues = data.get("scene_cues", {})
            state.scene_cues = cues if isinstance(cues, dict) else {}
        state._next_agent_designated = data.get("_next_agent_designated", None)
        state_logger.debug(
            f"Instance RhetoricalAnalysisState créée depuis dict (id: {id(state)})."
        )
        return state


class UnifiedAnalysisState(RhetoricalAnalysisState):
    """Extended state encompassing all integrated student project dimensions.

    Adds fields for counter-arguments, argument quality, JTMS beliefs,
    Dung frameworks, governance decisions, debate transcripts, transcription
    segments, semantic index references, and neural fallacy scores.
    """

    def __init__(self, initial_text: str):
        super().__init__(initial_text)
        # Counter-argument generation (2.3.3)
        self.counter_arguments: List[Dict[str, Any]] = []
        # Argument quality evaluation (2.3.5)
        self.argument_quality_scores: Dict[str, Dict[str, Any]] = {}
        # JTMS belief network (1.4.1)
        self.jtms_beliefs: Dict[str, Dict[str, Any]] = {}
        # JTMS retraction cascade chains (#350)
        self.jtms_retraction_chain: List[Dict[str, Any]] = []
        # #3547 — counterfactual withdrawals: what would lose its only
        # justification if a premise were withdrawn. Measured on a COPY of the
        # network by the jtms phase; the session's own labels never moved.
        self.jtms_counterfactual_withdrawals: List[Dict[str, Any]] = []
        # #3917 — the ranks, in the phase's own list, of the fallacies the
        # JTMS phase's head applied. The state stores fallacies in a dict whose
        # order is not the phase's; a free replay reads these ranks instead of
        # the dict order (absent on every state recorded before the fix, and
        # the instrument then says its line is uncitable).
        self.jtms_applied_fallacy_indexes: List[int] = []
        # Dung abstract argumentation frameworks (abs_arg_dung)
        self.dung_frameworks: Dict[str, Dict[str, Any]] = {}
        # Governance decisions and votes (2.1.6)
        self.governance_decisions: List[Dict[str, Any]] = []
        # Debate transcripts (1.2.7)
        self.debate_transcripts: List[Dict[str, Any]] = []
        # Speech transcription segments (speech-to-text)
        self.transcription_segments: List[Dict[str, Any]] = []
        # Semantic index references (Arg_Semantic_Index)
        self.semantic_index_refs: List[Dict[str, Any]] = []
        # #3387 — the spans the document-scale retrieval answers with: offsets
        # into the analysed text, never its content. The budget selector reads
        # them as a priority hint (``select_for_budget(priority_spans=...)``).
        self.semantic_priority_spans: List[Tuple[int, int]] = []
        # #4420 — what the semantic lens did: ``ran``, or ``skipped`` with the
        # cause. The visit of row 409 refused every embedding and the phase
        # was logged a success; the state now keeps the lens's own outcome, so
        # a reader can be told that the lens was not pointed at the text.
        self.semantic_index_status: Dict[str, Any] = {}
        # Neural fallacy detection scores (2.3.2 CamemBERT)
        self.neural_fallacy_scores: List[Dict[str, Any]] = []
        self.neural_finish_reason_events: List[Dict[str, Any]] = []
        self.neural_finish_reason_counts: Dict[str, Any] = {}
        self.neural_configured_model: Optional[str] = None
        self.neural_phase_status: Optional[str] = None
        # Track A: Tweety handler results (#55-#62)
        self.ranking_results: List[Dict[str, Any]] = []
        self.aspic_results: List[Dict[str, Any]] = []
        self.belief_revision_results: List[Dict[str, Any]] = []
        self.dialogue_results: List[Dict[str, Any]] = []
        self.probabilistic_results: List[Dict[str, Any]] = []
        self.bipolar_results: List[Dict[str, Any]] = []
        # Structured-argumentation honest-absent status (FP-17 #1236). The
        # formalisms ASPIC+/ABA/SETAF/weighted/bipolar require a text→structured
        # translator (defeasible rules, assumptions+contraries, collective
        # attacks, weights, support-relations) that is NOT wired — the
        # translation-gap diagnosed in FP-4 (#1201). On real corpora they run on
        # auto-shaped synthetic input, so an empty extension list means "never
        # genuinely fed structured input", NOT "evaluated, found nothing". This
        # map records that distinction per capability so the snapshot/report can
        # surface it instead of a silent [] (#1019). Keyed by capability name.
        self.structured_arg_status: Dict[str, Dict[str, Any]] = {}
        # Logic agent analysis results (#71 formal verification)
        self.fol_analysis_results: List[Dict[str, Any]] = []
        self.fol_signature: List[str] = []  # Pre-declared sorts/types (#348)
        self.propositional_analysis_results: List[Dict[str, Any]] = []
        self.modal_analysis_results: List[Dict[str, Any]] = []
        self.formal_synthesis_reports: List[Dict[str, Any]] = []
        # NL-to-formal-logic translations (#173)
        self.nl_to_logic_translations: List[Dict[str, Any]] = []
        # ATMS multi-context analysis (#349)
        self.atms_contexts: List[Dict[str, Any]] = []
        # Workflow execution results
        self.workflow_results: Dict[str, Any] = {}
        # Narrative synthesis (#351)
        self.narrative_synthesis: str = ""
        # Restitution Acte II — dialectical narrative by argumentative movement
        # (Epic #1134 / R3 #1137). LLM-conducted, woven per spec §4. Consumed by
        # the R6 renderer to populate RestitutionActs.act2_narrative. Empty until
        # the act2_narrative phase runs; the renderer reports the gap honestly.
        self.act2_narrative: str = ""
        # Restitution Acte I — mise en situation (framing): genre, enjeux,
        # spectre attendu (derived from taxonomy common_contexts), game-theoretic
        # read. Epic #1134 / R2 #1136. LLM-conducted, produced BEFORE the
        # microscope (the only act that may anticipate, spec §1.1). Consumed by
        # the R6 renderer to populate RestitutionActs.act1_framing. Empty until
        # the act1_framing phase runs; the renderer reports the gap honestly.
        self.act1_framing: str = ""
        # Restitution Acte III — actionable conclusion: gated verdict + balanced
        # appréciations + que-faire (contrer / points faibles à viser / what-next
        # game-theoretic). Epic #1134 / R4 #1138. LLM-conducted, gated on G1–G4
        # (#1008 §3) + the verdict band (coverage-adapted from #1008 §2).
        # Consumed by the R6 renderer to populate RestitutionActs.act3_conclusion.
        # Empty until the act3_conclusion phase runs; the renderer reports the gap
        # honestly.
        self.act3_conclusion: str = ""
        # #1914 — the interpretive question Acte I closes on (extracted from
        # the narrative's marker line). Written by the act1 lanes, READ by
        # build_act3_evidence so the conclusion's response beat answers the
        # question the framing actually posed. Empty when Acte I posed none
        # (no LLM / no marker line) — honest absence, never fabricated.
        self.interpretive_question: str = ""
        # #3432 (ask 3) — the points Acte I ANNOUNCED as needing to be settled
        # (its ``POINT À TRANCHER :`` marker lines, extracted by the act). The
        # interpretive question is one carrier; a framing can announce others
        # in its prose (the panel's `5075cd82` announced a false dilemma as a
        # point to test), and before this field they reached no later act — so
        # an announced check stayed open in silence. Written by the act1 lanes
        # on both orchestration paths, READ by ``build_act3_evidence``, which
        # must either report a verdict on each point or say it was not reached.
        # Empty = the framing announced none (honest absence, never fabricated).
        self.announced_checks: List[str] = []
        # #1608 — per-act degradation motifs (the *why* an act ran degraded:
        # readability-gate band, virtuous-mode shift, etc.). The acts return
        # ``degraded`` as a dict of motifs (``ActNResult.degraded``); the act
        # invokers surface it as ``output["degraded_reasons"]`` and the act
        # state writers persist it here, keyed by capability. Surfacing the
        # motifs in the state (rather than letting them die in the return
        # value) lets the renderer attribute a degraded act to its true cause
        # — fail-loud, not fail-hard (#1019). Anti-pendule: only populated
        # when an act genuinely recorded motifs; an act that succeeded stays
        # empty (never marked degraded by default).
        self.restitution_acts_degraded: Dict[str, Dict[str, str]] = {}
        # PP #715: source-level metadata for qualitative synthesis
        self.source_metadata: Dict[str, str] = {}
        # #2850 slice A — ce que chaque phase sélectrice a réellement couvert
        # de la population : {phase: {"k": int, "N": int, "bands_covered": int,
        # "bands_total": int}}. Écrit par record_analysis_coverage au moment de
        # la sélection, rendu UNE fois dans les Actes. Les unités sans offset
        # (absence nommée) comptent dans k/N mais jamais dans bands_covered —
        # la phrase rendue ne leur prête pas de position.
        self.analysis_coverage: Dict[str, Dict[str, Any]] = {}
        # Epic #1258 / Track 1 #1259 — déanonymisation du pipeline de travail.
        # True (default for CLI/local) = the working state carries REAL source
        # metadata (speaker, arena, stakes); prompt builders DROP the opaque-ID
        # directives so the readable restitution names the real speaker/arena.
        # False restores the opaque-ID discipline verbatim (the git/dashboard/API
        # export paths run opaque; the export BOUNDARY guard is Track 3
        # sanitize_state, NOT this flag). Threaded via state because the build_*
        # prompt builders cannot see ``context`` (#1259).
        self.deanonymized: bool = True
        # #3377 — the run-time phase skip switch (the ablation arms). The
        # names of the phases THIS run left out of the workflow: the personas
        # for this issue's arm (``historian,strategist``), ``aspic_analysis``
        # for #1649's paired run. Recorded on the state so a reader — and the
        # judges' tracer — can tell an ablation arm from a full run: a run
        # whose state does not say it was one is a full run. Empty = no phase
        # was skipped (the default).
        self.phases_left_out: List[str] = []
        # #3511 (2n) — the rests-on arm THIS run ran (the paired draw of
        # #3595's selector variant). Resolved once at pipeline setup
        # (``_resolve_rests_on``, unified_pipeline) and recorded here so a
        # reader — and the judges' tracer — can tell the arms apart: a run
        # whose state does not say the variant ran, ran the control. The
        # selection seam reads this flag, never the environment mid-phase
        # (PR #3621 review).
        self.rests_on_armed: bool = False
        # #4066 — the wide-net occurrence arm THIS run ran: ``per_quote`` when
        # the arm ran, ``""`` otherwise (the arm flags' empty default, #3511
        # and #3903). Pipeline setup writes it
        # (``_resolve_widenet_occurrences``); an empty value fills no state
        # census and no construction baseline, so a control run's snapshot
        # keeps every byte it had before the arm existed.
        self.widenet_occurrences_armed: str = ""
        # #4093 — the arm this run was SET to for its whole-text units:
        # ``blocks``, or ``""`` for the control. Same contract as the line above.
        self.unit_cut_armed: str = ""
        # #3903 — the arm of the formal lenses' shared priority set THIS run
        # ran (the units the speaker's own sophismes target). Resolved once
        # at pipeline setup (``_resolve_formal_priority``, unified_pipeline)
        # and recorded here: a state that names no arm ran today's
        # selection. The three formal selection sites read this field, never
        # the environment mid-phase.
        self.formal_priority_armed: str = ""
        # #4079 — the arm that hands Acts II and III the central claims stated
        # by the speaker's flagged passages. Resolved once at pipeline setup
        # and read here by the act evidence builders, never from the environment.
        # ``""`` is the control, as for the arms above.
        self.carrying_fallacies_armed: str = ""
        # #4081 — the budgeted sites' central-claims priority THIS run ran
        # (``""`` = today's stratified selection, byte-identical). Resolved
        # once at pipeline setup (``_resolve_budget_priority``,
        # unified_pipeline) and recorded here so a reader — and the live act
        # replay — can tell the arms apart. The selection seam reads this
        # field, never the environment mid-phase; setup refuses a run that
        # also arms ``formal_priority_armed``.
        self.budget_priority_armed: str = ""
        # #3748 — the arm that confronts the personas' blind spots with the
        # whole document before Act III prints them. Resolved once at pipeline
        # setup (``_resolve_blind_spot_check``); ``""`` is the control.
        self.blind_spot_check_armed: str = ""
        # #3748 — what that check found: ``status`` per persona and one entry
        # per thing a persona said was left out. Written by Act III's invoker
        # when the arm runs, read by ``blind_spots_for_act``; empty otherwise.
        self.blind_spot_checks: Dict[str, Any] = {}
        # #3556 — optional speaker/party check, resolved at pipeline setup.
        self.speaker_party_check_armed: str = ""
        self.speaker_party_check: Dict[str, Any] = {}
        # #4031 — located scene-cue examples are private source text.
        self.scene_cues: Dict[str, Any] = {}
        # #4138 — the arm that runs that pass. Resolved once at pipeline setup
        # (``_resolve_read_first``); ``""`` is the control.
        self.read_first_armed: str = ""
        # #4176 — whether this run asks if the document replies to its best
        # objections, resolved at pipeline setup; ``""`` is the control.
        self.document_reply_armed: str = ""
        # #4176 — whether this run asks whom each counter-argument is aimed at,
        # so the ones not aimed at the speaker are not printed; ``""`` is the
        # control.
        self.objection_aim_armed: str = ""
        # #4090 — the arm that checks what an act places at the opening of the
        # document. Resolved once at pipeline setup
        # (``_resolve_opening_check``); ``""`` is the control.
        self.opening_check_armed: str = ""
        # #4090 — what that check found: counts per act, and each sentence asked
        # about with its place. Written by the three act invokers when the arm
        # runs; empty otherwise.
        self.opening_checks: Dict[str, Any] = {}
        # #4203 (item 329) — the card's reading, when the run read one. The
        # attribute is declared, not created: a run that read no card keeps
        # the state's shape exactly as it was, and the judged text (built from
        # the state alone) finds the card here.
        self.argument_map_reading: Dict[str, Any]
        # PL 2-pass pipeline: shared atom inventory (#547)
        self.atomic_propositions: Dict[str, List[str]] = {}
        # FOL 2-pass pipeline: shared signature per source (#544)
        self.fol_shared_signature: Dict[str, Dict[str, Any]] = {}
        # Track TT #723: stakes & stakeholders extraction
        self.stakes_and_stakeholders: Dict[str, Any] = {
            "stakes": [],
            "stakeholders": [],
            "rhetorical_register": "",
            "discursive_arena": "",
        }
        # #3377 (Epic #3374) — the historian persona's read: what was at
        # stake THEN, and for whom (#4442: no date, place or name that the
        # document does not give, except ``setting``, a country and a decade
        # or a century, written only when the model gave one). MODEL
        # KNOWLEDGE, never the document's content: every item carries
        # ``basis="model_knowledge"``
        # and the restitution renders the label. Written by the
        # ``historical_context`` phase; read by the NL→KB translators. Empty
        # defaults are honest absence (no LLM, or nothing to say) — a persona
        # that invents a situation is the defect this field exists to prevent.
        self.historical_context: Dict[str, Any] = {
            "situation": "",
            "items": [],
            "status": "no_llm",
            "basis": "model_knowledge",
        }
        # #3377 — the strategist persona's read: players, options, preference
        # profile, and the manipulability the governance engine COMPUTES from
        # it (``game``: winner, single-player pivots, two-player coalitions).
        # Model knowledge for the configuration, ours for the computation —
        # ``game`` carries its own ``engine`` provenance so a reader can tell
        # a computed verdict from a stated one. Consumed by ``act1_framing``,
        # which no longer produces a game-theoretic read of its own.
        self.strategic_read: Dict[str, Any] = {
            "players": [],
            "options": [],
            "preferences": {},
            "reading": "",
            "game": {},
            "status": "no_llm",
            "basis": "model_knowledge",
        }
        # #3395 — the FIRST READING: one whole-document read before the lenses,
        # writing the moves the text itself makes (kind, one-line reading,
        # verbatim quote, offset), labelled ``first_reading`` — never a verdict.
        # Two consumers: the per-argument unit selection prefers the units that
        # overlap a move (``defining_move_spans``), and the writers receive the
        # moves or are told the reading is missing (``first_reading_note``).
        # Distinct from ``historical_context`` (#3377), which carries what the
        # MODEL knows; this carries what the TEXT does. Empty defaults are
        # honest absence (no LLM, or a document with no defining move).
        self.defining_moves: Dict[str, Any] = {
            "moves": [],
            "dropped_quotes": 0,
            "status": "no_llm",
            "error": "",
            "read_scope": {},
            "basis": "first_reading",
        }
        # #3432 (ask 6b) — the cross-passage consistency check: the thesis's
        # own passages (defining_moves slots) translated into a propositional
        # theory, decided by the wired reasoner. ``status`` is tri-state:
        # ``inconsistent`` = the solver implicated two positioned passages
        # (``findings`` carries both quotes and offsets), ``checked`` = every
        # candidate pair decided and none contradicts (the note says NOTHING
        # to the writer, #4062), ``undecided``/``unreachable`` = the named
        # absence (#1941), never a fabricated verdict. Consumed by the
        # Act II/III evidence builders, which render the pair or the absence.
        self.cross_passage_consistency: Dict[str, Any] = {
            "status": "unreachable",
            "reason": "",
            "checked": 0,
            "dropped_formulas": 0,
            "unquoted_slots": [],
            "pairs_decided": 0,
            "findings": [],
            "basis": "cross_passage_consistency",
        }
        # #3492 — the coverage reviewer: after the deep phases, ONE
        # whole-document pass (the first reading's own window) names at most
        # three supports or qualifiers of the thesis whose OWN question's lens
        # did not read them — ``examined_by_class`` is decided per class
        # (``COVERAGE_KEYS_BY_CLASS``), never as the union of every phase.
        # Each named passage carries a quote verified against ``raw_text``, its
        # DOCUMENT offset, the lens its class points at, and what that lens
        # answered — ``lens_not_wired`` is a named absence, never a verdict
        # nothing computed (#1019). ``ok`` with no item is the byte-identity
        # control: the reviewer read the document and named nothing.
        self.coverage_review: Dict[str, Any] = {
            "status": "no_llm",
            "items": [],
            "examined": 0,
            "examined_by_class": {},
            "document_chars": 0,
            "dropped": {},
            "reason": "",
            "basis": "coverage_review",
        }
        # #4138 — the passages a reader is warned about first, printed before
        # Act I. ``off`` is the default arm; ``ok`` with no item says that the
        # pass ran and named nothing.
        self.read_first: Dict[str, Any] = {
            "status": "off",
            "items": [],
            "dropped": {},
            "document_chars": 0,
            "reason": "",
            "basis": "read_first",
        }
        # Track UU #724: specialist commentary + analysis trace
        self.analysis_trace: List[Dict[str, Any]] = (
            []
        )  # AI Shield results — adversarial protection (#841)
        self.ai_shield_results: List[Dict[str, Any]] = []
        # Local LLM results — offline LLM analysis (#834)
        self.local_llm_results: List[Dict[str, Any]] = []
        # RA-4 #1049: Strategic NL journaling bridge
        self.strategic_objectives: List[Dict[str, Any]] = []
        self.strategic_decisions_log: List[Dict[str, Any]] = []
        # CONV-C #1334: deliberation trace of the conversational PM. Each
        # DesignationRecord (agent designated + motivation + trigger + state
        # fingerprint before/after + delta) is the shared material of (1) the
        # CONV-A/C metrics (non-round-robin conduction), (2) the #708 anti-
        # runaway audit, (3) CONV-D Act II. Appended by record_designation();
        # the PM writes a record BEFORE designating (fingerprint_before), and
        # the conversational _run_phase backfills fingerprint_after/delta when
        # the designated agent returns. Stored as plain dicts (via asdict) so
        # the trace serializes with the rest of __dict__ (to_json); the
        # DesignationRecord dataclass is the typed constructor. One spine, no
        # second state object.
        self.deliberation_trace: List[Dict[str, Any]] = []

    def record_analysis_coverage(
        self,
        phase: str,
        k: int,
        n_total: int,
        bands_covered: int,
        bands_total: int,
        span: Optional[Tuple[float, float]] = None,
        largest_uncovered_stretch: Optional[float] = None,
        unit_ids: Optional[List[str]] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> None:
        """#2850 slice A — enregistre la couverture d'une phase sélectrice.

        Un chiffre par phase qui sélectionne ; le rendu des Actes l'agrège
        en une phrase. Écraser la clé d'une phase = garder la DERNIÈRE
        sélection (une phase qui re-sélectionne remplace sa propre mesure).

        ``span`` (review #2887) : fraction (début, fin) du TEXTE couverte par
        les unités sélectionnées portant un offset — c'est lui qui rend une
        sélection confinée à la tête DITE confinée à la tête : des bandes
        sur les positions du texte peuvent saturer sur une étendue mince,
        le span ne peut pas. ``None`` = aucune unité sélectionnée ancrée (ou
        sélection sans longueur de texte) — la phrase rendue ne prête alors
        aucune étendue.

        ``largest_uncovered_stretch`` (#2896 a) : la plus grande fraction du
        texte qu'AUCUNE unité sélectionnée ne couvre (bords compris) — le
        chiffre qui peut ÉCHOUER : « 3/3 bandes » est resté vrai sur le run
        payé pendant qu'une lacune de 0,41 tenait 15 unités localisées.
        ``None`` = pas d'ancrés (ou pas de longueur de texte).

        ``unit_ids`` (#2966) : les ids des unités que la phase a RÉELLEMENT
        soumises. ``k``/``N`` disent combien, jamais lesquelles — sans les ids,
        aucun lecteur ne peut distinguer « examinée, propre » de « jamais
        examinée », et Acte II rendait la confusion comme un verdict (84/94
        unités « qui tiennent » alors que le détecteur en avait vu 10). Ids
        opaques (``arg_N``), déjà dans le state, aucune donnée de corpus.
        ``None`` = non enregistré (appelant d'avant #2966, ou phase sans
        sélection) : le lecteur dégrade en « ensemble examiné non enregistré »,
        jamais en « tient ».
        """
        entry: Dict[str, Any] = {
            "k": int(k),
            "N": int(n_total),
            "bands_covered": int(bands_covered),
            "bands_total": int(bands_total),
        }
        if unit_ids is not None:
            entry["unit_ids"] = [str(u) for u in unit_ids]
        if span is not None:
            entry["span_start"] = float(span[0])
            entry["span_end"] = float(span[1])
        if largest_uncovered_stretch is not None:
            entry["largest_uncovered_stretch"] = float(largest_uncovered_stretch)
        if extra_fields:
            # #3326 — additive surface for a caller that GROWS an existing
            # record (the winner-targeted reading extends
            # ``fallacy_per_argument``): the reason a unit was added, in a
            # closed vocabulary. The base fields stay the single writer's
            # (this method); extra fields never override them.
            entry.update(extra_fields)
        self.analysis_coverage[phase] = entry

    def record_anchor_census(self) -> None:
        """#2973 — le recensement des unités sans offset, DANS le run.

        Sur le run payé du 06/10, 33 unités sur 94 étaient ``offset: None``
        et personne ne l'a su avant l'analyse des traces : chaque entrée de
        provenance portait son absence, mais aucune vue d'ensemble n'existait.
        Le recensement agrège la table de provenance par producteur et
        l'écrit dans l'enregistrement de couverture (clé ``anchor_census``)
        — k = unités ancrées, N = unités totales, plus le détail par
        producteur et les ids non ancrés. Une phase qui n'a pas de bandes
        (celle-ci) écrit ``bands_total: 0`` : le rendu ne lui prête pas de
        tiers de texte.
        """
        total = len(self.argument_provenance)
        anchored = sum(
            1 for p in self.argument_provenance.values() if p.get("offset") is not None
        )
        by_producer: Dict[str, int] = {}
        unanchored_ids: List[str] = []
        for arg_id, p in sorted(self.argument_provenance.items()):
            if p.get("offset") is None:
                producer = str(p.get("producer", "inconnu"))
                by_producer[producer] = by_producer.get(producer, 0) + 1
                unanchored_ids.append(arg_id)
        self.analysis_coverage["anchor_census"] = {
            "k": anchored,
            "N": total,
            "bands_covered": 0,
            "bands_total": 0,
            "unanchored_by_producer": by_producer,
            "unanchored_ids": unanchored_ids,
        }
        state_logger.info(
            f"[anchor_census] {anchored}/{total} unités ancrées ; "
            f"sans offset : {dict(by_producer) if by_producer else 'aucune'}"
        )

    def record_designation(
        self,
        agent: str,
        motivation: str,
        trigger: str,
        turn: Optional[int] = None,
    ) -> int:
        """Append a motivated PM designation record to the deliberation trace.

        CONV-C #1334. The PM calls this (via the StateManagerPlugin
        ``record_designation`` kernel function) BEFORE ``designate_next_agent``:
        it captures the *why* of the designation and a fingerprint of the state
        at the moment of the decision. ``fingerprint_after`` / ``delta_summary``
        are backfilled by the conversational ``_run_phase`` when the designated
        agent returns.

        Args:
            agent: Exact name of the designated agent (e.g. "FormalAgent").
            motivation: 1-2 sentences on WHY now (obligatory; the central
                CONV-C requirement — designations must be motivated, not
                round-robin).
            trigger: "initial" | "deepening" | "synergy" | "convergence".
            turn: Pipeline-global turn index. Auto-derived (len(trace)+1) when
                None, so the PM does not have to track it.

        Returns:
            The 1-based turn index assigned to this record (for log/audit).
        """
        if turn is None:
            turn = len(self.deliberation_trace) + 1
        record = DesignationRecord(
            designated_agent=agent,
            motivation=motivation,
            trigger=trigger,
            turn=turn,
            state_fingerprint_before=self._designation_fingerprint(),
        )
        self.deliberation_trace.append(asdict(record))
        state_logger.info(
            f"[CONV-C] Désignation tracée tour {turn}: '{agent}' "
            f"(trigger={trigger}) — {motivation[:80]}"
        )
        return turn

    def _designation_fingerprint(self) -> Dict[str, Any]:
        """Compact state fingerprint at a designation moment (for the trace).

        Lightweight counts only — enough for the metrics (growth / coverage)
        and the #708 audit, without the full snapshot payload.
        """
        return {
            "argument_count": len(self.identified_arguments),
            "fallacy_count": len(self.identified_fallacies),
            "belief_set_count": len(self.belief_sets),
            "counter_argument_count": len(getattr(self, "counter_arguments", [])),
            "jtms_belief_count": len(getattr(self, "jtms_beliefs", {})),
            "conclusion_present": self.final_conclusion is not None,
        }

    def backfill_last_designation_for(self, agent: str) -> bool:
        """Close the most recent open DesignationRecord when its agent returns.

        CONV-C #1334 phase 3 (design doc §7.3). The conversational ``_run_phase``
        calls this after each turn with the name of the agent that just spoke.
        The record is closed **only** when ``agent`` matches the record's
        ``designated_agent`` — i.e. the designated specialist has actually
        returned (not the PM speaking its own freshly-opened record, nor a
        round-robin interloper). ``fingerprint_after`` reuses
        :meth:`_designation_fingerprint` so before/after are directly comparable,
        making the "conditioned on intermediate results" judgement inspectable
        without a new measurement path.

        Returns:
            True if a record was closed, False otherwise (no open record, or the
            open record is for a different agent and is left open).
        """
        for record in reversed(self.deliberation_trace):
            if record.get("record_type") is not None:
                # #1751: skip ANY marker, not just ``cap_breach``. A genuine
                # DesignationRecord carries no ``record_type`` at all (asdict of
                # the dataclass), so testing for a marker positively keeps this
                # loop correct for every marker type added later. The previous
                # ``== "cap_breach"`` exclusion list would have let a
                # ``designation_unresolved`` marker — which has no
                # ``designated_agent`` — match the "open record" branch and
                # block the backfill of the real record underneath it.
                continue
            if record.get("state_fingerprint_after") is None:
                if record.get("designated_agent") != agent:
                    return False  # open record exists, but for another agent
                fp_after = self._designation_fingerprint()
                record["state_fingerprint_after"] = fp_after
                record["delta_summary"] = self._designation_delta_summary(
                    record.get("state_fingerprint_before") or {}, fp_after
                )
                return True
        return False

    @staticmethod
    def _designation_delta_summary(
        before: Dict[str, Any], after: Dict[str, Any]
    ) -> str:
        """One-line human-readable delta between two designation fingerprints."""
        parts: List[str] = []
        for key in (
            "argument_count",
            "fallacy_count",
            "belief_set_count",
            "counter_argument_count",
            "jtms_belief_count",
        ):
            delta = int(after.get(key, 0)) - int(before.get(key, 0))
            if delta:
                sign = "+" if delta > 0 else ""
                parts.append(f"{key.removesuffix('_count')}{sign}{delta}")
        if after.get("conclusion_present") and not before.get("conclusion_present"):
            parts.append("conclusion_set")
        return ", ".join(parts) if parts else "no_growth"

    def record_cap_breach(self, cap_kind: str, turn: int, detail: str = "") -> None:
        """Append a CapBreachRecord to the deliberation trace (§6 fail-loud).

        CONV-C #1334. When a pipeline-global or per-phase turn cap is hit, the
        breach is recorded as a structured entry — not a silent truncation — so
        the #708 anti-runaway audit and CONV-D can see the run ended on a cap,
        not on convergence. Marked ``record_type="cap_breach"`` to distinguish
        from a DesignationRecord (and excluded from the designation count).
        """
        self.deliberation_trace.append(
            {
                "record_type": "cap_breach",
                "cap_kind": cap_kind,
                "turn": turn,
                "detail": detail,
                "state_fingerprint_before": self._designation_fingerprint(),
            }
        )
        state_logger.warning(
            "[CONV-C] Cap dur atteint tour %s (%s): %s",
            turn,
            cap_kind,
            detail,
        )

    def record_designation_unresolved(
        self,
        requested_agent: str,
        present_agents: List[str],
        turn: Optional[int] = None,
        selection_path: str = "",
    ) -> None:
        """Record a PM designation that named an agent absent from the room.

        #1751. The conversational ``AgentGroupChat`` is built **per phase** with
        the 3-4 agents of ``phase_cfg["agents"]``, while the PM is prompted with
        a map of 8 and told no sequence is imposed. Designating an agent outside
        its phase used to log an ERROR and fall through to the default agent —
        which, the PM being first in every casting, is the PM itself. The turn
        that followed was indistinguishable from an honoured one.

        The weaker reading — "the DesignationRecord stays open, so the trace
        already says it" — does not hold: an open record is *equally* the
        signature of an agent that has not spoken **yet** and of a run cut by a
        cap. This marker is what separates the three.

        Fail-loud without fail-fast (``feedback_no_fallback_fail_loud``): the
        selection still returns someone, so one hallucinated agent name cannot
        abort a run — but it can no longer pass for steering that happened.

        Args:
            requested_agent: Exact name the PM asked for.
            present_agents: Roster actually in the room. This is the material a
                re-prompt hands back to the PM, and what tells a reader "wrong
                room" rather than "typo".
            turn: Pipeline-global turn index (auto: len(trace)+1).
            selection_path: Which selector absorbed it ("delegating",
                "balanced", "round_robin") — the three share the shape, not the
                fallback, so the corrective action differs.
        """
        if turn is None:
            turn = len(self.deliberation_trace) + 1
        self.deliberation_trace.append(
            {
                "record_type": "designation_unresolved",
                "requested_agent": requested_agent,
                "present_agents": list(present_agents),
                "turn": turn,
                "selection_path": selection_path,
                "state_fingerprint_before": self._designation_fingerprint(),
            }
        )
        state_logger.warning(
            "[#1751] Désignation non résolue tour %s: '%s' absent de la salle "
            "%s (sélecteur=%s) — le tour qui suit n'est PAS une désignation "
            "honorée.",
            turn,
            requested_agent,
            list(present_agents),
            selection_path or "?",
        )

    def set_source_metadata(self, metadata: Dict[str, str]) -> None:
        """Populate source-level metadata (Epic #1258 / Track 1 #1259).

        Replaces the in-memory ``source_metadata`` map with the supplied dict
        (real speaker/arena/epoch for CLI/local runs). This is the working-state
        metadata consumed by the qualitative synthesis + restitution prompts;
        the export boundary (git/dashboard/API) is sanitized separately by
        Track 3 ``sanitize_state``. No ``raw_text``/``full_text`` is stored —
        only short metadata fields (privacy HARD).
        """
        if not isinstance(metadata, dict):
            state_logger.warning(
                "set_source_metadata ignored non-dict: %r", type(metadata)
            )
            return
        # Defensive: never accept raw_text/full_text keys (privacy HARD).
        _FORBIDDEN = {"raw_text", "full_text", "full_text_segment", "raw_text_snippet"}
        cleaned = {k: v for k, v in metadata.items() if k not in _FORBIDDEN}
        self.source_metadata = cleaned

    # #2295 — Walton-Krabbe move vocabulary for anchored trace entries.
    # Closed set: an out-of-vocabulary move is a caller bug and fails loud
    # (never silently degraded to an entry without the move, #1019).
    TRACE_MOVE_VOCABULARY = ("assert", "concede", "retract", "challenge", "withdraw")

    def add_trace_entry(
        self,
        phase: str,
        agent: str,
        reacts_to: List[str],
        summary: str,
        anchor: Optional[Dict[str, int]] = None,
        move: Optional[str] = None,
    ) -> None:
        """Record a specialist commentary entry (Track UU #724).

        #2295 — optional ``anchor``/``move`` carry the argumentative sequence:
        ``anchor`` is ``{"offset": int, "length": int}`` in the source text
        (same shape spirit as the #1737 reading-window primitive; the entry
        speaks FROM a measured span, never a fabricated offset 0), and
        ``move`` is one of ``TRACE_MOVE_VOCABULARY``. Both absent on legacy
        entries — the 17 existing writers are untouched.
        """
        summary = summary[:280]
        import time as _time

        if move is not None and move not in self.TRACE_MOVE_VOCABULARY:
            raise ValueError(
                f"add_trace_entry: move '{move}' hors vocabulaire fermé "
                f"{self.TRACE_MOVE_VOCABULARY} (#2295)"
            )
        if anchor is not None:
            if (
                not isinstance(anchor, dict)
                or not isinstance(anchor.get("offset"), int)
                or not isinstance(anchor.get("length"), int)
                or anchor["offset"] < 0
                # #2315 rebase: a zero-length anchor designates nothing —
                # the span must be non-empty (main accepted >= 0).
                or anchor["length"] <= 0
                or isinstance(anchor.get("offset"), bool)
                or isinstance(anchor.get("length"), bool)
            ):
                raise ValueError(
                    f"add_trace_entry: anchor invalide {anchor!r} — attendu "
                    "{'offset': int >= 0, 'length': int > 0} (#2295)"
                )
        # Dict[str, Any]: the entry mixes str leaves, a List[str] (reacts_to)
        # and the optional int dict (anchor) — the trace container is already
        # List[Dict[str, Any]] (line 611).
        entry: Dict[str, Any] = {
            "phase": phase,
            "agent": agent,
            "reacts_to": reacts_to,
            "summary": summary,
            "timestamp": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
        }
        if anchor is not None:
            entry["anchor"] = {"offset": anchor["offset"], "length": anchor["length"]}
        if move is not None:
            entry["move"] = move
        self.analysis_trace.append(entry)
        state_logger.info(
            f"Trace: [{agent}] ({phase}, reacts_to={reacts_to}) → {summary[:60]}..."
        )

    def add_counter_argument(
        self,
        original_arg: str,
        counter_content: str,
        strategy: str,
        score: Optional[float],
        target_arg_id: Optional[str] = None,
        validation: Optional[Dict[str, Any]] = None,
        target_unresolved_reason: Optional[str] = None,
        attacked_component: Optional[str] = None,
        source_fallacy_id: Optional[str] = None,
        document_reply: Optional[Dict[str, Any]] = None,
        objection_aim: Optional[str] = None,
        outside_fact: Optional[str] = None,
    ) -> str:
        """Add a counter-argument result.

        G6 (#1180): ``validation`` carries the populated ``ValidationResult``
        verdict (is_valid_attack / original_survives / counter_succeeds /
        logical_consistency / formal_representation). Stored only when
        non-empty (honest — never fabricated). Its reader is the ASPIC+ undercut
        gate; the records the acts of the report are given carry none of it
        since #4279 (the verdict is computed by the same evaluator as the
        mark).

        #2968: ``target_unresolved_reason`` records WHY a counter carries no
        ``target_arg_id`` (the echoed target matched no offered id) — an
        unlinked counter is a measured fact, not a silent one. Stored only
        when non-empty, same honest-absence rule.

        #1649: ``attacked_component`` carries WHICH part of the target the
        counter attacks (premise / inference / conclusion) — the ASPIC
        consumer reads it to emit one undercut rule for an ``inference``
        counter. Stored only when non-empty, same honest-absence rule.

        #4279: ``score`` is the evaluator's mark, given with the passage the
        objection answers. ``None`` when the evaluator gave none — the key
        designated no passage. It is stored as ``None`` and never replaced.

        #4288: ``outside_fact`` is the fact the objection says it relies on,
        outside the text it answers. ``None`` when nothing was said (the key
        is then absent), an empty string when the objection says it relies on
        none. The two are never read as one another.

        #3275 — ``counter_content`` est un fragment du texte : un nom de champ
        de l'état y est refusé par la porte partagée de #3268. ``original_arg``
        est laissé hors porte, faute de mesure : aucun littéral du recensement
        (#3275 : 25 littéraux) ne s'y écho, et l'élargir sans preuve serait la
        porte au-delà de ce qu'elle sait.
        """
        self._refuse_field_name_as_content("add_counter_argument", counter_content)
        ca_id = self._generate_id("ca", self.counter_arguments)
        entry: Dict[str, Any] = {
            "id": ca_id,
            "original_argument": original_arg,
            "counter_content": counter_content,
            "strategy": strategy,
            "score": score,
        }
        if target_arg_id:
            entry["target_arg_id"] = target_arg_id
        if validation:
            entry["validation"] = validation
        if target_unresolved_reason:
            entry["target_unresolved_reason"] = target_unresolved_reason
        if attacked_component:
            entry["attacked_component"] = attacked_component
        if source_fallacy_id:
            entry["source_fallacy_id"] = source_fallacy_id
        # #4176 — ``document_reply`` and its ``document_reply_*`` keys, present
        # only on the objections that were asked about.
        if document_reply:
            entry.update(document_reply)
        # #4176 — whom the objection is aimed at, only when it was asked.
        if objection_aim:
            entry["objection_aim"] = objection_aim
        # #4288 — the fact the objection says it relies on, outside the text it
        # answers. Stored as given: an empty string says the objection relies
        # on none, and the key's absence says nothing was said — the two are
        # never read as one another.
        if outside_fact is not None:
            entry["outside_fact"] = outside_fact
        self.counter_arguments.append(entry)
        state_logger.info(f"Counter-argument added: {ca_id} (strategy: {strategy})")
        return ca_id

    def add_quality_score(
        self,
        arg_id: str,
        scores: Dict[str, float],
        overall: float,
        llm_assessment: Optional[str] = None,
        resolved_arg_id: Optional[str] = None,
        fallacy_penalty: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Add quality evaluation scores for an argument.

        Args:
            arg_id: Argument identifier (from LLM or pipeline).
            scores: Per-virtue scores dict.
            overall: Sum of the per-virtue [0, 1] scores over the EVALUATED
                virtues (#1942) — not a 0-1 average and not a note sur 10;
                readers normalize by dividing by ``len(scores)``. When the
                #289 penalty applied, this is the FALLACY-ADJUSTED sum.
            llm_assessment: Optional LLM-generated qualitative narrative (#290).
            resolved_arg_id: If provided, store under this canonical arg_id instead.
            fallacy_penalty: The evaluator's #289 record (``applied``,
                ``fallacies``, ``penalty_factor``, ``original_score``). Stored
                next to ``overall`` only when applied (#3133): the state then
                holds both judgements, and a convergence that counts
                "qualite faible" beside "sophisme" can read the unpenalised
                score instead of counting the same fallacy twice.
        """
        store_id = resolved_arg_id if resolved_arg_id else arg_id
        entry: Dict[str, Any] = {
            "scores": scores,
            "overall": overall,
        }
        if llm_assessment:
            entry["llm_assessment"] = llm_assessment
        if isinstance(fallacy_penalty, dict) and fallacy_penalty.get("applied"):
            entry["fallacy_penalty"] = fallacy_penalty
        self.argument_quality_scores[store_id] = entry
        state_logger.info(f"Quality score added for {store_id}: {overall:.2f}")

    def add_jtms_belief(
        self, name: str, valid: Optional[bool], justifications: List[str]
    ) -> str:
        """Add a JTMS belief to the network."""
        belief_id = self._generate_id("jtms", self.jtms_beliefs)
        self.jtms_beliefs[belief_id] = {
            "name": name,
            "valid": valid,
            "justifications": justifications,
        }
        state_logger.info(f"JTMS belief added: {belief_id} ({name}, valid={valid})")
        return belief_id

    def add_dung_framework(
        self,
        name: str,
        arguments: List[str],
        attacks: List[List[str]],
        extensions: Optional[Dict[str, List[str]]] = None,
        argument_labels: Optional[Dict[str, str]] = None,
        argument_ids_absent_reason: Optional[str] = None,
        population_total: Optional[int] = None,
        dropped_unresolved: Optional[int] = None,
        dung_counts: Optional[Dict[str, Any]] = None,
        weighted_counts: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Add a Dung argumentation framework.

        #3008 — ``arguments`` are the frame's NODES: unit ids (``arg_N``) on
        a pipeline run. The argument's TEXT travels in ``argument_labels``
        (``{node: label}``), a display label — never the identity: every
        reader keyed by "opaque arg_id" (``native_dung.rejected_by_arg``)
        reads the node. ``argument_ids_absent_reason`` names the honest case
        where no population minted ids and the nodes carry no unit identity.
        #3014 body item 2: ``population_total`` is the population size the
        frame was built from BEFORE its 40-node budget cap (the frame can
        hold 40 of 94 units), and ``dropped_unresolved`` the count of caller
        names the label→id join could not resolve — both counters travel on
        the entry so a reader names the reduction instead of letting the cap
        bite silently. Optional fields are stored only when set (honest
        absence).
        """
        df_id = self._generate_id("dung", self.dung_frameworks)
        entry: Dict[str, Any] = {
            "name": name,
            "arguments": arguments,
            "attacks": attacks,
            "extensions": extensions or {},
        }
        if argument_labels is not None:
            entry["argument_labels"] = argument_labels
        if argument_ids_absent_reason is not None:
            entry["argument_ids_absent_reason"] = argument_ids_absent_reason
        if population_total is not None:
            entry["population_total"] = population_total
        if dropped_unresolved is not None:
            entry["dropped_unresolved"] = dropped_unresolved
        # #4059 — additive translator counts (prompt frame + relation check);
        # stored only when set (honest absence; counts only, never text).
        if dung_counts is not None:
            entry["dung_counts"] = dict(dung_counts)
        if weighted_counts is not None:
            entry["weighted_counts"] = dict(weighted_counts)
        self.dung_frameworks[df_id] = entry
        state_logger.info(
            f"Dung framework added: {df_id} ({len(arguments)} args, {len(attacks)} attacks)"
        )
        return df_id

    def add_governance_decision(
        self,
        method: str,
        winner: str,
        scores: Dict[str, float],
        extraction_method: Optional[str] = None,
        winners: Optional[List[str]] = None,
        stakeholder_scores: Optional[Dict[str, float]] = None,
        winner_provenance: Optional[str] = None,
        method_provenance: Optional[str] = None,
        support_by_option: Optional[Dict[str, int]] = None,
        methods_by_option: Optional[Dict[str, List[str]]] = None,
        n_methods_decided: Optional[int] = None,
        winner_basis: Optional[str] = None,
        consensus_protocols: Optional[Dict[str, str]] = None,
        vote_population: Optional[Dict[str, Any]] = None,
        coalition: Optional[Dict[str, Any]] = None,
        manipulability: Optional[Dict[str, Any]] = None,
        players_play: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Add a governance voting decision.

        Track E #1281 introduced ``extraction_method``; GE-4 #1462 emptied its
        original meaning. It now records only whether an **LLM assessment ran
        on the method recommendation** (``"llm"`` | ``"heuristic"`` | ``None``)
        — it is NOT the verdict's origin: the genuine verdict is the formal
        vote aggregation (or an honest-degraded marker), and the LLM's part is
        at most a prior on the method, never the verdict. ``None`` preserves
        backward compat for callers that don't supply it.

        #2969 — the record keeps its populations apart: ``scores`` is the
        VOTE's option scores; ``stakeholder_scores`` the LLM assessment's
        influences (labels, not units); ``winners`` carries every distinct
        winner of a divergent vote (one ``winner`` erased the divergence on
        doc_A: two methods named arg_16/arg_23, the record kept one).

        The verdict's ORIGIN travels in ``winner_provenance`` (``vote_aggregate``
        | ``llm_resolution`` | ``conflict_resolution`` | ``unresolved``), the
        method's in ``method_provenance`` (``llm_recommendation`` | ``default``).
        Restitution frames the verdict on those fields — the warning that an LLM
        resolution is not a genuine multi-agent deliberation lives with that
        framing, in ``reporting/restitution/cited_units.governance_origin`` —
        never on ``extraction_method`` (#2965, #3002).

        #3001 (a′) — HOW SOLID the vote was travels in the support population:
        ``support_by_option`` (how many deciding methods chose each option,
        tallied from the aggregate's ``winners_per_method``),
        ``n_methods_decided`` and ``winner_basis`` (the tier that decided —
        condorcet → majority → plurality, #2300). Restitution renders this
        QUALITATIVELY (``cited_units.qualitative_support_band``), never as a
        counter (#1914). ``methods_by_option`` (#3394 cycle 2) names the
        methods behind those counts — the inversion of the aggregate's
        ``winners_per_method`` — so a band that says « 9 des 10 scrutins »
        can say WHICH nine.

        #3394 (tranche R1145) — the population above is the SCRUTINS. The
        two distributed-consensus protocols are not scrutins: their own
        verdicts travel apart in ``consensus_protocols`` (name → winner), and
        the render names them as protocols (« plus deux protocoles de
        consensus »), never as voting methods. Stored only when at least one
        protocol decided (honest absence).

        #2850 R1107 — ``vote_population`` names the units the vote was
        decided OVER (k of N + their ids): the winner is a member of it.
        The conflict detection has its own population, recorded apart —
        one key with two producers was the defect this field closes.

        #3386 — ``coalition`` carries the coalition play's measured outcome
        (blocs, ballots moved, winner declared vs cast) and ``manipulability``
        a pivot the #3385 engine found on the declared profile. Both stored
        only when the play produced them; a vote whose negotiation changed
        nothing carries neither.

        #3386 (re-scope of 13/11) — ``players_play`` is the PLAYERS' play:
        the electors are the document's own players (``strategic_read``),
        each voting its recorded ranking of the strategist's framings. ANNEX
        by measurement: on the recorded cycle-6 states a coalition of player
        electors changed the outcome on 0 of 9 documents, so the record
        exists for the audit to count but the RENDER never reads it — no
        sentence claims a flip the count disproves.

        Optional fields are stored only when set (honest absence).
        """
        gd_id = self._generate_id("gov", self.governance_decisions)
        entry: Dict[str, Any] = {
            "id": gd_id,
            "method": method,
            "winner": winner,
            "scores": scores,
        }
        if extraction_method:
            entry["extraction_method"] = extraction_method
        if winners:
            entry["winners"] = list(winners)
        if stakeholder_scores:
            entry["stakeholder_scores"] = dict(stakeholder_scores)
        if winner_provenance:
            entry["winner_provenance"] = winner_provenance
        if method_provenance:
            entry["method_provenance"] = method_provenance
        if support_by_option:
            entry["support_by_option"] = dict(support_by_option)
        if methods_by_option:
            # #3394 cycle 2 — the NAMES behind ``support_by_option``'s counts:
            # which deciding methods chose each option. Stored beside the
            # counts, only when the aggregate carried them.
            entry["methods_by_option"] = {
                str(k): list(v) for k, v in methods_by_option.items()
            }
        if n_methods_decided is not None:
            entry["n_methods_decided"] = n_methods_decided
        if consensus_protocols:
            # #3394 (tranche R1145) — the two consensus protocols, named
            # apart from the vote's support: their verdicts are recorded,
            # never tallied as scrutins.
            entry["consensus_protocols"] = {
                str(k): str(v) for k, v in consensus_protocols.items()
            }
        if winner_basis:
            entry["winner_basis"] = winner_basis
        if vote_population:
            # #2850 R1107 — the population the winner was chosen FROM (k of N
            # + the unit ids). The winner is a member of it; without it a
            # reader cannot tell which set of units the deliberation
            # examined (the conflict's own record names another one).
            entry["vote_population"] = dict(vote_population)
        if coalition:
            # #3386 — the coalition play's measured outcome: the blocs that
            # formed, the ballots the negotiation moved, and whether the
            # winner changed between the declared and the cast profile.
            # Stored only when the play produced a structure — a vote that
            # never negotiated carries no coalition key.
            entry["coalition"] = dict(coalition)
        if manipulability:
            # #3386 (b) — a pivot the #3385 engine found on the declared
            # profile (a pair that can flip the Condorcet winner, else a
            # single player). Honest absence when the profile is not pivotal.
            entry["manipulability"] = dict(manipulability)
        if players_play:
            # #3386 (re-scope of 13/11) — the PLAYERS' play: electors from
            # the document's own players over the strategist's framings.
            # Recorded never rendered (annex by measurement): honest absence
            # when no player held a full ranking.
            entry["players_play"] = dict(players_play)
        self.governance_decisions.append(entry)
        state_logger.info(f"Governance decision added: {gd_id} ({method}: {winner})")
        return gd_id

    def add_debate_transcript(
        self, topic: str, exchanges: List[Dict[str, str]], winner: Optional[str] = None
    ) -> str:
        """Add a debate transcript."""
        dt_id = self._generate_id("debate", self.debate_transcripts)
        entry = {
            "id": dt_id,
            "topic": topic,
            "exchanges": exchanges,
            "winner": winner,
        }
        self.debate_transcripts.append(entry)
        state_logger.info(f"Debate transcript added: {dt_id} (topic: {topic[:50]})")
        return dt_id

    def add_neural_fallacy_score(
        self,
        text_segment: str,
        label: str,
        confidence: Optional[float] = None,
        detector: str = "camembert",
        confidence_note: str = "",
    ) -> str:
        """Add a neural fallacy detection score.

        #3029 — ``confidence`` is Optional: ``None`` means the model's reply
        carried no usable number (``fallacy_measured_fields``), and the
        detection is kept with an honest None — same doctrine as
        ``add_fallacy`` (None and 0.0 stay distinct, #1019 family).

        #3054 — ``confidence_note`` travels beside the confidence here too:
        stored only when the producer emitted one (the neural one-shot
        producer does not today — an empty note invents nothing).
        """
        nf_id = self._generate_id("nf", self.neural_fallacy_scores)
        entry = {
            "id": nf_id,
            "text_segment": text_segment,
            "label": label,
            "confidence": confidence,
            "detector": detector,
        }
        if confidence_note:
            entry["confidence_note"] = str(confidence_note)
        self.neural_fallacy_scores.append(entry)
        confidence_repr = (
            f"{confidence:.2f}" if confidence is not None else "non mesurée"
        )
        state_logger.info(
            f"Neural fallacy score added: {nf_id} ({label}: {confidence_repr})"
        )
        return nf_id

    def add_transcription_segment(
        self,
        start_time: float,
        end_time: float,
        text: str,
        speaker: Optional[str] = None,
    ) -> str:
        """Add a speech transcription segment."""
        ts_id = self._generate_id("ts", self.transcription_segments)
        entry = {
            "id": ts_id,
            "start_time": start_time,
            "end_time": end_time,
            "text": text,
            "speaker": speaker,
        }
        self.transcription_segments.append(entry)
        state_logger.info(
            f"Transcription segment added: {ts_id} ({start_time:.1f}s-{end_time:.1f}s)"
        )
        return ts_id

    def record_semantic_priority_spans(
        self, spans: Any, replace: bool = True
    ) -> List[Tuple[int, int]]:
        """Record the retrieval's spans (#3387) — offsets, never text.

        Each entry must be a ``(start, end)`` pair of non-negative integers
        with ``end > start``; anything else is dropped rather than repaired,
        because an invented offset would point the selector at a passage the
        retrieval never ranked. Returns what was recorded.
        """
        clean: List[Tuple[int, int]] = []
        for entry in spans or []:
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                continue
            start, end = entry
            if isinstance(start, bool) or isinstance(end, bool):
                continue
            if not isinstance(start, int) or not isinstance(end, int):
                continue
            if start < 0 or end <= start:
                continue
            clean.append((start, end))
        if replace:
            self.semantic_priority_spans = clean
        else:
            self.semantic_priority_spans.extend(clean)
        if clean:
            state_logger.info(
                "Semantic priority spans recorded: %d (offsets only)", len(clean)
            )
        return list(self.semantic_priority_spans)

    def record_semantic_index_status(self, status: str, cause: str = "") -> None:
        """Record what the semantic lens did (#4420).

        ``status`` is ``ran`` or ``skipped``; ``cause`` is the CODE of the
        closed list (``skip_causes.SKIP_CAUSE_SENTENCES``) that says why it
        was skipped, or ``not_declared`` — never the provider's message, which
        may carry an address or a key. A lens that was refused is not a lens
        that was silent: the state keeps the difference, and the report's
        provenance annex reads it.
        """
        self.semantic_index_status = {"status": str(status), "cause": str(cause)}
        state_logger.info("Semantic index status recorded: %s", status)

    def add_semantic_index_ref(
        self,
        document_id: str,
        start: int,
        end: int,
        score: float,
        verified: bool = False,
        verdict: str = "",
        reason: str = "",
        absence: str = "",
        draws: Optional[Sequence[str]] = None,
    ) -> Optional[str]:
        """Add a corpus-match reference — offsets only (#3548 ask 7).

        The former shape carried ``query`` and ``snippet``: two TEXT fields
        the sanitizer had to strip, written by a producer-less branch that
        stored ``ctx["input_data"]`` verbatim. The corpus reader's record
        replaces it: the OTHER document's opaque id, the measured span and
        the score. An invalid span is dropped (return ``None``) rather than
        repaired — an invented offset would point at a passage the
        retrieval never ranked (same rule as
        :meth:`record_semantic_priority_spans`). Legacy entries with
        ``query``/``snippet`` still exist in recorded states on disk;
        ``sanitize_state`` keeps stripping them.

        #3900 — next to the offsets, what the precision stage concluded:
        ``verified`` (true for a unanimous ``same_claim`` only), the closed
        ``verdict`` and the verifier's one-line ``reason``. Item 128b adds
        ``absence`` (a named reason the verdict is not a stable conclusion —
        ``unstable`` on a disagreement) and ``draws`` (what each of the three
        attempts said): closed values, kept in the export as measured data.
        No passage text: the reason is the verifier's own words or the
        code's naming of an absence — a reason that quoted the passage is
        refused before it reaches this method. An entry written without
        them, as before this change, is an unverified candidate.
        """
        if (
            not str(document_id or "").strip()
            or isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or start < 0
            or end <= start
        ):
            state_logger.warning(
                "add_semantic_index_ref: entry dropped (bad id or span: "
                f"{document_id!r}, {start!r}, {end!r}) — never repaired (#3548)"
            )
            return None
        si_id = self._generate_id("si", self.semantic_index_refs)
        entry = {
            "id": si_id,
            "document_id": str(document_id),
            "start": start,
            "end": end,
            "score": score,
            "verified": verified is True,
            "verdict": str(verdict or ""),
            "absence": str(absence or ""),
            "draws": [str(value) for value in (draws or [])],
            "reason": str(reason or ""),
        }
        self.semantic_index_refs.append(entry)
        named_absence = f", absence: {entry['absence']}" if entry["absence"] else ""
        state_logger.info(
            f"Semantic index ref added: {si_id} (doc: {document_id}, "
            f"span {start}-{end}, score: {score:.2f}, "
            f"verdict: {entry['verdict'] or 'unverified'}{named_absence})"
        )
        return si_id

    def add_ranking_result(
        self,
        method: str,
        arguments: List[str],
        comparisons: List[Dict[str, Any]],
        argument_labels: Optional[Dict[str, str]] = None,
        argument_ids_absent_reason: Optional[str] = None,
        population_total: Optional[int] = None,
        dropped_unresolved: Optional[int] = None,
    ) -> str:
        """Add a ranking semantics result.

        #3014 — ``arguments`` are the frame's NODES: unit ids (``arg_N``) on
        a pipeline run. The argument's TEXT travels in ``argument_labels``
        (``{node: label}``) — same contract as ``add_dung_framework`` (#3009),
        and the frame's two counters (``population_total`` pre-cap,
        ``dropped_unresolved``) ride with it. Optional fields are stored only
        when set (honest absence).
        """
        rk_id = self._generate_id("rank", self.ranking_results)
        entry: Dict[str, Any] = {
            "id": rk_id,
            "method": method,
            "arguments": arguments,
            "comparisons": comparisons,
        }
        if argument_labels is not None:
            entry["argument_labels"] = argument_labels
        if argument_ids_absent_reason is not None:
            entry["argument_ids_absent_reason"] = argument_ids_absent_reason
        if population_total is not None:
            entry["population_total"] = population_total
        if dropped_unresolved is not None:
            entry["dropped_unresolved"] = dropped_unresolved
        self.ranking_results.append(entry)
        state_logger.info(f"Ranking result added: {rk_id} (method: {method})")
        return rk_id

    def add_aspic_result(
        self,
        reasoner_type: str,
        extensions: List[Any],
        statistics: Dict[str, Any],
        attacks: Optional[List[Dict[str, Any]]] = None,
        argument_labels: Optional[Dict[str, str]] = None,
        argument_ids_absent_reason: Optional[str] = None,
        population_total: Optional[int] = None,
        dropped_unresolved: Optional[int] = None,
        aspic_undercut_emitted: Optional[int] = None,
        aspic_undercut_considered: Optional[int] = None,
        aspic_undercut_total: Optional[int] = None,
        aspic_undercut_decisions: Optional[List[Dict[str, Any]]] = None,
        aspic_undercut_reasons: Optional[List[str]] = None,
        aspic_counts: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Add an ASPIC+ analysis result.

        #1649 (#1678 #1679): ``attacks`` carries the qualified attack list
        produced by ``ASPICHandler.analyze_aspic_framework`` — a list of dicts
        shaped ``{attacker_rule, attacker_premises, target, scope}`` with
        ``scope`` in ``{undercut, rebut, undermine, unresolved}``. The field
        is the singular contribution of ASPIC+ (#1649): without it the
        projection is a Dung copy and the axis loses its only reason to
        exist. ``attacks`` defaults to ``None`` so all 3-arg callers
        (SK plugin wrappers, tests, fixtures) stay backward compatible;
        ``None`` is serialized as the empty list so readers never see the
        distinction. The Semantic Kernel plugin wrappers
        (``state_manager_plugin.py``, ``phase_scoped_state.py``) keep the
        3-arg signature by design — the LLM does not write attacks, the
        writer does, post-handler.
        """
        as_id = self._generate_id("aspic", self.aspic_results)
        entry: Dict[str, Any] = {
            "id": as_id,
            "reasoner_type": reasoner_type,
            "extensions": extensions,
            "statistics": statistics,
            "attacks": list(attacks) if attacks is not None else [],
        }
        # #3014: the rule atoms are the units' ``arg_N`` ids — the labels
        # (id → text) make extensions and attacks joinable to the population;
        # the reason names the sentence fallback. Stored only when set
        # (#3009 contract).
        if argument_labels is not None:
            entry["argument_labels"] = argument_labels
        if argument_ids_absent_reason is not None:
            entry["argument_ids_absent_reason"] = argument_ids_absent_reason
        if population_total is not None:
            entry["population_total"] = population_total
        if dropped_unresolved is not None:
            entry["dropped_unresolved"] = dropped_unresolved
        # #1649 (State on 15/11) — the WK-undercut lever's ledger: the
        # emitted/considered/total counters, the per-emission decisions
        # (two-unit anchor: counter ↔ target rule) and the per-counter
        # refusal reasons, so a cycle reading never needs the log line.
        # Stored only when set (#3009 contract): absence stays absence —
        # a payload without the keys is an older payload or a run without
        # the consumer, never a measured zero (#1019).
        if aspic_undercut_emitted is not None:
            entry["aspic_undercut_emitted"] = aspic_undercut_emitted
        if aspic_undercut_considered is not None:
            entry["aspic_undercut_considered"] = aspic_undercut_considered
        if aspic_undercut_total is not None:
            entry["aspic_undercut_total"] = aspic_undercut_total
        if aspic_undercut_decisions is not None:
            entry["aspic_undercut_decisions"] = aspic_undercut_decisions
        if aspic_undercut_reasons is not None:
            entry["aspic_undercut_reasons"] = aspic_undercut_reasons
        # #4059 — additive translator counts (prompt frame + relation check);
        # stored only when set (honest absence; counts only, never text).
        if aspic_counts is not None:
            entry["aspic_counts"] = dict(aspic_counts)
        self.aspic_results.append(entry)
        state_logger.info(f"ASPIC+ result added: {as_id} (reasoner: {reasoner_type})")
        return as_id

    def add_belief_revision_result(
        self,
        method: str,
        original: List[str],
        revised: List[str],
        minimal_retraction: Optional[Dict[str, Any]] = None,
        argument_labels: Optional[Dict[str, str]] = None,
        argument_ids_absent_reason: Optional[str] = None,
        population_total: Optional[int] = None,
        dropped_unresolved: Optional[int] = None,
        degraded: Optional[bool] = None,
        absent_reason: Optional[str] = None,
    ) -> str:
        """Add a belief revision result.

        ``minimal_retraction`` (#1646) carries the axis's singular structural
        insight — the smallest set of beliefs whose removal restores consistency
        (a minimum correction subset), as ``{cardinality, options, ...}``. It is
        computed JVM-free by ``_invoke_belief_revision`` (mirroring the bipolar
        insight wiring, #1645), so it is populated even on the honest-degraded
        path. ``None`` means "not computed" (callers that pre-date the insight,
        or an honest degrade of the insight itself); the reader names it only when
        the cardinality is >= 1.

        #3014 — ``original``/``revised`` and the retraction options name unit
        ids (``arg_N``) on a pipeline run; the beliefs' TEXT travels in
        ``argument_labels`` (``{node: label}``) — same contract as
        ``add_dung_framework`` (#3009). Optional fields are stored only when
        set (honest absence).

        #3178 — ``degraded`` / ``absent_reason`` keep the tri-state. A
        revision the handler size bound refused writes ``revised: []``, and
        without the marker that entry is indistinguishable from a revision
        that contracted everything: the R1108 synthesis read 40 of 40 units as
        contracted while Act III said the contradiction stayed confined. Only
        a real bool is stored — an absent marker stays absent, never ``False``.
        """
        br_id = self._generate_id("brevision", self.belief_revision_results)
        entry: Dict[str, Any] = {
            "id": br_id,
            "method": method,
            "original": original,
            "revised": revised,
        }
        if minimal_retraction is not None:
            entry["minimal_retraction"] = minimal_retraction
        if argument_labels is not None:
            entry["argument_labels"] = argument_labels
        if argument_ids_absent_reason is not None:
            entry["argument_ids_absent_reason"] = argument_ids_absent_reason
        if population_total is not None:
            entry["population_total"] = population_total
        if dropped_unresolved is not None:
            entry["dropped_unresolved"] = dropped_unresolved
        # #3178 — the tri-state marker, stored only when it was stated.
        if isinstance(degraded, bool):
            entry["degraded"] = degraded
        if absent_reason:
            entry["absent_reason"] = str(absent_reason)
        self.belief_revision_results.append(entry)
        state_logger.info(f"Belief revision result added: {br_id} (method: {method})")
        return br_id

    def add_dialogue_result(
        self,
        topic: str,
        outcome: str,
        trace: List[Dict[str, Any]],
        argument_labels: Optional[Dict[str, str]] = None,
        argument_ids_absent_reason: Optional[str] = None,
        population_total: Optional[int] = None,
        dropped_unresolved: Optional[int] = None,
    ) -> str:
        """Add a dialogue protocol result.

        #3014 — the trace's unit-naming entries (``argument``/``target``) and
        the grounded extension carry unit ids (``arg_N``) where they name
        population units; the opponent's counters stay texts. The units' TEXT
        travels in ``argument_labels`` (``{node: label}``) — same contract as
        ``add_dung_framework`` (#3009). Optional fields are stored only when
        set (honest absence).
        """
        dl_id = self._generate_id("dialogue", self.dialogue_results)
        entry: Dict[str, Any] = {
            "id": dl_id,
            "topic": topic,
            "outcome": outcome,
            "trace": trace,
        }
        if argument_labels is not None:
            entry["argument_labels"] = argument_labels
        if argument_ids_absent_reason is not None:
            entry["argument_ids_absent_reason"] = argument_ids_absent_reason
        if population_total is not None:
            entry["population_total"] = population_total
        if dropped_unresolved is not None:
            entry["dropped_unresolved"] = dropped_unresolved
        self.dialogue_results.append(entry)
        state_logger.info(
            f"Dialogue result added: {dl_id} (topic: {topic[:50]}, outcome: {outcome})"
        )
        return dl_id

    def add_probabilistic_result(
        self,
        arguments: List[str],
        acceptance_probs: Dict[str, float],
        argument_labels: Optional[Dict[str, str]] = None,
        argument_ids_absent_reason: Optional[str] = None,
        population_total: Optional[int] = None,
        dropped_unresolved: Optional[int] = None,
        probabilities_source: Optional[str] = None,
    ) -> str:
        """Add a probabilistic argumentation result.

        #3014 — ``arguments`` and the keys of ``acceptance_probs`` are the
        frame's NODES: unit ids (``arg_N``) on a pipeline run. The argument's
        TEXT travels in ``argument_labels`` (``{node: label}``) — same
        contract as ``add_dung_framework`` (#3009). Optional fields are
        stored only when set (honest absence).

        #3096 item 3 — ``probabilities_source`` names where the acceptance
        probabilities came from: ``"default_0.5"`` (the uniform prior the
        invoke assigns when no caller supplies any — measured on the Claude
        pass as 40 identical 0.5 values nobody estimated) or ``"caller"``.
        The render may quote it so a prior never impersonates an estimate.
        """
        pr_id = self._generate_id("prob", self.probabilistic_results)
        entry: Dict[str, Any] = {
            "id": pr_id,
            "arguments": arguments,
            "acceptance_probabilities": acceptance_probs,
        }
        if argument_labels is not None:
            entry["argument_labels"] = argument_labels
        if argument_ids_absent_reason is not None:
            entry["argument_ids_absent_reason"] = argument_ids_absent_reason
        if population_total is not None:
            entry["population_total"] = population_total
        if dropped_unresolved is not None:
            entry["dropped_unresolved"] = dropped_unresolved
        if probabilities_source is not None:
            entry["probabilities_source"] = probabilities_source
        self.probabilistic_results.append(entry)
        state_logger.info(
            f"Probabilistic result added: {pr_id} ({len(arguments)} args)"
        )
        return pr_id

    def add_bipolar_result(
        self,
        framework_type: str,
        arguments: List[str],
        supports: List[List[str]],
        support_cycles: Optional[List[List[str]]] = None,
        articulation_points: Optional[List[Dict[str, Any]]] = None,
        argument_labels: Optional[Dict[str, str]] = None,
        argument_ids_absent_reason: Optional[str] = None,
        population_total: Optional[int] = None,
        dropped_unresolved: Optional[int] = None,
        supports_counts: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Add a bipolar argumentation framework result.

        ``support_cycles`` (#1645) carries the axis's distinctive structural
        insight — groups of arguments locked in a mutual-support cycle (circular
        authority). ``articulation_points`` (#1645 PR2) carries the second
        insight — arguments that are the sole support of at least one other.
        Both are computed JVM-free over the ``supports`` edges, so they are
        populated even on the honest-degraded path. Default to empty lists so
        callers that pre-date the insight store an honest "none detected".

        #3014 — ``arguments`` and the ``supports`` endpoints are the frame's
        NODES: unit ids (``arg_N``) on a pipeline run. The argument's TEXT
        travels in ``argument_labels`` (``{node: label}``) — same contract as
        ``add_dung_framework`` (#3009). Optional fields are stored only when
        set (honest absence).

        #4054 — ``supports_counts`` is the translator's per-passage
        denominator (asked / examined / with support / not examined, dropped
        edges per reason). Strictly additive: stored only when set, so an
        older entry — or a run whose supports came from the caller — carries
        no such key, and a reader that predates it is untouched. Counts and
        short closed-vocabulary labels only, never document text.
        """
        bp_id = self._generate_id("bipolar", self.bipolar_results)
        entry: Dict[str, Any] = {
            "id": bp_id,
            "framework_type": framework_type,
            "arguments": arguments,
            "supports": supports,
            "support_cycles": support_cycles or [],
            "articulation_points": articulation_points or [],
        }
        if argument_labels is not None:
            entry["argument_labels"] = argument_labels
        if argument_ids_absent_reason is not None:
            entry["argument_ids_absent_reason"] = argument_ids_absent_reason
        if population_total is not None:
            entry["population_total"] = population_total
        if dropped_unresolved is not None:
            entry["dropped_unresolved"] = dropped_unresolved
        if supports_counts is not None:
            entry["supports_counts"] = supports_counts
        self.bipolar_results.append(entry)
        state_logger.info(f"Bipolar result added: {bp_id} (type: {framework_type})")
        return bp_id

    def add_structured_arg_status(
        self,
        capability: str,
        status: str,
        degraded: bool,
        reason: str,
        extension_count: int = 0,
    ) -> None:
        """Record the honest-absent status of a structured-arg capability (FP-17 #1236).

        ``status`` is one of:

        - ``"evaluated"`` — genuine structured input (defeasible rules,
          assumptions+contraries, collective attacks, weights, supports) was
          supplied via context, so the framework reflects real structure.
          ``degraded`` is ``False``.
        - ``"translator_failed"`` (#1608) — the text→structured translator
          raised; the framework fell back to auto-shaped synthetic input.
          ``degraded`` is ``True`` (the axis could not be obtained genuinely).
        - ``"no_genuine_relations"`` (#1608) — the translator ran and found no
          genuine structured relations in the source. This is an analytical
          RESULT, not a failure: the source genuinely lacks such relations.
          ``degraded`` is ``False`` (anti-pendule: not red).
        - ``"translator_unconfigured"`` (#1608) — the translator could not run:
          no LLM API key configured. ``degraded`` is ``True``.
        - ``"absent_no_translator"`` — legacy/#1236 honest-absent label for the
          rare path where no cause was recorded (nothing wired). The capability
          ran on auto-shaped synthetic input. ``degraded`` is ``True``.
        - ``"evaluated_empty"`` (#1671) — genuine structured input WAS supplied
          and the framework ran, but it came back with no non-empty result set
          (or reported itself degraded). ``degraded`` is ``True``: the axis
          accepted, excluded and arbitrated nothing, so it contributed no
          analysis and must not be counted among the capabilities used.
          Distinct from ``no_genuine_relations``, which is a statement about the
          *source* (the translator found nothing to translate); this one is a
          statement about the *reasoning step* on input that did exist.

        - ``"evaluated_degenerate"`` (#1647) — genuine structured input WAS
          supplied and the framework ran on it, but the input lacks the property
          that makes the axis singular. SetAF is the measured case: a non-empty
          ``set_attacks`` list in which every attacker set is a singleton is the
          pairwise attack graph restated, so nothing a SetAF run adds over Dung
          is present. ``degraded`` is ``True`` — the axis produced a plausible,
          well-formed, non-empty result that carries none of the formalism's
          distinctive contribution, and ``evaluated`` (which promises
          "collective attacks") would have made it indistinguishable from a
          genuine run. Only ever emitted when the defining property is
          *measurably absent*, never inferred from a low count.

        - ``"phase_failed"`` (#3087) — the phase died at executor level
          (budget timeout, exception, no invoke-capable provider): the axis
          never reached its handler, so its writer never ran. Written by the
          ONE failure father (``workflow_dsl._store_phase_result`` via
          ``state_writers._record_phase_failed_status``), not by per-axis
          writers — they only run on COMPLETED. ``degraded`` is ``True``;
          the reason is the #1608 phase-error message. For ``belief_revision``
          this is the measured case (180 s budget timeout, three paid passes).

        - ``"unavailable"`` (#3087) — the phase COMPLETED but the axis
          produced no analysis (measured: belief_revision with the JVM down,
          #1646, or the retraction search stopped by its own bound, #3091):
          the handler never ran AND the JVM-free insight was absent or
          refused. ``degraded`` is ``True``. The reason carries the insight's
          own ``refusal_detail`` when the search itself stopped, else the
          output's declared ``message`` / ``absent_reason`` fields — never
          parsed from ``state.errors``. When the insight WAS computed the
          writer files ``evaluated`` instead (R1100): the axis's singular
          analysis survived the handler's absence.

        ``extension_count`` is how many result sets came back, not how much they
        contain: ``[[]]`` is one extension and is reported as ``1``. It is a
        description, never a verdict — the ``evaluated`` / ``evaluated_empty``
        split is decided by the members' contents, not by this number.

        This only *labels* what happened; it never fabricates extensions
        (#1019). Keyed by ``capability`` (last write wins — one status per
        capability per run).
        """
        self.structured_arg_status[capability] = {
            "capability": capability,
            "status": status,
            "degraded": degraded,
            "reason": reason,
            "extension_count": extension_count,
        }
        state_logger.info(
            f"Structured-arg status: {capability} = {status} "
            f"(degraded={degraded}, extensions={extension_count})"
        )

    def add_fol_analysis_result(
        self,
        formulas: List[str],
        consistent: bool,
        inferences: List[Any],
        confidence: float = 0.0,
        arg_id: Optional[str] = None,
        message: Optional[str] = None,
    ) -> str:
        """Add a first-order logic analysis result.

        #1278 (Track B): ``message`` is an optional provenance field (mirrors the
        PL sibling's ``message``). It carries the honest status — e.g.
        ``unavailable:no-translation`` / ``unavailable:parse-fail`` — so downstream
        consumers (restitution, measurement matrix) can confirm the entry is a
        real solver decision OR an explicit degradation, never a silent
        "trivially consistent sur vide" (#1019).

        #3545: ``inferences`` carries one RECORD per conclusion query the FOL
        phase answered (premises, query, verdict, unit ids) — dict items, not
        the strings #1631 removed. The annotation is ``List[Any]`` so both
        shapes stay honest; the empty list remains the no-query value.
        """
        fol_id = self._generate_id("fol", self.fol_analysis_results)
        entry = {
            "id": fol_id,
            "formulas": formulas,
            "consistent": consistent,
            "inferences": inferences,
            "confidence": confidence,
        }
        if arg_id:
            entry["arg_id"] = arg_id
        if message:
            entry["message"] = message
        self.fol_analysis_results.append(entry)
        state_logger.info(f"FOL analysis added: {fol_id} (consistent={consistent})")
        return fol_id

    def add_propositional_analysis_result(
        self,
        formulas: List[str],
        satisfiable: bool,
        model: Optional[Dict[str, bool]] = None,
        arg_id: Optional[str] = None,
        axiom_count: Optional[int] = None,
        query_count: Optional[int] = None,
        message: Optional[str] = None,
    ) -> str:
        """Add a propositional logic analysis result.

        #1208 (FP-10): the real PySAT verdict (satisfiable + genuine model)
        is persisted here. ``axiom_count``/``query_count``/``message`` are
        optional provenance fields so downstream consumers (restitution, the
        measurement matrix) can confirm the entry carries a real solver
        decision, not a hollow counter.
        """
        pl_id = self._generate_id("pl", self.propositional_analysis_results)
        entry: Dict[str, Any] = {
            "id": pl_id,
            "formulas": formulas,
            "satisfiable": satisfiable,
            "model": model or {},
        }
        if arg_id:
            entry["arg_id"] = arg_id
        if axiom_count is not None:
            entry["axiom_count"] = axiom_count
        if query_count is not None:
            entry["query_count"] = query_count
        if message:
            entry["message"] = message
        self.propositional_analysis_results.append(entry)
        state_logger.info(f"PL analysis added: {pl_id} (satisfiable={satisfiable})")
        return pl_id

    def add_modal_analysis_result(
        self,
        formulas: List[str],
        valid: bool,
        modalities: List[str],
        message: Optional[str] = None,
        decided_property: Optional[str] = None,
    ) -> str:
        """Add a modal logic analysis result.

        #1279 (Track C): ``message`` is an optional provenance field (mirrors the
        FOL/PL siblings). It carries the honest status — e.g.
        ``unavailable:no-translation`` / ``unavailable:no-solver`` (OOM) — so
        downstream consumers can confirm the entry is a real solver decision OR
        an explicit degradation, never a silent None (#1019).

        #3121: ``decided_property`` names WHAT the producer decided — every
        decided modal branch checks KB consistency (``"kb_consistency"``);
        the internal TweetyBridge fallback decides modal query acceptance
        (``"modal_query_acceptance"``). The ``valid`` key keeps its name for
        compatibility, so a reader that words the verdict reads this field
        instead of trusting the key's name: a consistency verdict must not
        reach a narrative as validity. Strictly additive — an entry written
        without it keeps its exact former shape.
        """
        ml_id = self._generate_id("modal", self.modal_analysis_results)
        entry = {
            "id": ml_id,
            "formulas": formulas,
            "valid": valid,
            "modalities": modalities,
        }
        if message:
            entry["message"] = message
        if decided_property:
            entry["decided_property"] = decided_property
        self.modal_analysis_results.append(entry)
        state_logger.info(f"Modal analysis added: {ml_id} (valid={valid})")
        return ml_id

    def add_formal_synthesis_report(
        self,
        summary: str,
        phase_results: Dict[str, Any],
        overall_validity: float,
        decided_results: Optional[List[Dict[str, Any]]] = None,
        not_evaluated: Optional[List[str]] = None,
    ) -> str:
        """Add a formal synthesis report aggregating all logic analyses.

        #2970 item 2: ``decided_results`` is the population
        ``overall_validity`` was computed over (one entry per decided result —
        producers that measured the same formulas under the same logic appear
        once, in ``producers``) and ``not_evaluated`` names the producers that
        carried a verdict field without deciding. Both are optional and
        strictly additive: absent when the producer did not supply them, so an
        entry written by a pre-#2970 code path keeps its exact former shape.
        """
        fs_id = self._generate_id("fsyn", self.formal_synthesis_reports)
        entry = {
            "id": fs_id,
            "summary": summary,
            "phase_results": phase_results,
            "overall_validity": overall_validity,
        }
        if decided_results is not None:
            entry["decided_results"] = decided_results
        if not_evaluated is not None:
            entry["not_evaluated"] = not_evaluated
        self.formal_synthesis_reports.append(entry)
        state_logger.info(
            f"Formal synthesis added: {fs_id} (validity={overall_validity:.2f})"
        )
        return fs_id

    def add_nl_to_logic_translation(
        self,
        original_text: str,
        formula: str,
        logic_type: str,
        is_valid: bool,
        variables: Optional[Dict[str, str]] = None,
        confidence: float = 0.0,
        arg_id: Optional[str] = None,
    ) -> str:
        """Add a NL-to-formal-logic translation result (#173)."""
        tr_id = self._generate_id("nll", self.nl_to_logic_translations)
        entry = {
            "id": tr_id,
            "original_text": original_text[:200],
            "formula": formula,
            "logic_type": logic_type,
            "is_valid": is_valid,
            "variables": variables or {},
            "confidence": confidence,
        }
        if arg_id:
            entry["arg_id"] = arg_id
        self.nl_to_logic_translations.append(entry)
        state_logger.info(
            f"NL→logic translation added: {tr_id} ({logic_type}, valid={is_valid})"
        )
        return tr_id

    def set_workflow_results(self, workflow_name: str, results: Dict[str, Any]) -> None:
        """Store workflow execution results."""
        self.workflow_results[workflow_name] = results
        state_logger.info(f"Workflow results stored for '{workflow_name}'")

    # ---- Cross-referencing query methods (#302) ----

    def get_argument_profile(self, arg_id: str) -> ArgumentProfile:
        """Build an aggregated ArgumentProfile for a single argument.

        Scans fallacies, quality scores, counter-arguments, JTMS beliefs,
        and formal analysis results to gather everything related to *arg_id*.
        """
        description = self.identified_arguments.get(arg_id, "")
        profile = ArgumentProfile(arg_id=arg_id, description=description)

        # Fallacies targeting this argument
        for _fid, fdata in self.identified_fallacies.items():
            if fdata.get("target_argument_id") == arg_id:
                profile.fallacies.append(fdata)

        # Quality score (keyed by arg_id)
        if arg_id in self.argument_quality_scores:
            profile.quality_score = self.argument_quality_scores[arg_id]

        # Counter-arguments — prefer ID-based matching, fall back to text
        arg_desc = description
        for ca in self.counter_arguments:
            if ca.get("target_arg_id") == arg_id:
                profile.counter_arguments.append(ca)
                continue
            if not arg_desc:
                continue
            original = ca.get("original_argument", "")
            match_prefix = arg_desc[:60]
            if original and (
                original == arg_desc
                or original[:60] == match_prefix
                or match_prefix in original
                or original in arg_desc
            ):
                profile.counter_arguments.append(ca)

        # JTMS beliefs referencing this argument (by name containing arg_id or description prefix)
        for _bid, bdata in self.jtms_beliefs.items():
            belief_name = bdata.get("name", "")
            if arg_id in belief_name or (arg_desc and arg_desc[:40] in belief_name):
                profile.jtms_beliefs.append(bdata)

        # Formal results — PL/FOL/NL-to-logic matched by arg_id or text
        for pl in self.propositional_analysis_results:
            if pl.get("arg_id") == arg_id:
                profile.formal_results.append(pl)
        for fol in self.fol_analysis_results:
            if fol.get("arg_id") == arg_id:
                profile.formal_results.append(fol)
        for tr in self.nl_to_logic_translations:
            if tr.get("arg_id") == arg_id:
                profile.formal_results.append(tr)
                continue
            if not arg_desc:
                continue
            orig = tr.get("original_text", "")
            match_prefix = arg_desc[:60]
            if orig and (match_prefix in orig or orig in arg_desc):
                profile.formal_results.append(tr)

        return profile

    def get_weak_arguments(self, threshold: float = 0.5) -> List[ArgumentProfile]:
        """Return ArgumentProfiles whose quality FRACTION is below ``threshold``.

        The fraction is ``overall / len(scores)`` -- the share of the applicable
        maximum that held -- per the single unit contract declared on
        :meth:`add_quality_score` (#1942). ``threshold`` is therefore a fraction
        in [0, 1]: ``0.5`` is the weak bar. It is **not** a note sur 10.

        Arguments carrying no usable quality entry are *unmeasured*, not weak,
        and are never returned: a missing measurement is not a zero (#1019),
        which is also why ``quality_fraction`` returns ``None`` rather than 0.

        Args:
            threshold: Fraction bar in [0, 1]. Defaults to the weak bar 0.5.

        Returns:
            ArgumentProfiles whose measured fraction is strictly below
            ``threshold``, in ``identified_arguments`` order.

        Raises:
            ValueError: if ``threshold`` exceeds 1.0. A share of an attainable
                maximum cannot exceed 1, so such a call was written against the
                pre-#1942 note-sur-10 contract; normalising it silently would
                return *every* scored argument. Fail loud instead (#1951).
        """
        if threshold > 1.0:
            raise ValueError(
                f"get_weak_arguments(threshold={threshold}) is not a fraction: "
                "since #1942 quality 'overall' is the SUM of per-virtue [0, 1] "
                "scores and readers divide by len(scores), so the comparison "
                "scale is [0, 1], not a note sur 10. Divide the pre-#1942 "
                "threshold by 10 (5.0 -> 0.5, the weak bar)."
            )
        from argumentation_analysis.plugins.narrative_synthesis_plugin import (
            quality_fraction,
        )

        weak = []
        for arg_id in self.identified_arguments:
            fraction = quality_fraction(self.argument_quality_scores.get(arg_id))
            if fraction is not None and fraction < threshold:
                weak.append(self.get_argument_profile(arg_id))
        return weak

    def get_fallacious_arguments(self) -> List[ArgumentProfile]:
        """Return ArgumentProfiles for arguments targeted by at least one fallacy."""
        targeted_ids: set[str] = set()
        for _fid, fdata in self.identified_fallacies.items():
            tid = fdata.get("target_argument_id")
            if tid and tid in self.identified_arguments:
                targeted_ids.add(tid)
        return [self.get_argument_profile(aid) for aid in sorted(targeted_ids)]

    def get_enrichment_summary(self) -> Dict[str, Any]:
        """Return a summary of cross-referencing coverage across all arguments."""
        total = len(self.identified_arguments)

        # Collect sets of arg_ids that have each enrichment
        with_fallacy: set[str] = set()
        for _fid, fdata in self.identified_fallacies.items():
            tid = fdata.get("target_argument_id")
            if tid and tid in self.identified_arguments:
                with_fallacy.add(tid)

        with_quality = set(self.argument_quality_scores.keys()) & set(
            self.identified_arguments.keys()
        )

        # Counter-arguments: prefer ID-based matching, fall back to text matching
        with_counter: set[str] = set()
        for ca in self.counter_arguments:
            tid = ca.get("target_arg_id")
            if tid and tid in self.identified_arguments:
                with_counter.add(tid)
                continue
            original = ca.get("original_argument", "")
            if not original:
                continue
            for arg_id, desc in self.identified_arguments.items():
                if arg_id in with_counter or not desc:
                    continue
                match_prefix = desc[:60]
                if (
                    original == desc
                    or original[:60] == match_prefix
                    or match_prefix in original
                    or original in desc
                ):
                    with_counter.add(arg_id)
                    break

        # Formal verification: check PL, FOL, and NL-to-logic translations
        with_formal: set[str] = set()
        # PL results with arg_id
        for pl in self.propositional_analysis_results:
            aid = pl.get("arg_id")
            if aid and aid in self.identified_arguments:
                with_formal.add(aid)
        # FOL results with arg_id
        for fol in self.fol_analysis_results:
            aid = fol.get("arg_id")
            if aid and aid in self.identified_arguments:
                with_formal.add(aid)
        # NL-to-logic translations: prefer arg_id, fall back to text match
        for tr in self.nl_to_logic_translations:
            aid = tr.get("arg_id")
            if aid and aid in self.identified_arguments:
                with_formal.add(aid)
                continue
            orig = tr.get("original_text", "")
            if not orig:
                continue
            for arg_id, desc in self.identified_arguments.items():
                if arg_id in with_formal or not desc:
                    continue
                match_prefix = desc[:60]
                if match_prefix in orig or orig in desc:
                    with_formal.add(arg_id)
                    break

        # JTMS beliefs
        with_jtms: set[str] = set()
        for arg_id, desc in self.identified_arguments.items():
            for _bid, bdata in self.jtms_beliefs.items():
                belief_name = bdata.get("name", "")
                if arg_id in belief_name or (desc and desc[:40] in belief_name):
                    with_jtms.add(arg_id)
                    break

        # Build gaps list
        gaps: List[str] = []
        for arg_id in sorted(self.identified_arguments.keys()):
            if arg_id not in with_quality:
                gaps.append(f"{arg_id} has no quality score")
            if arg_id not in with_formal:
                gaps.append(f"{arg_id} has no formal verification")

        return {
            "total_arguments": total,
            "with_fallacy_analysis": len(with_fallacy),
            "with_quality_score": len(with_quality),
            "with_counter_argument": len(with_counter),
            "with_formal_verification": len(with_formal),
            "with_jtms_belief": len(with_jtms),
            "gaps": gaps,
        }

    def get_state_snapshot(self, summarize: bool = False) -> Dict[str, Any]:
        """Extended snapshot including all unified dimensions."""
        base = super().get_state_snapshot(summarize=summarize)
        if summarize:
            base.update(
                {
                    "counter_argument_count": len(self.counter_arguments),
                    "quality_scores_count": len(self.argument_quality_scores),
                    "jtms_belief_count": len(self.jtms_beliefs),
                    "dung_framework_count": len(self.dung_frameworks),
                    "governance_decision_count": len(self.governance_decisions),
                    "debate_transcript_count": len(self.debate_transcripts),
                    "transcription_segment_count": len(self.transcription_segments),
                    "semantic_index_ref_count": len(self.semantic_index_refs),
                    "neural_fallacy_score_count": len(self.neural_fallacy_scores),
                    "ranking_result_count": len(self.ranking_results),
                    "aspic_result_count": len(self.aspic_results),
                    "belief_revision_result_count": len(self.belief_revision_results),
                    "dialogue_result_count": len(self.dialogue_results),
                    "probabilistic_result_count": len(self.probabilistic_results),
                    "bipolar_result_count": len(self.bipolar_results),
                    # FP-17 (#1236): surface the FULL honest-absent map even in
                    # the summarized snapshot — a count would re-hide the very
                    # distinction (absent_no_translator vs evaluated) this field
                    # exists to expose (#1019). The map is small (≤5 entries).
                    "structured_arg_status": dict(self.structured_arg_status),
                    "fol_analysis_count": len(self.fol_analysis_results),
                    "propositional_analysis_count": len(
                        self.propositional_analysis_results
                    ),
                    # #1208 (FP-10): expose the real PL entries (verdict +
                    # genuine PySAT model + counts) in the summarized snapshot
                    # too, not just the counter. The state IS the contract;
                    # a count alone hides whether the verdict is real or a
                    # fabricated placeholder. This list is already in the
                    # state object — surfacing it subtracts the masking, it
                    # does not add a counterweight.
                    "propositional_analysis_results": list(
                        self.propositional_analysis_results
                    ),
                    "modal_analysis_count": len(self.modal_analysis_results),
                    "formal_synthesis_count": len(self.formal_synthesis_reports),
                    "workflow_results_count": len(self.workflow_results),
                    "atomic_propositions_count": sum(
                        len(v) for v in self.atomic_propositions.values()
                    ),
                    "fol_shared_signature_sources": list(
                        self.fol_shared_signature.keys()
                    ),
                    "strategic_objective_count": len(self.strategic_objectives),
                    "strategic_decision_count": len(self.strategic_decisions_log),
                    # #3377 — the phases this run left out (the ablation
                    # arms). Named in the summary too: an arm that is not
                    # named is indistinguishable from a full run.
                    "phases_left_out": list(self.phases_left_out),
                    # #3511 (2n) — the rests-on arm in the summary too, for
                    # the same reason as the phases left out: an arm that is
                    # not named is indistinguishable from the control.
                    "rests_on_armed": bool(self.rests_on_armed),
                    # #4066 — named when, and only when, the arm ran: a control
                    # run's summary keeps every byte it had before the arm.
                    **(
                        {"widenet_occurrences_armed": self.widenet_occurrences_armed}
                        if self.widenet_occurrences_armed
                        else {}
                    ),
                    # #4093 — same rule for the unit-cut arm.
                    **(
                        {"unit_cut_armed": self.unit_cut_armed}
                        if self.unit_cut_armed
                        else {}
                    ),
                    # #3903 — the formal lenses' priority arm in the summary
                    # too: "" is the control arm, never absent.
                    "formal_priority_armed": str(self.formal_priority_armed or ""),
                    # #4079 — same rule as the occurrence arm: named only when
                    # the run was set to it.
                    **(
                        {"carrying_fallacies_armed": self.carrying_fallacies_armed}
                        if self.carrying_fallacies_armed
                        else {}
                    ),
                    # #4081 — same rule as the two arms above: named only when
                    # the run was set to it, so a control run's summary keeps
                    # every byte it had before the arm.
                    **(
                        {"budget_priority_armed": self.budget_priority_armed}
                        if self.budget_priority_armed
                        else {}
                    ),
                    # #3748 — same rule: named only when the run was set to it.
                    **(
                        {"blind_spot_check_armed": self.blind_spot_check_armed}
                        if self.blind_spot_check_armed
                        else {}
                    ),
                    # #3556 — the control remains absent from the summary.
                    **(
                        {"speaker_party_check_armed": self.speaker_party_check_armed}
                        if self.speaker_party_check_armed
                        else {}
                    ),
                    **(
                        {"read_first_armed": self.read_first_armed}
                        if self.read_first_armed
                        else {}
                    ),
                    # #4176 — same rule: named only when the run was set to it.
                    **(
                        {"document_reply_armed": self.document_reply_armed}
                        if self.document_reply_armed
                        else {}
                    ),
                    **(
                        {"objection_aim_armed": self.objection_aim_armed}
                        if self.objection_aim_armed
                        else {}
                    ),
                    # #4090 — same rule: named only when the run was set to it.
                    **(
                        {"opening_check_armed": self.opening_check_armed}
                        if self.opening_check_armed
                        else {}
                    ),
                }
            )
        else:
            base.update(
                {
                    "counter_arguments": self.counter_arguments,
                    "argument_quality_scores": self.argument_quality_scores,
                    "jtms_beliefs": self.jtms_beliefs,
                    "dung_frameworks": self.dung_frameworks,
                    "governance_decisions": self.governance_decisions,
                    "debate_transcripts": self.debate_transcripts,
                    "transcription_segments": self.transcription_segments,
                    "semantic_index_refs": self.semantic_index_refs,
                    "neural_fallacy_scores": self.neural_fallacy_scores,
                    "neural_finish_reason_events": self.neural_finish_reason_events,
                    "neural_finish_reason_counts": self.neural_finish_reason_counts,
                    "neural_configured_model": self.neural_configured_model,
                    "neural_phase_status": self.neural_phase_status,
                    "ranking_results": self.ranking_results,
                    "aspic_results": self.aspic_results,
                    "belief_revision_results": self.belief_revision_results,
                    "dialogue_results": self.dialogue_results,
                    "probabilistic_results": self.probabilistic_results,
                    "bipolar_results": self.bipolar_results,
                    "structured_arg_status": self.structured_arg_status,
                    "fol_analysis_results": self.fol_analysis_results,
                    "propositional_analysis_results": self.propositional_analysis_results,
                    "modal_analysis_results": self.modal_analysis_results,
                    "formal_synthesis_reports": self.formal_synthesis_reports,
                    "workflow_results": self.workflow_results,
                    "atomic_propositions": self.atomic_propositions,
                    "fol_shared_signature": self.fol_shared_signature,
                    "strategic_objectives": self.strategic_objectives,
                    "strategic_decisions_log": self.strategic_decisions_log,
                }
            )
        return base


# Optionnel : Ajouter un log à la fin du fichier pour confirmer le chargement du module
module_logger = logging.getLogger(__name__)
module_logger.debug("Module core.shared_state chargé.")

# Créer un alias SharedState pour maintenir la compatibilité avec le code existant
SharedState = RhetoricalAnalysisState

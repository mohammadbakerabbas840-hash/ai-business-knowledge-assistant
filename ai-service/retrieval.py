import json
import math
import os
import re
import time
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Literal, Protocol, TypeVar

from evidence import instruction_like


class Passage(Protocol):
    def __getitem__(self, key: str, /): ...


T = TypeVar("T", bound=Passage)
Correction = Literal["not_needed", "recovered", "insufficient", "budget_exhausted"]
_IDENTIFIER = re.compile(r"\b[a-z][a-z0-9]{1,15}-[0-9]{1,12}(?:-[a-z0-9]{1,12})?\b")
_PRICE_QUESTION = re.compile(r"\b(?:what (?:is|was) the (?:unit )?(?:price|cost) (?:of|for)|how much does .{1,120} cost|ما (?:هو )?(?:سعر|ثمن)|كم (?:يبلغ )?(?:سعر|ثمن))\b")
_MONEY = re.compile(
    r"(?:[$€£]\s*\d|\b(?:usd|eur|gbp|aed|sar)\s*\d|"
    r"\d[\d.,٫٬]*\s*(?:usd|eur|gbp|aed|sar|dollars?|euros?|pounds?|دولار(?:ا|ات)?|يورو|ريال(?:ا|ات)?|درهما?|دراهم)\b)"
)
_PRICE_TERMS = {"price", "cost", "does", "was", "unit", "سعر", "ثمن", "هو", "يبلغ"}
STOP_WORDS = set("a an and are for from how i in is it me of on our the to what when where which who with you your do does about many much tell can could هل ما في على من عن هذا هذه الى كم عدد".split())
FRENCH_STOP_WORDS = set("a au aux avec ce combien d de des du en est et l la le les ou par pour que quel quelle qui sont un une".split())
CONCEPTS = {
    "leave": ("leave", "time off", "congé", "congés", "إجازة", "الإجازة", "اجازات"),
    "emergency": ("emergency", "urgence", "urgent", "طارئة", "الطارئة", "طوارئ"),
    "annual": ("annual", "yearly", "annuel", "annuelle", "سنوية", "السنوية"),
    "meal": ("meal", "meals", "repas", "وجبة", "الوجبة", "وجبات"),
    "reimbursement": ("reimbursement", "expense reimbursement", "remboursement", "تعويض", "التعويض"),
    "limit": ("limit", "limits", "cap", "plafond", "حد", "الحد"),
    "approval": ("approval", "autorisation", "approbation", "موافقة", "الموافقة"),
    "incident": ("incident", "incidents", "حادث", "الحادث", "حوادث"),
    "days": ("day", "days", "jour", "jours", "يوم", "ايام"),
    "hours": ("hour", "hours", "heure", "heures", "ساعة", "ساعات"),
}

# Multiword policy subjects keep translations specific to the object being discussed.
POLICY_SUBJECTS = {
    "bank_guarantee": ("bank guarantee", "bank guarantees", "الضمان المصرفي", "ضمان مصرفي", "خطاب ضمان بنكي"),
    "calibration_certificate": ("calibration certificate", "calibration certificates", "شهادة المعايرة", "شهادات المعايرة"),
    "work_permit": ("work permit", "work permits", "تصريح العمل", "تصاريح العمل"),
    "purchase_order": ("purchase order", "purchase orders", "أمر الشراء", "أوامر الشراء"),
}
_SUBJECT_CONCEPTS = {f"concept:{name}" for name in POLICY_SUBJECTS}
_EXTENSION_TEXT = re.compile(r"\b(?:extend(?:s|ed|ing)?|extensions?|prolong(?:s|ed|ation)?|lengthen(?:s|ed)?|تمديد|التمديد|يمدد)\b")
_APPROVAL_TEXT = re.compile(r"\b(?:approv(?:al|e|es|ed)|authori[sz](?:ation|e|es|ed)|sign off|موافق[هة]|الموافق[هة]|يوافق|توافق|يعتمد|تعتمد)\b")
_APPROVAL_QUESTION = re.compile(r"\b(?:authority|صلاحية|الصلاحية)\b")
_IMPLICIT_EXTENSION_APPROVAL = re.compile(
    r"(?:who (?:can |may |must )?(?:approves?|authori[sz]es?|signs? off)(?: on)? (?:an? |the )?extension|"
    r"من (?:يوافق علي|يعتمد|يمنح الموافق[هة] علي) (?:ال)?تمديد)[?؟.! ]*"
)
_PATENT_OWNER_QUESTION = re.compile(r"who (?:owns|holds) (?:the )?patent (?:for|on) (.+?)[?!. ]*$")
_IDENTITY_QUESTION = re.compile(r"^(?:who (?:is|are|was|were)|من (?:هو|هي|هم|هن))\s+(.+)$")
_ORGANIZATION_SCOPE = re.compile(
    r"\b(?:company|organisation|organization|business|firm|corporation)[’']s\s+"
    r"|\s+(?:at|in|for|of) (?:the |our |your )?(?:company|organisation|organization|business|firm|corporation)$"
    r"|\s+(?:في|لدي|عند) (?:ال)?(?:شركة|موسسة|منظمة)\b.*$"
)


def asks_extension_approver_without_subject(question: str) -> bool:
    return bool(_IMPLICIT_EXTENSION_APPROVAL.fullmatch(" ".join(lexical_form(question).split())))


def states_extension_approval(passage: str) -> bool:
    text = lexical_form(passage)
    return bool(_EXTENSION_TEXT.search(text) and _APPROVAL_TEXT.search(text)
                and not re.search(r"\b(?:not|never|superseded|archived|لا|لن|السابق|ملغي)\b", text))


def requested_patent_subject(question: str) -> set[str] | None:
    match = _PATENT_OWNER_QUESTION.fullmatch(lexical_form(question))
    return terms(match[1]) if match else None


def supports_patent_ownership(subject: set[str], passage: str) -> bool:
    text = lexical_form(passage)
    return bool(subject and subject <= terms(text) and re.search(r"\bpatents?\b", text)
                and re.search(r"\b(?:owns|owned by|holds|held by|assigned to|patent holder|patent owner)\b", text)
                and not re.search(r"\b(?:not|never|formerly)\b", text))


def setting(name: str, default: int, minimum: int, maximum: int) -> int:
    value = int(os.getenv(name, str(default)))
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def normalized_text(text: str) -> str:
    normalized = "".join(char for char in unicodedata.normalize("NFKC", text.casefold())
                         if unicodedata.category(char) != "Mn" and char != "\u0640")
    return normalized.translate(str.maketrans("أإآى", "اااي"))


def terms(text: str) -> set[str]:
    return set(re.findall(r"\w+", normalized_text(text))) - STOP_WORDS


def lexical_form(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", normalized_text(text))
                   if unicodedata.category(char) != "Mn")


def identity_terms(text: str) -> set[str]:
    return {word.removeprefix("ال") if len(word) > 3 else word for word in terms(lexical_form(text))}


def requested_identity_subject(question: str) -> set[str] | None:
    text = " ".join(lexical_form(question).split()).rstrip("?؟!. ")
    match = _IDENTITY_QUESTION.fullmatch(text)
    return identity_terms(_ORGANIZATION_SCOPE.sub("", match[1])) if match else None


def price_subject(question: str) -> set[str] | None:
    if not _PRICE_QUESTION.search(lexical_form(question)):
        return None
    return terms(question) - _PRICE_TERMS


def supports_price(subject: set[str], passage: str) -> bool:
    # A monetary amount without evidence for the requested item cannot answer its price.
    return bool(_MONEY.search(lexical_form(passage)) and keyword_match(subject, terms(passage)))


_ALIASES = {
    lexical_form(alias): name for name, aliases in (CONCEPTS | POLICY_SUBJECTS).items() for alias in aliases
}


def requested_policy_subjects(question: str, keywords: set[str]) -> set[str]:
    # The evidence guard applies to an approval request about extending a named policy item.
    text = lexical_form(question).replace("-", " ")
    return (keywords & _SUBJECT_CONCEPTS) if _EXTENSION_TEXT.search(text) and _APPROVAL_TEXT.search(text) else set()


def supports_policy_extension(subjects: set[str], keywords: set[str], passage: str) -> bool:
    text = lexical_form(passage).replace("-", " ")
    return bool(subjects & keywords and _EXTENSION_TEXT.search(text) and _APPROVAL_TEXT.search(text))


def requested_leave_extension(question: str, *, multilingual: bool) -> str | None:
    if not multilingual:
        return None
    text = lexical_form(question).replace("-", " ")
    if (re.match(r"^(?:who|whose|من)\b", text) and _EXTENSION_TEXT.search(text)
            and (_APPROVAL_TEXT.search(text) or _APPROVAL_QUESTION.search(text))
            and not re.search(r"\b(?:and|و)\s*(?:who|what|when|how|من|متى|كم)\b", text)):
        return leave_scope(text)
    return None


def leave_scope(text: str) -> str | None:
    keywords = keyword_terms(text, multilingual=True, expand=False)
    if keywords & {"absence", "concept:leave"}:
        emergency = "concept:emergency" in keywords or bool(re.search(r"\bshort notice\b", lexical_form(text)))
        annual = "concept:annual" in keywords
        if emergency and not annual:
            return "emergency"
        if annual and not emergency:
            return "annual"
    return None


def supports_leave_extension(scope: str, passage: str, preceding: str) -> bool:
    text = lexical_form(passage).replace("-", " ")
    if not (_EXTENSION_TEXT.search(text) and _APPROVAL_TEXT.search(text)):
        return False
    if leave_scope(text) == scope:
        return True
    # A subjectless clause can refer back only to an adjacent, scoped duration statement.
    return (bool(re.match(r"^(?:any extension|اي تمديد)\s+(?:requires?|يتطلب)\b", text))
            and leave_scope(preceding) == scope
            and bool(re.search(r"\b(?:days?|hours?|ايام|يوم|ساعات)\b", lexical_form(preceding))))

_PARAPHRASE_ALIASES = {
    lexical_form(alias): concept
    for concept, aliases in {
        "approval": ("sign off", "authorization", "authorisation", "authorize", "authorise", "authorizes", "approve", "approved",
                     "اعتماد", "ترخيص", "موافقة خطية"),
        "extension": ("extension", "extend", "extended", "lengthen", "prolong", "prolongation",
                      "تمديد", "التمديد", "تمدد"),
    }.items()
    for alias in aliases
}


def keyword_terms(text: str, multilingual: bool, *, expand: bool = True) -> set[str]:
    if not multilingual:
        return terms(text)
    words = re.findall(r"\w+", lexical_form(text))
    phrases = {" ".join(words[i:i + width]) for i in range(len(words)) for width in range(1, 4)}
    concepts = {f"concept:{_ALIASES[phrase]}" for phrase in phrases & _ALIASES.keys()}
    if expand and os.getenv("RAG_PARAPHRASE_KEYWORDS", "false").lower() == "true":
        concepts.update(f"concept:{_PARAPHRASE_ALIASES[phrase]}" for phrase in phrases & _PARAPHRASE_ALIASES.keys())
    return (set(words) - STOP_WORDS - FRENCH_STOP_WORDS) | concepts


def keyword_match(query: set[str], passage: set[str]) -> int:
    shared = query & passage
    topical = {term for term in shared if term not in {"day", "days", "jour", "jours", "يوم", "ايام",
                                                        "hour", "hours", "heure", "heures", "ساعة", "ساعات",
                                                        "concept:days", "concept:hours"}}
    return len(shared) if topical else 0


def multilingual_enabled() -> bool:
    return os.getenv("RAG_KEYWORD_MODE", "multilingual") == "multilingual"


def vector_norm(vector: object, width: int) -> float:
    if (not isinstance(vector, list) or not 1 <= width <= 8192 or len(vector) != width
        or any(type(value) not in (int, float) for value in vector)):
        raise ValueError("Invalid embedding vector")
    norm = math.hypot(*vector)
    if not math.isfinite(norm) or not norm:
        raise ValueError("Invalid embedding norm")
    return norm


def rank(rows: Sequence[T], vector: list[float], question: str, *, strategy: str, candidates: int) -> list[T]:
    width = len(vector)
    query_norm = vector_norm(vector, width)
    unit_query = [value / query_norm for value in vector]

    def distance(index: int) -> float:
        stored = json.loads(rows[index]["vector"])
        norm = vector_norm(stored, width)
        if 1e-100 <= norm <= 1e100:
            return -math.sumprod(unit_query, stored) / norm
        # Scale extreme vectors before multiplying to preserve a usable cosine score.
        return -math.fsum(weight * (value / norm) for weight, value in zip(unit_query, stored, strict=True))

    semantic = sorted(range(len(rows)), key=distance)[:candidates]
    if strategy == "vector":
        return [rows[i] for i in semantic]
    multilingual = multilingual_enabled()
    query_terms = keyword_terms(question, multilingual)
    matches = [(i, keyword_match(query_terms, keyword_terms(row["content"], multilingual))) for i, row in enumerate(rows)]
    keyword = [i for i, score in sorted(matches, key=lambda match: -match[1])[:candidates] if score]
    scores: dict[int, float] = {}
    for ranking in (semantic, keyword):
        for position, index in enumerate(ranking, start=1):
            scores[index] = scores.get(index, 0) + 1 / (60 + position)
    return [rows[i] for i in sorted(scores, key=lambda i: -scores[i])[:candidates]]


def context(rows: Iterable[T], *, limit: int, char_budget: int, diverse: bool = False) -> list[T]:
    rows = list(rows)
    if diverse:
        first = {}
        remaining = []
        for row in rows:
            if row["document"] in first:
                remaining.append(row)
            else:
                first[row["document"]] = row
        rows = [*first.values(), *remaining]
    selected = []
    seen = set()
    for row in rows:
        text = row["content"]
        key = (row["document"], re.sub(r"\s+", " ", text).strip().casefold())
        if key in seen or len(text) > char_budget:
            continue
        selected.append(row)
        seen.add(key)
        char_budget -= len(text)
        if len(selected) >= limit:
            break
    return selected


def corrective_context(
    rows: Sequence[T], initial: list[T], question: str, query: str, *,
    limit: int, char_budget: int, diverse: bool, screen: bool, max_rows: int, budget_ms: int,
) -> tuple[list[T], Correction]:
    """Retry once using lexical evidence from the same authorized candidate pool."""
    def identifiers(text: str) -> set[str]:
        return set(_IDENTIFIER.findall(normalized_text(text)))

    required = identifiers(question)

    def sufficient(passages: list[T]) -> bool:
        return bool(passages) and (not required or required <= {
            identifier for row in passages for identifier in identifiers(row["content"])
        })

    if sufficient(initial):
        return initial, "not_needed"
    if len(rows) > max_rows:
        return [], "budget_exhausted"

    deadline = time.monotonic() + budget_ms / 1000
    multilingual = multilingual_enabled()
    query_terms = keyword_terms(query, multilingual)
    matches = []
    for row in rows:
        if time.monotonic() >= deadline:
            return [], "budget_exhausted"
        text = row["content"]
        if len(text) > char_budget or (screen and instruction_like(text)):
            continue
        ids = len(required & identifiers(text)) if required else 0
        if required and not ids:
            continue
        score = keyword_match(query_terms, keyword_terms(text, multilingual))
        if ids or score:
            matches.append((ids, score, row))

    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
    corrected = context((row for _, _, row in matches), limit=limit, char_budget=char_budget, diverse=diverse)
    if time.monotonic() >= deadline:
        return [], "budget_exhausted"
    if not sufficient(corrected):
        return [], "insufficient"
    return corrected, "recovered"

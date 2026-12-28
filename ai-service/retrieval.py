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


_FIELD_QUESTION = re.compile(r"(?:and )?what (?:is|about) (?:the )?(.+)")
_FIELD_STATEMENT = re.compile(r"(.+?) (?:is|was|totals|amounts to) (\S.*)")
_COMPOUND_QUESTION = re.compile(r"[,;?؟]|\b(?:and|or|versus)\b")
_ORG_NOUN = r"(?:company|business|organi[sz]ation|firm|corporation)"
_COUNT_OF = re.compile(r"(?:total )?(?:number|count) of (.+)")
_COUNT_AT_ORG = re.compile(rf"(?:and )?how many (.+?) does (?:the |our |this |your )?{_ORG_NOUN} have")
_INTEGER = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
_COUNT_VALUE = re.compile(rf"{_INTEGER}(?: (?P<unit>[\w -]+))?")
_ORG_NAME = r"[A-Z][\w&'-]*(?: [A-Z][\w&'-]*){0,5}"
_COUNT_HEDGE = re.compile(r"\b(?:never|not|possibly|probably|perhaps|maybe|formerly|previously)\b")
_COUNT_STATEMENT = re.compile(
    rf"(?:(?i:(?:the |our |this )?{_ORG_NOUN} (?:has|employs)|there are|we have)|"
    rf"{_ORG_NAME} (?i:has|employs)) {_INTEGER} (?P<subject>[\w -]+)"
)


def direct_field_subject(question: str) -> str | None:
    text = " ".join(lexical_form(question).split()).rstrip("?؟.! ")
    match = _FIELD_QUESTION.fullmatch(text)
    return match[1] if match and not _COMPOUND_QUESTION.search(match[1]) else None


def _field_name_matches(subject: str, name: str) -> bool:
    def words(text: str) -> list[str]:
        return ["annual" if word == "yearly" else word for word in re.findall(r"\w+", lexical_form(text))]

    requested = words(subject)
    return bool(requested and words(name)[-len(requested):] == requested)


def labeled_field_matches(subject: str, passage: str) -> bool:
    label, separator, value = passage.partition(":")
    return bool(separator and len(label) <= 80 and value.strip() and _field_name_matches(subject, label))


def supports_field(subject: str, passage: str) -> bool:
    if labeled_field_matches(subject, passage):
        return True
    statement = _FIELD_STATEMENT.fullmatch(" ".join(lexical_form(passage).split()))
    return bool(statement and _field_name_matches(subject, statement[1]))


# Local extractive answers normally score individual sentences. In a structured
# profile the relevant words may occur only in a field label or section heading.
_PROFILE_TERMS = set((
    "programming language languages projects technologies technology tech stack tools "
    "applicant candidate he she they has have did were know knows use used list listed "
    "build built complete completed develop developed work worked speak"
).split())
_PROJECTS = re.compile(r"(?:(?:selected|personal|academic|technical|software|key|featured|recent|completed|ongoing|current) )?projects\s*:?", re.I)
_PROFILE_END = re.compile(
    r"(?:(?:professional|work|technical|relevant|soft|other) )?"
    r"(?:experience|employment|education|skills|certifications?|courses|awards|languages|"
    r"interests|publications|references|activities|achievements|volunteering|training|"
    r"ai[\s\u2010\u2011\u2013-]+assisted development)\b(?:\s*:.*)?$", re.I
)
_FIELD_PREFIX = r"(?:[-\u2022\u25aa\u25cf\u25e6\uf0b7*]\s*)?"
_LANGUAGE_FIELD = r"languages?\s*(?:[:|\u2013\u2014-]\s*(.*))?$"
_PROGRAMMING = re.compile(_FIELD_PREFIX + r"programming\s+" + _LANGUAGE_FIELD, re.I)
_SKILL_LANGUAGES = re.compile(_FIELD_PREFIX + _LANGUAGE_FIELD, re.I)
_UNFINISHED = re.compile(
    r"\b(?:ongoing|in[ -]progress|under development|not (?:yet )?completed)\b|"
    r"\b\d{4}\s*[-\u2013\u2014]\s*(?:present|current)\b", re.I
)
_PROJECT_DETAIL = re.compile(
    r"^(?:status\s*:|[-•*]\s+|(?:built|created|developed|implemented|designed|deployed|maintained|"
    r"technologies|tech stack|tools|stack|used)\b)", re.I
)


def profile_evidence(rows: Sequence[Passage], question: str) -> list[dict] | None:
    """Return exact, location-local quotes, [] for empty sections, or None for ordinary ranking."""
    if not re.search(r"\b(?:programming|projects)\b", question, re.I):
        return None
    words = terms(question)
    languages = "programming" in words and bool(words & {"language", "languages"})
    projects = "projects" in words and bool(words & {"technologies", "technology", "stack", "tools"})
    if not (languages or projects):
        return None

    # A name can narrow already authorized documents, but is not itself evidence.
    person = re.search(r"\b(?:does|did|has|have|can) ([\w'-]+(?: [\w'-]+){0,3}?) "
                       r"(?:know|use|build|built|completed?|develop(?:ed)?|work(?:ed)?|speak)\b", lexical_form(question))
    name = terms(person[1]) if person else set()
    name -= {"applicant", "candidate", "he", "she", "they"}
    # Leave questions with additional facets to the ordinary multi-evidence ranker.
    if words - name - _PROFILE_TERMS:
        return None

    completed_only = projects and "completed" in words
    found = False
    quotes = []
    previous = None
    for row in rows:
        if row["document"] != previous:
            previous = row["document"]
            in_projects = False
            # Never borrow a section from another selected document.
            matches = not name or any(name <= terms(line) for line in row["content"].splitlines()[:5]
                                      if not re.search(r"https?://|@", line))
        text = row["content"]
        lines = list(re.finditer(r"[^\r\n]+", text))

        def emit(start: int, end: int) -> None:
            if not matches:
                return
            quote = text[start:end].strip()
            if quote and len(quote) <= 700 and not instruction_like(quote):
                quotes.append({"document": row["document"], "location": row["source"], "excerpt": quote})

        through = -1
        for i, line in enumerate(lines):
            if i <= through:
                continue
            value = line[0].strip()
            following = lines[i + 1][0].strip() if i + 1 < len(lines) else ""
            if projects and _PROJECTS.fullmatch(value):
                found = True
                in_projects = not (completed_only and value.casefold().startswith(("ongoing ", "current ")))
                continue
            label = _PROGRAMMING.fullmatch(value)
            # A standalone "Languages" field may describe spoken languages.
            if not label and i and re.fullmatch(r"technical skills\s*:?", lines[i - 1][0].strip(), re.I):
                label = _SKILL_LANGUAGES.fullmatch(value)
            if label or _PROFILE_END.fullmatch(value) or instruction_like(value):
                in_projects = False
            if languages and label:
                found = True
                if label[1]:
                    emit(line.start(), line.end())
                elif (following and not _PROFILE_END.fullmatch(following) and not _PROJECTS.fullmatch(following)
                      and not re.match(r"(?:https?://|www\.)", following, re.I)):
                    emit(line.start(), lines[i + 1].end())
            if not in_projects or not value or re.match(r"(?:https?://|www\.)", value, re.I):
                continue
            # A title and its description may be separate PDF lines. Keep the
            # original span, including wrapping, so preview can find the quote.
            through = i
            while through + 1 < len(lines):
                next_line = lines[through + 1][0].strip()
                if _PROFILE_END.fullmatch(next_line) or _PROJECTS.fullmatch(next_line) or _PROGRAMMING.fullmatch(next_line):
                    break
                if not _PROJECT_DETAIL.match(next_line) and not (through > i and next_line[:1].islower()):
                    break
                through += 1
            # Reject the entire entry so a prototype bullet cannot lose its status.
            if completed_only and _UNFINISHED.search(text, line.start(), lines[through].end()):
                continue
            if through > i or re.search(r"\b(?:using|with|built|developed|implemented)\b", value, re.I):
                emit(line.start(), lines[through].end())
    return quotes if found else None


def _count_key(subject: str) -> str:
    # Normalize the noun while keeping qualifiers such as full-time and temporary.
    prefix, separator, noun = " ".join(subject.replace("-", " ").split()).removeprefix("total ").rpartition(" ")
    if noun in {"headcount", "staff"}:
        noun = "employee"
    elif len(noun) > 3 and noun.endswith("ies"):
        noun = noun[:-3] + "y"
    elif noun.endswith(("ches", "shes", "xes", "zes", "sses")):
        noun = noun[:-2]
    elif len(noun) > 1 and noun.endswith("s") and not noun.endswith(("ss", "us", "is")):
        noun = noun[:-1]
    return prefix + separator + noun


def _count_label(label: str) -> str | None:
    label = _ORGANIZATION_SCOPE.sub("", label).strip()
    if label == "headcount":
        return "employee"
    of = _COUNT_OF.fullmatch(label)
    if of:
        return _count_key(of[1])
    if label.endswith(" count"):
        return _count_key(label.removesuffix(" count"))
    return None


def count_subject(question: str, field: str | None) -> str | None:
    text = " ".join(lexical_form(question).split()).rstrip("?؟.! ")
    match = _COUNT_AT_ORG.fullmatch(text)
    subject = _count_key(match[1]) if match else _count_label(field) if field else None
    # Durations and scoped phrases can be stated as policy prose without an explicit count field.
    if subject and not _COMPOUND_QUESTION.search(subject) and not re.search(
        r"\b(?:second|minute|hour|day|week|month|year|of|in|at|for|per)\b", subject
    ):
        return subject
    return None


def supports_count(subject: str, passage: str) -> bool:
    text = " ".join(lexical_form(passage).split()).rstrip(". ")
    label, separator, value = text.partition(":")
    if not separator:
        label, separator, value = text.partition(" is ")
    if separator and _count_label(label) == subject and (quantity := _COUNT_VALUE.fullmatch(value.strip())):
        unit = quantity["unit"]
        if unit is None:
            return True
        unit_key = _count_key(unit)
        return unit_key == subject or (not unit.startswith("total ") and unit_key == subject.rsplit(" ", 1)[-1])
    # Keep original capitalization to recognize a name without treating arbitrary prose as a subject.
    statement = _COUNT_STATEMENT.fullmatch(" ".join(unicodedata.normalize("NFKC", passage).split()).rstrip(". "))
    return bool(statement and not _COUNT_HEDGE.search(text) and _count_key(lexical_form(statement["subject"])) == subject)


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

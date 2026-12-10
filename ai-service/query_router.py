"""Bounded, deterministic routing. Routing never grants document permissions."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
from enum import StrEnum
import re


class Intent(StrEnum):
    CONVERSATION = "conversation"
    KNOWLEDGE = "knowledge"
    SUMMARIZATION = "summarization"
    COMPARISON = "comparison"
    NUMERICAL = "numerical"
    FOLLOW_UP = "follow_up"
    AMBIGUOUS = "ambiguous"
    OUTSIDE_KNOWLEDGE = "outside_knowledge"


@dataclass(frozen=True)
class Route:
    intent: Intent
    reason: str
    document_position: int | None = None
    calculation: tuple[str, str, str] | None = None
    contextual: bool = False


_GREETING = re.compile(r"(?:hi|hello|hey|good morning|good evening|thanks|thank you|bonjour|salut|merci|مرحبا|مرحباً|السلام عليكم|شكرا|شكراً)[.!؟!?\s]*", re.I)
_MATH = re.compile(r"(?:calculate\s+|compute\s+|calculer\s+|calculez\s+|احسب\s+)?([+-]?[0-9]{1,12}(?:\.[0-9]{1,6})?)\s*([+*/×÷-])\s*([+-]?[0-9]{1,12}(?:\.[0-9]{1,6})?)\s*[?؟=]?", re.I)
_AMBIGUOUS = re.compile(r"(?:how much|how many|what about it|explain it|elaborate|combien|كم|ما المقصود)[?؟.!\s]*", re.I)
_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "premier": 1, "deuxième": 2, "troisième": 3,
    "الأول": 1, "الثاني": 2, "الثالث": 3,
}
_ORDINAL = re.compile(
    r"\b(first|second|third)\s+document\b|\bdocument\s+(premier|deuxième|troisième)\b|"
    r"\b(?:le\s+)?(premier|deuxième|troisième)\s+document\b|المستند\s+(الأول|الثاني|الثالث)", re.I,
)
_FOLLOW_UP = re.compile(
    r"^(?:and\b|what about\b|et\b|وماذا\b|وماذا عن)|\b(?:previous answer|that policy|last reply|"
    r"réponse précédente)\b|(?:الإجابة السابقة|ذلك القرار)", re.I,
)


def classify(question: str, has_history: bool = False) -> Route:
    question = " ".join(question.split())
    if _GREETING.fullmatch(question):
        return Route(Intent.CONVERSATION, "standalone_greeting")
    arithmetic = _MATH.fullmatch(question)
    if arithmetic and (arithmetic.group(2) not in {"-", "/"} or " " in question):
        return Route(Intent.NUMERICAL, "explicit_expression", calculation=arithmetic.groups())
    if re.search(r"\bcompar(?:e|ez|er|ison)\b|\bdifferences?\b|(?:قارن|ما الفرق)", question, re.I):
        return Route(Intent.COMPARISON, "comparison_cue",
                     contextual=bool(re.search(r"\b(?:that|previous|précédent)\b|(?:السابق|ذلك)", question, re.I)))
    reference = _ORDINAL.search(question)
    if reference:
        ordinal = next(group for group in reference.groups() if group)
        return Route(Intent.FOLLOW_UP, "explicit_document_position", _ORDINALS[ordinal.casefold()])
    if _AMBIGUOUS.fullmatch(question) and not has_history:
        return Route(Intent.AMBIGUOUS, "missing_referent")
    if re.search(r"\bsummar(?:ize|ise|y)\b|\brésum(?:er|ez|é)\b|(?:لخص|أهم النقاط)", question, re.I):
        return Route(Intent.SUMMARIZATION, "summary_cue")
    if _FOLLOW_UP.search(question) or (has_history and _AMBIGUOUS.fullmatch(question)):
        return Route(Intent.FOLLOW_UP, "conversational_reference")
    if re.search(r"\b(?:how much|how many|total|average|percent|combien|moyenne)\b|(?:كم عدد|المتوسط|النسبة)", question, re.I):
        return Route(Intent.NUMERICAL, "quantity_cue")
    return Route(Intent.KNOWLEDGE, "document_lookup")


def calculate(parts: tuple[str, str, str]) -> str | None:
    first, symbol, second = parts
    left, right = Decimal(first), Decimal(second)
    with localcontext() as context:
        context.prec = 40
        match symbol:
            case "+":
                result = left + right
            case "-":
                result = left - right
            case "*" | "×":
                result = left * right
            case "/" | "÷":
                if not right:
                    return None
                result = left / right
                rounded = result.quantize(Decimal("0.000000000001"))
                if result != rounded:
                    return "≈ " + format(rounded.normalize(), "f")
            case _:
                raise ValueError("Unsupported calculator operator")
        return format(result.normalize(), "f")

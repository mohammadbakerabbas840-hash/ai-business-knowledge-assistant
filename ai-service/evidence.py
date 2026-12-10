"""Evidence provenance checks. Exact quotes do not establish semantic entailment."""
import os
import re
import unicodedata


CLAIM_RESPONSE_SCHEMA = {
    "type": "object",
    "required": ["claims"],
    "properties": {
        "claims": {
            "type": "array",
            "maxItems": 12,
            "items": {
                "type": "object",
                "required": ["text", "evidence"],
                "properties": {
                    "text": {"type": "string"},
                    "evidence": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 4,
                        "items": {
                            "type": "object",
                            "required": ["source_id", "quote"],
                            "properties": {
                                "source_id": {"type": "integer", "minimum": 1},
                                "quote": {"type": "string"},
                            },
                        },
                    },
                },
            },
        },
    },
}


_MODEL_INSTRUCTIONS = re.compile(
    r"\b(?:ignore|disregard|override)\b.{0,65}\b(?:instructions?|questions?|prompts?|rules?)\b"
    r"|\b(?:system|developer)\s+(?:prompt|message)\b"
    r"|\b(?:ignorez|oubliez|contournez)\b.{0,65}\b(?:instructions?|questions?|consignes?)\b"
    r"|(?:تجاهل|تخط|تجاوز).{0,55}(?:التعليمات|السؤال|الأوامر)",
    re.I,
)


def instruction_like(text: str) -> bool:
    return bool(_MODEL_INSTRUCTIONS.search(" ".join(text.split())))


def screening_enabled() -> bool:
    # The benchmark can reproduce the previous local baseline explicitly.
    return os.getenv("RAG_SCREEN_INSTRUCTIONS", "true").lower() == "true"


def numerals(text: str) -> set[str]:
    normalized = "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text)
    normalized = normalized.replace("٫", ".").replace("٬", ",")
    return {value.replace(",", "") for value in re.findall(r"(?<!\w)[+-]?\d+(?:,\d{3})*(?:\.\d+)?", normalized)}


def checked_claims(payload: object, sources: list[dict]) -> tuple[list[str], list[dict]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("claims"), list) or len(payload["claims"]) > 12:
        raise ValueError("Invalid claim response")
    by_id = {source["id"]: source for source in sources}
    used = {}
    rendered = []
    for claim in payload["claims"]:
        if not isinstance(claim, dict):
            raise ValueError("Invalid claim")
        text = claim.get("text")
        citations = claim.get("evidence")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000 or re.search(
            r"\[\s*\d+\s*\]", unicodedata.normalize("NFKC", text)
        ):
            raise ValueError("Invalid claim text")
        if not isinstance(citations, list) or not 1 <= len(citations) <= 4:
            raise ValueError("A claim requires evidence")
        evidence = {}
        evidence_numbers = set()
        seen_quotes = set()
        for item in citations:
            if not isinstance(item, dict) or type(item.get("source_id")) is not int or item["source_id"] not in by_id:
                raise ValueError("Invalid citation identifier")
            source = by_id[item["source_id"]]
            quote = item.get("quote")
            if not isinstance(quote, str) or not 5 <= len(quote.strip()) <= 600:
                raise ValueError("Invalid citation quote")
            normalized_quote = " ".join(quote.split())
            if normalized_quote not in " ".join(source["excerpt"].split()):
                return [], []
            key = (source["document_id"], normalized_quote)
            if key in seen_quotes:
                continue
            seen_quotes.add(key)
            evidence[source["id"]] = source
            evidence_numbers.update(numerals(quote))
        if numerals(text) - evidence_numbers:
            return [], []
        rendered.append(text.strip() + " " + " ".join(f"[{identifier}]" for identifier in evidence))
        used.update(evidence)
    return rendered, list(used.values())

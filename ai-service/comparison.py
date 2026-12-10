"""Compare ordered indexed passages without a provider or inferred facts."""
from decimal import Decimal, localcontext
from difflib import SequenceMatcher
import re

MAX_CHANGES = 24
PREVIEW_PER_SIDE = 2
PREVIEW_LENGTH = 900
NUMBER = re.compile(r"(?<![\w.,])[+-]?\d{1,18}(?:[.٫]\d{1,9})?(?![\w,]|\.\d)")


def text_key(text: str) -> str:
    return " ".join(text.split())


def numeric_change(before: str, after: str) -> dict[str, str] | None:
    old = list(NUMBER.finditer(before))
    new = list(NUMBER.finditer(after))
    if len(old) != 1 or len(new) != 1 or NUMBER.sub("{number}", before) != NUMBER.sub("{number}", after):
        return None
    left, right = old[0].group(), new[0].group()
    with localcontext() as context:
        context.prec = 40
        difference = Decimal(right.replace("٫", ".")) - Decimal(left.replace("٫", "."))
        if difference == 0:
            return None
        return {"before": left, "after": right, "delta": format(difference.normalize(), "f")}


def excerpts(rows) -> list[dict]:
    return [{"location": row["source"], "position": row["position"] + 1,
             "text": row["content"][:PREVIEW_LENGTH], "truncated": len(row["content"]) > PREVIEW_LENGTH}
            for row in rows[:PREVIEW_PER_SIDE]]


def compare_documents(document_ids: list[str], rows) -> dict:
    grouped = {document: [] for document in document_ids}
    for row in rows:
        grouped[row["document"]].append(row)
    baseline, *targets = document_ids
    baseline_rows = grouped[baseline]
    old_keys = [text_key(row["content"]) for row in baseline_rows]
    labels = {"insert": "added", "delete": "removed", "replace": "modified"}
    result = []
    for target in targets:
        target_rows = grouped[target]
        matcher = SequenceMatcher(None, old_keys, [text_key(row["content"]) for row in target_rows], autojunk=False)
        changes = []
        counts = {"added": 0, "removed": 0, "modified": 0}
        for operation, start_old, end_old, start_new, end_new in matcher.get_opcodes():
            if operation == "equal":
                continue
            kind = labels[operation]
            counts[kind] += 1
            if len(changes) >= MAX_CHANGES:
                continue
            before = baseline_rows[start_old:end_old]
            after = target_rows[start_new:end_new]
            delta = numeric_change(text_key(before[0]["content"]), text_key(after[0]["content"])) if (
                kind == "modified" and len(before) == len(after) == 1
            ) else None
            changes.append({"kind": kind, "before": excerpts(before), "after": excerpts(after),
                            "before_count": len(before), "after_count": len(after), "numeric_change": delta})
        result.append({"document_id": target, "counts": counts, "changes": changes,
                       "omitted_changes": sum(counts.values()) - len(changes)})
    return {"baseline_id": baseline, "comparisons": result}

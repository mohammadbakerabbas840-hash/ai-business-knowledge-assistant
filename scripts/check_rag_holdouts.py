"""Gate the preserved extractive holdouts with experimental expansion disabled."""
import argparse
import json
from pathlib import Path

from benchmark import ROOT
from benchmark_generalization import evaluate

HOLDOUTS = (
    "rag-authority-and-ownership-holdout",
    "rag-evidence-sufficiency-holdout",
    "rag-generalization-v1",
    "rag-identity-absence-holdout",
    "rag-leave-approval-holdout",
    "rag-paraphrase-generalization-v2",
    "rag-paraphrase-holdout",
    "rag-policy-authority-holdout",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    failed = False
    for name in HOLDOUTS:
        data = json.loads((ROOT / "samples" / f"{name}.json").read_text(encoding="utf-8"))
        report = evaluate(data, "adaptive", paraphrase=False)
        (args.output / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        count = len(report["cases"])
        print(f"{name}: {report['passed']}/{count} correct, {report['unsupported_answer_count']} unsupported answers")
        failed |= not count or report["passed"] != count or bool(
            report["unsupported_answer_count"] or report["unattributed_excerpt_count"]
        )
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

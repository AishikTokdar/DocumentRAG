"""Opt-in live semantic grounding evaluation on the labeled synthetic fixture.

Calls configured free-tier providers. Never prints credentials or private documents.
Run: python scripts/evaluate_grounding.py --live --output grounding-results.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.evidence import OMITTED_PASSAGE
from app.services.llm_service import LLMService
from langchain_core.documents import Document


def run(model=None):
    fixture = json.loads((ROOT / "backend/tests/fixtures/grounding_quality_cases.json").read_text(encoding="utf-8"))
    docs = [Document(page_content=text, metadata={"source_file": f"fixture-{index}.pdf"})
            for index, text in enumerate(fixture["passages"], 1)]
    models = LLMService.get_available_models()
    selected = model or next((item["id"] for item in models if item.get("is_available") and item.get("provider") == "groq"), None)
    rows = []
    for hybrid in (False, True):
        service = LLMService()
        for case in fixture["cases"]:
            warnings = []
            start = time.monotonic()
            answer = service._semantic_check(case["claim"], docs, hybrid, selected,
                                             start + service.settings.llm_request_deadline_seconds, warnings)
            accepted = OMITTED_PASSAGE not in answer
            row = {"id": case["id"], "mode": "hybrid" if hybrid else "strict", "expected_supported": case["supported"],
                   "accepted": accepted, "correct": accepted == case["supported"], "warnings": warnings,
                   "seconds": round(time.monotonic() - start, 3)}
            rows.append(row)
            print(row["mode"], row["id"], "PASS" if row["correct"] else "FAIL", flush=True)
    positives = [row for row in rows if row["expected_supported"]]
    negatives = [row for row in rows if not row["expected_supported"]]
    return {"scope": fixture["description"], "model_requested": selected,
            "supported_claim_retention": sum(row["accepted"] for row in positives) / len(positives),
            "unsupported_claim_rejection": sum(not row["accepted"] for row in negatives) / len(negatives), "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Required acknowledgement that configured LLM APIs will be called")
    parser.add_argument("--model")
    parser.add_argument("--output", type=Path, default=Path("grounding-results.json"))
    args = parser.parse_args()
    if not args.live:
        parser.error("Use --live to run the provider-backed evaluation")
    result = run(args.model)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print({key: value for key, value in result.items() if key != "cases"})
    raise SystemExit(0 if all(row["correct"] for row in result["cases"]) else 1)

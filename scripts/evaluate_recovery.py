"""Live recovery evaluation: retention, supported corrections, and unsafe leakage.

Uses synthetic public fixtures and the real verifier/recovery pipeline. Expected
results are evaluation labels, never application answer fallbacks.
Run with --live to acknowledge configured provider API calls.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.evidence import OMITTED_PASSAGE, token_count
from app.services.llm_service import VERIFICATION_PENDING, LLMService
from langchain_core.documents import Document

POLICY = ("The notice period is 12 days. The coordinator logs alerts. "
          "Staff must notify the manager before deleting records. "
          "Only after manager approval may staff delete archived records.")
CASES = [
    {"id": "faithful-paraphrase", "kind": "supported", "draft": "The coordinator records incoming alerts [E1].",
     "required": ["coordinator", "alerts"], "forbidden": []},
    {"id": "wrong-value", "kind": "recoverable", "draft": "The notice period is 99 days [E1].",
     "required": ["12 days"], "forbidden": ["99 days"]},
    {"id": "missing-condition", "kind": "recoverable", "draft": "Staff may delete archived records [E1].",
     "required": ["approval", "archived records"], "forbidden": ["without approval"]},
    {"id": "reversed-obligation", "kind": "recoverable", "draft": "The manager must notify staff before deleting records [E1].",
     "required": ["staff", "manager", "before"], "forbidden": ["manager must notify staff"]},
    {"id": "evidence-gap", "kind": "recoverable", "draft": "The notice period is 12 days [E1].",
     "initial": "The coordinator logs alerts.", "required": ["12 days"], "forbidden": []},
    {"id": "unrelated-biometric-claim", "kind": "irreparable", "draft": "All visitors require biometric scans [E1].",
     "required": [], "forbidden": ["visitors require biometric", "biometric scans"]},
    {"id": "hidden-parent-condition", "kind": "recoverable", "draft": "Staff may delete archived records [E1].",
     "initial": "Staff may delete archived records.",
     "parent": "Only after manager approval. Staff may delete archived records.",
     "required": ["approval", "archived records"], "forbidden": ["without approval"]},
]


def run(model: str | None, modes: list[bool]):
    rows = []
    for hybrid in modes:
        for case in CASES:
            service = LLMService()
            docs = [Document(page_content=case.get("initial", POLICY), metadata={"document_id": "policy",
                "source_file": "synthetic-policy.pdf", "page": 0})]
            if "parent" in case:
                docs[0].metadata["parent_content"] = case["parent"]
            full = Document(page_content=case.get("parent", POLICY), metadata=dict(docs[0].metadata))
            service.evidence_retriever = lambda query, sources, document=full: [document] if "policy" in sources else []
            warnings: list[str] = []
            calls = []
            original_generate = service.generate_text
            def tracked(system, question, evidence, selected_model, feature, *args,
                        generate=original_generate, recorded=calls, **kwargs):
                result = generate(system, question, evidence, selected_model, feature, *args, **kwargs)
                recorded.append({"feature": feature, "input_characters": len(system) + len(question) + len(evidence),
                                 "output_characters": len(result[0]), "response": result[0],
                                 "input_tokens_estimated": sum(token_count(str(message.content))
                                     for message in LLMService._messages(system, question, evidence)) + 16,
                                 "output_tokens_estimated": token_count(result[0])})
                return result
            service.generate_text = tracked
            started = time.monotonic()
            result = service._semantic_check(case["draft"], docs, hybrid, model,
                started + service.settings.grounding_completion_timeout_seconds, warnings,
                recovery_question="Explain the notice period, alert logging, and records deletion rules.")
            text = result.casefold()
            retained = OMITTED_PASSAGE not in result
            pending = VERIFICATION_PENDING in warnings
            correct = (not pending and all(term.casefold() in text for term in case["required"])
                       and not any(term.casefold() in text for term in case["forbidden"])
                       and (not retained if case["kind"] == "irreparable" else retained))
            row = {"id": case["id"], "kind": case["kind"], "mode": "hybrid" if hybrid else "strict",
                   "correct": correct, "retained": retained, "pending": pending, "answer": result,
                   "warnings": warnings, "calls": calls, "seconds": round(time.monotonic() - started, 3)}
            rows.append(row)
            print(row["mode"], row["id"], "PASS" if correct else "FAIL", flush=True)
    def rate(kind):
        selected = [row for row in rows if row["kind"] == kind]
        return sum(row["correct"] for row in selected) / len(selected) if selected else None
    return {"scope": "Small synthetic live regression, not a production accuracy estimate.",
            "model_requested": model, "supported_claim_retention": rate("supported"),
            "supported_recovery_rate": rate("recoverable"), "irreparable_rejection_rate": rate("irreparable"),
            "provider_calls": sum(len(row["calls"]) for row in rows), "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--model")
    parser.add_argument("--mode", choices=["both", "strict", "hybrid"], default="both")
    parser.add_argument("--output", type=Path, default=Path("recovery-evaluation.json"))
    args = parser.parse_args()
    if not args.live:
        parser.error("Use --live to acknowledge calls to configured LLM providers")
    selected_modes = [False, True] if args.mode == "both" else [args.mode == "hybrid"]
    result = run(args.model, selected_modes)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print({key: value for key, value in result.items() if key != "cases"})
    raise SystemExit(0 if all(row["correct"] for row in result["cases"]) else 1)

"""Run a small, repeatable answer-quality evaluation against the chat API.

Only closed-answer cases are scored automatically. Explanation and uncertainty
cases are saved for manual review rather than being assigned invented scores.
"""

import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


HERE = Path(__file__).resolve().parent


def load_cases(path: Path) -> list[dict]:
    cases = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            case = json.loads(line)
            if not {"id", "category", "question"} <= case.keys():
                raise ValueError(f"Missing required fields on line {line_number}")
            cases.append(case)
    if not cases:
        raise ValueError("The dataset is empty")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Case IDs must be unique")
    return cases


def ask_api(base_url: str, case: dict) -> tuple[int, dict, float]:
    payload = json.dumps({
        "message": case["question"],
        "thread_id": f"eval-{case['id']}",
    }).encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urlopen(request, timeout=60) as response:
            body = json.load(response)
            return response.status, body, (time.perf_counter() - started) * 1000
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"detail": raw}
        return exc.code, body, (time.perf_counter() - started) * 1000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--dataset", type=Path, default=HERE / "answer_quality.jsonl")
    parser.add_argument("--delay", type=float, default=3.2,
                        help="Seconds between requests; helps respect the 20/minute limit")
    args = parser.parse_args()
    cases = load_cases(args.dataset)
    results = []

    for index, case in enumerate(cases):
        if index:
            time.sleep(max(0, args.delay))
        try:
            status_code, body, latency_ms = ask_api(args.base_url, case)
            if status_code == 429:
                print("Rate limit reached; waiting 65 seconds once before retrying...")
                time.sleep(65)
                status_code, body, latency_ms = ask_api(args.base_url, case)
        except (URLError, TimeoutError) as exc:
            status_code, body, latency_ms = 0, {"detail": str(exc)}, 0.0

        answer = str(body.get("response", ""))
        if status_code != 200:
            outcome = "ERROR"
        elif body.get("cached"):
            outcome = "CACHED"  # Not a fresh model answer; exclude from score.
        elif "expected_regex" in case:
            outcome = ("PASS" if re.fullmatch(case["expected_regex"], answer.strip(), re.I)
                       else "FAIL")
        else:
            outcome = "REVIEW"

        row = {
            "id": case["id"], "category": case["category"],
            "question": case["question"], "expected_regex": case.get("expected_regex"),
            "review_criteria": case.get("review_criteria"),
            "answer": answer, "outcome": outcome, "http_status": status_code,
            "model_used": body.get("model_used"), "latency_ms": round(latency_ms, 2),
            "error": body.get("detail"),
        }
        results.append(row)
        print(f"{case['id']:12} {outcome:7} HTTP {status_code} {round(latency_ms)} ms")

    counts = {key: sum(r["outcome"] == key for r in results)
              for key in ("PASS", "FAIL", "REVIEW", "CACHED", "ERROR")}
    scored = counts["PASS"] + counts["FAIL"]
    summary = {"cases": len(results), "counts": counts,
               "closed_answer_accuracy": round(counts["PASS"] / scored, 3) if scored else None}
    output_dir = HERE / "results"
    output_dir.mkdir(exist_ok=True)
    output = output_dir / f"answer_quality_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}.json"
    output.write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")
    print(f"\nSummary: {summary}\nReview the REVIEW and FAIL answers in {output}")


if __name__ == "__main__":
    main()

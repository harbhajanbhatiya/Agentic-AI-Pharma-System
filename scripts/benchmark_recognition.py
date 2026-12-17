"""Measure recognition on a private JSONL manifest. Prints aggregates only."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from time import perf_counter, process_time

from app.services.prescription_ocr_service import extract_prescription_text
from app.services.speech_service import transcribe_audio


def edits(left, right):
    row = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        previous, row = row, [i]
        for j, b in enumerate(right, 1):
            row.append(min(row[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b)))
    return row[-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    totals = defaultdict(lambda: defaultdict(float))
    for line in args.manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        path = args.manifest.parent / row["file"]
        started, cpu = perf_counter(), process_time()
        if row["mode"] == "voice":
            result = transcribe_audio(path.read_bytes(), row["language"])
            observed, suggestions = result["text"], result["medicine_suggestions"]
        else:
            result = extract_prescription_text(path, row["media_type"])
            observed = result["original_text"]
            suggestions = [line["medicine_suggestion"] for line in result["lines"] if "medicine_suggestion" in line]
        group = totals[f'{row["mode"]}/{row.get("language", "en")}']
        group["count"] += 1
        group["seconds"] += perf_counter() - started
        group["cpu_seconds"] += process_time() - cpu
        expected, observed = (" ".join(value.casefold().split()) for value in (row["text"], observed))
        group["char_errors"] += edits(expected, observed)
        group["chars"] += len(expected)
        group["word_errors"] += edits(expected.split(), observed.split())
        group["words"] += len(expected.split())
        if "product_id" in row:
            candidates = [candidate for s in suggestions for candidate in
                          [s["best_candidate"], *s["alternatives"]] if candidate]
            picked = [item["product_id"] for item in candidates]
            group["labelled"] += 1
            group["top1"] += bool(picked and picked[0] == row["product_id"])
            group["top3"] += row["product_id"] in picked[:3]
            group["wrong_first_suggestion"] += bool(picked and picked[0] != row["product_id"])
            group["clarification_required"] += not suggestions or any(s["requires_confirmation"] for s in suggestions)
    for key, group in totals.items():
        accuracy = {metric: group[metric] / group["labelled"] for metric in
                    ("top1", "top3", "wrong_first_suggestion", "clarification_required")} if group["labelled"] else {}
        print(key, json.dumps({
            "samples": int(group["count"]),
            "CER": group["char_errors"] / group["chars"] if group["chars"] else None,
            "WER": group["word_errors"] / group["words"] if group["words"] else None,
            "average_seconds": group["seconds"] / group["count"],
            "average_cpu_seconds": group["cpu_seconds"] / group["count"],
            **accuracy,
        }))


if __name__ == "__main__":
    main()

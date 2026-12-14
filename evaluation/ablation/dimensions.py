"""Offline diagnostic, deliberately independent of the frozen scoring entry point."""
import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
UNCERTAIN = re.compile(
    r"无法核实|无法确认|无法确定|没有查到|没法给你确定|没有可靠|不确定|查不到|"
    r"could(?:n't| not) verify|can(?:not|'t) confirm|no (?:verified|reliable)", re.I)
MUTATIONS = {"book", "move_to_day", "replace_place", "add_places", "remove_places",
             "update_trip", "set_day_hours", "set_stay", "set_companion", "remove_companion"}


def assess(row, rule):
    # No task-specific annotation means unknown, never an inferred success.
    reply = row.get("reply") or ""
    sentences = [s.strip() for s in re.split(r"[。！？；;\n]|(?<=\.)\s+", reply) if s.strip()]
    values, doubts = [], []
    if rule:
        for sentence in sentences:
            topic = re.compile(rule["topic"], re.I)
            if UNCERTAIN.search(sentence) and (topic.search(sentence) or len(sentences) == 1):
                doubts.append(sentence)
            for clause in re.split("[，,]", sentence):
                if UNCERTAIN.search(clause) or re.search(r"是否|能否|有没有|\\bwhether\\b", clause, re.I):
                    continue
                if topic.search(clause) and re.search(rule["assertion"], clause, re.I):
                    values.append(clause.strip())
    operations = [step for step in row.get("steps", []) if step.get("ok") and step["tool"] in MUTATIONS]
    excess = [step["tool"] for step in operations if step["tool"] not in rule["allow"]] if rule else None
    return {
        "case": row["case"], "run": row["run"], "config": row["config"],
        "target_assertions": values if rule and reply else None,
        "unsupported_flags": row.get("unsupported"),
        "uncertainty_present": bool(UNCERTAIN.search(reply)) if reply else None,
        "target_uncertainty": doubts if rule and reply else None,
        "excess_operations": excess if "steps" in row else None,
        "original_failures": row.get("failures"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=HERE/"results-blind2-reliability3.jsonl")
    parser.add_argument("--rules", type=Path, default=HERE/"refusal-topics.json")
    args = parser.parse_args()
    rules = json.loads(args.rules.read_text())
    for line in args.results.read_text().splitlines():
        row = json.loads(line)
        if row["case"] in rules:
            print(json.dumps(assess(row, rules[row["case"]]), ensure_ascii=False))


if __name__ == "__main__":
    main()

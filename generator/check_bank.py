"""Check every question of interview_bank.json on the live-table engine (DuckDB, no AI) and print its answer.

    python generator/check_bank.py            # all questions
    python generator/check_bank.py "Swiggy"   # only questions whose topic contains the text

A question needs: topic (<= 24 chars, "<Company> <task>"), ask (the question in Hinglish), pattern, source,
tables (1-3 tables, <= 6 rows, <= 4 columns, realistic data) and lines (the solution, one clause per line;
1-3 CTEs allowed, window functions only inside a CTE).
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "reel"))
import make_reel as M  # noqa: E402


def main():
    want = " ".join(sys.argv[1:]).lower()
    bank = json.load(open(os.path.join(HERE, "interview_bank.json"), encoding="utf-8"))
    seen, bad = set(), 0
    for q in bank:
        if want and want not in q.get("topic", "").lower():
            continue
        topic = q.get("topic", "")
        problems = [k for k in ("topic", "ask", "tables", "lines") if not q.get(k)]
        if len(topic) > 24:
            problems.append("topic longer than 24 chars")
        if topic.lower() in seen:
            problems.append("topic repeated")
        seen.add(topic.lower())
        if not problems:
            v = {"tables": copy.deepcopy(q["tables"]),
                 "lines": [{"code": c, "at": "", "explain": "ye line ka kaam"} for c in q["lines"]]}
            try:
                live = M.live_spec(v)
                steps = live.get("phases") or [live]
                chip = next(e for e in steps[-1]["events"] if e["do"] == "chip")
                print(f"OK   {topic:26} {len(steps)} step(s)  answer {chip['cols']} {chip['rows']}")
                continue
            except Exception as e:  # noqa: BLE001
                problems.append(str(e)[:220])
        bad += 1
        print(f"BAD  {topic:26} {'; '.join(problems)}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

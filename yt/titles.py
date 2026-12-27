"""Plain YouTube titles (user 2026-12-28): the topic first, in the words people search for. No "ka secret? 🤔" hooks, no AI.

    python titles.py        prints the titles of everything that waits for YouTube
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(HERE, "..", "generator", "content")
COMPANY_FROM = 203  # from here the questions carry a real company's name with sample data: never "interview question" (nobody asked it there)

# short names made for the cover -> the full words
FULL = {
    "Bought All Products": "Customers Who Bought All Products", "Highest Avg Salary Dept": "Department With Highest Average Salary",
    "Clustered vs Non-Clust.": "Clustered vs Non-Clustered Index", "Request Accept Rate": "Request Acceptance Rate",
    "Candidate & Super Key": "Candidate Key vs Super Key", "Students & Exams": "Students and Exams",
    "Max Orders per Cust": "Customer With Most Orders", "WHERE vs ON filter": "WHERE vs ON", "Scan vs Seek": "Index Scan vs Index Seek",
    "What is Surrogate Key": "What is a Surrogate Key", "Types of Constraints": "Types of Constraints", "CTE vs Temp Table": "CTE vs Temp Table",
    "Isolation Levels": "Transaction Isolation Levels", "Last Person in Bus": "Last Person to Fit in the Bus",
}

PYTHON = {
    1: "Why Python for Data Analysis?", 2: "Python Roadmap for Data Analyst", 3: "Python Install and First Program", 4: "Variables in Python",
    5: "Comments in Python", 6: "Variable Naming Rules in Python", 7: "Swap Two Variables in Python", 8: "print() sep and end in Python",
    9: "input() in Python", 10: "Indentation in Python", 11: "Data Types in Python", 12: "Why 0.1 + 0.2 is Not 0.3 in Python",
    13: "True + True = 2 in Python (Boolean)", 14: "Truthy and Falsy Values in Python", 15: "Convert String to Number in Python",
    16: "round() in Python", 17: "ceil vs floor vs trunc in Python", 18: "/ vs // vs % in Python", 19: "Power and Order of Operations in Python",
    20: "+= Operator in Python", 21: "f-string in Python", 22: "Number Formatting in Python", 23: "Quotes and \\n in Python",
    24: "Triple Quotes in Python", 25: "String Slicing in Python", 26: "Reverse a String in Python", 27: "len() and in for Strings in Python",
    28: "Strings are Immutable in Python", 29: "strip() and title() in Python", 30: "split() and join() in Python",
    31: "Convert Currency Text to Number in Python", 32: "find() and count() in Python", 33: "startswith, endswith, isdigit in Python",
    34: "String Comparison in Python", 35: "= vs == in Python", 36: "and, or, not in Python", 37: "Chained Comparison in Python",
    38: "in Operator in Python", 39: "if elif else in Python", 40: "One Line if else in Python", 41: "Nested if in Python",
}


def fit(*options):
    return next((t for t in options if len(t) <= 100), options[-1][:100])


def sql_title(pid, topic, qtype=""):
    """Full reels (SQLxxx, Hinglish)."""
    topic = FULL.get(topic.strip(), topic.strip())
    n = int(re.sub(r"\D", "", pid) or 0)
    kind = "SQL Practice Question in Hindi" if n >= COMPANY_FROM else "SQL Interview Question in Hindi"
    if re.search(r"\bSQL\b", topic):
        name = topic
    elif qtype in ("definition", "difference"):
        name = f"{topic.rstrip('?')} in SQL" + ("?" if topic.lower().startswith("what") else "")
    else:
        name = f"{topic} SQL Query"
    return fit(f"{name} | {kind} #shorts", f"{name} | SQL in Hindi #shorts", f"{name} #shorts")


def quick_title(topic):
    """Quick reels (QUKxxx, English)."""
    name = topic if re.search(r"\bSQL\b", topic) else f"{topic} SQL Query"
    return fit(f"{name} | SQL Interview Question #shorts", f"{name} #shorts")


def python_title(pid, label):
    n = int(re.sub(r"\D", "", pid) or 0)
    name = PYTHON.get(n) or (label if "python" in label.lower() else f"{label} in Python")
    return fit(f"{name} | Python for Beginners in Hindi #{n} #shorts", f"{name} | Python in Hindi #shorts", f"{name} #shorts")


def qtype_of(pid):
    try:
        with open(os.path.join(CONTENT, f"{pid}.json"), encoding="utf-8") as f:
            return json.load(f).get("qtype") or ""
    except (OSError, ValueError):
        return ""


if __name__ == "__main__":
    import csv
    root = os.path.join(HERE, "..")
    read = lambda p: list(csv.DictReader(open(os.path.join(root, p), encoding="utf-8-sig")))
    done = {r["id"] for r in read("yt/yt_posted.csv")}
    for r in read("scheduler/sql_reel_posts.csv"):
        if r["id"] not in done and not r["id"].startswith("TYP"):
            print(r["id"], sql_title(r["id"], r["topic"], qtype_of(r["id"])))
    for r in read("scheduler/quick_posts.csv"):
        if r["id"] + "-quick" not in done:
            print(r["id"], quick_title(r["topic"]))

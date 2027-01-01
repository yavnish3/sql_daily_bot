"""Quick reel: 10-30 s, no voice, music only (the faceless "watch the table change" style).

The SQL query is typed one clause per line and the tables on screen change at every line. The AI only writes the
tables and the query; every state shown on screen (which rows a WHERE removes, how a JOIN matches, the groups,
the result, its order) is computed by DuckDB, so the reel cannot show a wrong result.

  python quick_reel.py generator/content/SQL161.json [outdir]      # AI plan -> check -> mp4
  python quick_reel.py --plan plan.json [outdir]                   # render a saved plan
"""

import asyncio
import csv
import json
import os
import re
import datetime
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.dirname(HERE)
sys.path.insert(0, GEN)
sys.path.insert(0, os.path.join(GEN, "reel"))
import moving_id  # noqa: E402

FPS = 30
JOINISH = ("FROM", "JOIN", "LEFT JOIN", "RIGHT JOIN", "INNER JOIN", "CROSS JOIN")
STEP = 2.2       # seconds between two typed lines
CHAR = 0.065     # typing speed: seconds per character (user 2026-12-22: slower, so viewers can follow)
FAST_INTRO = 1.6  # user 2026-12-24: viewers left at ~5 s while the old 3.4 s title card was typed
INTRO = 2.2      # minimum time of the topic card alone on screen first (user 2026-12-20)
QCHAR, Q0 = 0.042, 0.6   # the intro question is typed too: seconds per character, start
# time to watch each clause's table change before the next line types (the change animations run slower, step by step)
WATCH = {"SELECT": 0.6, "FROM": 1.4, "JOIN": 3.0, "LEFT JOIN": 3.2, "INNER JOIN": 3.0, "RIGHT JOIN": 3.0, "CROSS JOIN": 2.2,
         "WHERE": 4.2, "GROUP BY": 2.7, "HAVING": 4.2, "ORDER BY": 2.3, "LIMIT": 2.1}  # WHERE/HAVING: ✓/✗ marks first
RESULT_AFTER = 1.7  # the RESULT table comes in this long after the last FROM / JOIN / WHERE / GROUP BY change
K = 1.25         # table-change animation speed (user 2026-12-22: calmer, "aaram se" - 0.78 was too fast to follow)
WATCH = {k: round(v * K, 2) for k, v in WATCH.items()}
RESULT_AFTER = round(RESULT_AFTER * K, 2)
KW = r"(SELECT|FROM|LEFT JOIN|RIGHT JOIN|INNER JOIN|CROSS JOIN|JOIN|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT|AND|OR)\b"

PROMPT = """You plan a QUICK REEL (15-40 s, NO voice, only music) for the Instagram series "Quick SQL" by @the30secdev:
every day one FAMOUS, GENERAL and SIMPLE SQL interview question, solved on screen (a beginner must follow it at first sight). EVERYTHING is in plain ENGLISH (no Hindi / Hinglish words). Style: the query is typed one clause per line at the
bottom; the tables above change at every line, so the viewer SEES what each clause does. Return ONLY JSON:
{"title": "<= 24 letters (the [[ ]] brackets do not count; never cut a word): the question as a short title, ONE word in [[ ]], e.g. 'Top [[2]] IT Salaries'",
 "sub": "<= 30 chars English teaser, no emoji, e.g. 'Watch the table change'",
 "ask": "<= 70 chars: the question in simple English, shown big at the start, e.g. 'Who earns the 2nd highest salary in each dept?'",
 "question": "the exact interview question in English, <= 200 chars, unambiguous (what to return, ties, order; a rate / share says 'as a percentage (0-100)' or 'as a fraction (0-1)' and its decimals, exactly as your query returns it)",
 "tables": [{"name": "employees", "columns": ["name", "dept", "salary"], "rows": [["Aarav", "IT", 92000], ...]}],
 "lines": ["SELECT ...", "FROM ...", "WHERE ...", ...],
 "notes": ["<= 40 chars, plain English: what THIS line does to the data", ...one per line, e.g. "Start with every weather row", "Keep days warmer than the day before"],
 "level": "Easy | Medium | Hard (its usual interview / LeetCode difficulty)",
 "trick": "<= 40 chars: the one-line trick to remember, using the query's own keywords, e.g. 'LEFT JOIN + IS NULL = no match'",
 "caption": "..."}
Rules:
- The FEWEST tables the question needs (1, at most 2).
- REALISTIC data, like a real company database (user 2026-12-22), never toy data:
  full table names in lowercase snake_case, 4-12 chars (customers, orders, employees, departments, weather, products);
  full column names in snake_case, 2-12 chars (customer_id, order_date, salary, email, city) - never cut names like cid, sal, did;
  real first names (a mix of Indian and international: Aarav, Priya, Rohan, Meera, Sara, John), realistic numbers
  (salaries like 65000 or 92000, prices like 499 or 1299, order ids like 101, 102), real dates as 'YYYY-MM-DD' whenever
  the question has days or dates (never day = 1, 2, 3), real cities / products / short emails. No placeholders (A, B, x1, Ana, Bob).
  1 table: <= 3 columns, 4-6 rows. 2 tables: <= 3 columns each, 3-6 rows.
  Cell values <= 12 characters; numbers as plain numbers (92000, 1299); NULL as null.
- The query: 3-5 lines, SIMPLE and short, ONE clause per line, each line <= 40 characters if it can be (never more than 80),
  starting with exactly one of SELECT / FROM / JOIN / LEFT JOIN / WHERE / GROUP BY / HAVING / ORDER BY / LIMIT (SELECT first),
  or AND / OR to continue the WHERE / HAVING / ON condition of the line above (one condition per line).
  NEVER drop a condition of the real answer. A JOIN line holds its ON condition. Never break one line into two yourself.
  The SELECT is ONE line too, with all its columns and any CASE. Count the characters of every line: a CASE line only fits
  with short column names and aliases (e.g. "trip_date AS day", "AS rate"), so choose short ones and no needless prefixes.
  Short table aliases (o, c, p). Standard SQL that runs in DuckDB.
- NO subquery anywhere, no CTE, no window function (OVER), at most 2 tables.
- Use the classic interview answer. Never hard-code a number the answer must compute. Your query is checked against an independent solution on random data.
- The result: 1-4 rows, <= 3 columns, and it must answer the question.
- Choose the data so every line visibly changes something: a WHERE removes 1-2 rows, a LEFT JOIN has 1 unmatched row,
  a GROUP BY makes 2-3 groups, an ORDER BY really reorders, a LIMIT really cuts.
- caption, in simple ENGLISH (no Hinglish): line 1 = a plain SEARCH line, no emoji: "SQL Interview Question: <the
  question's name, e.g. Second Highest Salary>" (the words people type in Instagram search);
  line 2 = hook (a statement, <= 8 words) + emoji; line 3 = the question in one short line; "💬 Comment: <short question with a one-word answer>";
  "Quick SQL #N · one famous interview question every day"; "Follow @the30secdev for daily SQL!"; exactly 5 hashtags.
- The reel may run up to 40 s, so do not cut the logic short.
"""

REF_PROMPT = """Write the correct SQL (DuckDB dialect) for this interview question on exactly these tables.
Return ONLY JSON {"sql": "..."}. The result must have exactly these columns, in this order: __COLS__.
Do not hard-code values that the data decides. Question: __Q__ __UNIT__
Tables (name, columns, rows): __T__
"""

# user 2026-12-27: quick reels = famous AND SIMPLE questions (no more "hard first": Median Salary / Trips And Users were
# hard to follow and failed the answer check). Taken in order, then the AI picks simple ones by the same rule.
# General ones every SQL interview has (employees, departments, orders), no LeetCode story questions (user, same day).
# topic -> the exact question + tables, so both AI writers solve the same thing. The first 13 are already done.
DONE_BEFORE = ["Second Highest Salary", "Duplicate Emails", "Customers Who Never Order", "Employee Earning More Than Manager",
               "Department Highest Salary", "Consecutive Numbers", "Rising Temperature", "Nth Highest Salary",
               "Managers With 5+ Reports", "Customers Who Bought All", "Classes With 5+ Students", "Running Total",
               "Department Top 3 Salaries"]
SIMPLE = {
    "Employees Per Department": "One table employees (name, dept, salary). Return each dept and its number of employees as total, most employees "
        "first.",
    "Top 3 Highest Paid": "One table employees (name, dept, salary), all salaries different. Return the name and salary of the 3 highest "
        "paid employees, highest first (ORDER BY + LIMIT 3).",
    "Employees With Department Name": "Tables employees (name, dept_id) and departments (dept_id, dept_name). Return each employee's name and their "
        "dept_name (JOIN), sorted by employee name. 4 employees, each with a department.",
    "Highest And Lowest Salary": "One table employees (name, dept, salary). Return each dept with its highest salary as highest and its lowest "
        "salary as lowest (MAX and MIN).",
    "Repeat Customers": "One table orders (order_id, customer, amount). Return each customer who placed more than 1 order, with the "
        "number of orders as total_orders.",
    "Employees Without Manager": "One table employees (name, role, manager_id). Return the name and role of the employees whose manager_id is "
        "NULL.",
    "Total Salary By Department": "One table employees (name, dept, salary). Return each dept with the sum of its salaries as total_salary, "
        "highest total first. All totals different.",
    "Average Salary By Dept": "One table employees (name, dept, salary). Return each dept whose average salary is above 70000, with that "
        "average as avg_salary, rounded to a whole number (HAVING).",
    "Employees Hired In 2025": "One table employees (name, dept, hire_date). Return the name and hire_date of the employees hired from "
        "2025-01-01 to 2025-12-31, both days included.",
    "Names Starting With A": "One table customers (name, city). Return the name and city of the customers whose name starts with the capital "
        "letter A (LIKE).",
    "Unique Cities": "One table customers (name, city). Return every city only once, in alphabetical order (SELECT DISTINCT). Two "
        "cities appear twice.",
    "Customer With Most Orders": "One table orders (order_id, customer, amount). Return the customer with the most orders and the number of "
        "orders as total_orders; exactly one customer is on top (ORDER BY COUNT(*) DESC, LIMIT 1).",
    "Latest 3 Orders": "One table orders (order_id, customer, order_date), all dates different. Return order_id, customer and "
        "order_date of the 3 newest orders, newest first (ORDER BY + LIMIT 3).",
    "Total Sales Per Product": "Tables products (product_id, name) and sales (product_id, amount). Return each product name with the sum of its "
        "sales amounts as total_sales, highest first. Group by the product name.",
    "Replace NULL With Zero": "One table employees (name, bonus) with exactly 4 employees; bonus is NULL for one or two of them. Return each "
        "name and the bonus as bonus, with 0 instead of NULL (COALESCE), sorted by name.",
    "Pass Or Fail": "One table results (student, marks) with exactly 4 students. Return each student and a column result: 'Pass' "
        "when marks are at least 40, otherwise 'Fail', highest marks first (CASE WHEN in the SELECT line).",
    "Departments With No Employees": "Tables departments (dept_id, dept_name) and employees (name, dept_id). Return the dept_name of the departments "
        "that have no employee (LEFT JOIN + IS NULL).",
    "Orders Between Dates": "One table orders (order_id, customer, order_date). Return order_id, customer and order_date of the orders "
        "placed from 2026-01-01 to 2026-01-31, both days included (BETWEEN).",
    "Monthly Sales Total": "One table sales (sale_id, sale_date, amount), dates in 2 or 3 months of 2026. Return the month number as month "
        "and the sum of the amounts as total_sales, in month order (MONTH(sale_date)).",
    "Even Number Rows": "One table employees (id, name, salary), ids 1, 2, 3, ... Return id, name and salary of the employees with an "
        "even id (id % 2 = 0).",
}
FAMOUS = DONE_BEFORE + list(SIMPLE)

# LeetCode problem numbers of the classics (shown on the topic card only when known for sure)
LEETCODE = {"second highest salary": 176, "duplicate emails": 182, "customers who never order": 183,
            "employee earning more than manager": 181, "department highest salary": 184, "consecutive numbers": 180,
            "rising temperature": 197, "nth highest salary": 177, "managers with 5+ reports": 570,
            "customers who bought all": 1045, "classes with 5+ students": 596, "biggest single number": 619,
            "not boring movies": 620, "big countries": 595, "game play: first login": 511, "confirmation rate": 1934,
            "average selling price": 1251, "project employees avg exp": 1075, "immediate food delivery": 1174,
            "monthly transactions": 1193, "students and exams": 1280, "count salary categories": 1907,
            "friend with most friends": 602, "last person in the bus": 1204, "product price on a date": 1164,
            "exchange seats": 626, "median salary": 569, "department top 3 salaries": 185, "trips and users": 262, "combine two tables": 175,
            "customer with most orders": 586, "first login date": 511, "find customer referee": 584, "employee bonus": 577,
            "subjects per teacher": 2356, "project average experience": 1075}


STOP = {"find", "get", "the", "a", "an", "of", "in", "who", "with", "and", "sql", "query", "using", "per", "by", "all"}


def topic_key(t):
    """Words of a topic name without filler words / plurals, so "Find Duplicate Emails" == "Duplicate Emails"."""
    t = re.sub(r"\(.*?\)", " ", str(t).lower())
    words = re.findall(r"[a-z0-9]+", t)
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words if w not in STOP}


def is_repeat(topic, done):
    k = topic_key(topic)
    for d in done:
        dk = topic_key(d)
        small = min(len(k), len(dk))  # a 1-word concept (ORDER BY, COUNT()) only matches exactly
        if k and dk and (k == dk or (small >= 2 and (k <= dk or dk <= k)) or len(k & dk) / len(k | dk) >= 0.6):
            return True
    return False


def pick_topic(covered, failed):
    """Next famous question not done yet (and not failed twice); after the list, ask the AI for one.
    Never a question the quick series already did, even renamed (user 2026-12-23: the main SQL series may
    have the same questions, only the quick series itself must not repeat)."""
    done = [c for c in covered] + [k for k, v in failed.items() if v >= 2]
    # the listed names are all different questions (Employees Per Department / Employees With Department Name): among
    # them only the same name is a repeat; the word check is for names the AI made up
    other = [d for d in done if d not in FAMOUS]
    nxt = next((t for t in FAMOUS if t not in done and not is_repeat(t, other)), None)
    if nxt:
        return nxt
    from generate import ask_writer
    for attempt in range(1, 4):
        ans = ask_writer("Name ONE famous, GENERAL and SIMPLE (Easy level) SQL interview QUERY question that almost every interviewer "
                         "asks, on everyday tables (employees, departments, customers, orders, products, sales), not a "
                         "LeetCode story question (movies, tweets, referees, games), solved in 3-5 short lines on 1-2 tables without a subquery, CTE or window "
                         "function, that is NOT in this list (also not a renamed copy of one): "
                         + json.dumps(sorted(set(done))) + '. Return ONLY JSON {"topic": "<= 26 chars title"}', attempt)
        t = str(ans.get("topic", "")).strip()[:26]
        if t and not is_repeat(t, done):
            return t
        print(f"  quick topic {t!r} repeats a covered one; asking again", flush=True)
    return None


def clean(v):
    return re.sub(r"\*\*|\[\[|\]\]", "", str(v)).strip()


def num(v):
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def show(v):
    """A value as shown on screen."""
    if v is None:
        return "NULL"
    if isinstance(v, datetime.time):
        return v.strftime("%H:%M")
    if isinstance(v, float):
        return str(int(v)) if v == int(v) else f"{v:.2f}".rstrip("0").rstrip(".")
    return str(v)


# ---------------------------------------------------------------- checking the plan with DuckDB

def load_db(plan):
    import duckdb
    db = duckdb.connect()
    for t in plan["tables"]:
        cols = [re.sub(r"\W", "_", c).lower() for c in t["columns"]]
        t["columns"] = cols
        kinds = []
        for k in range(len(cols)):
            vals = [r[k] for r in t["rows"] if k < len(r) and r[k] is not None and str(r[k]).lower() != "null"]
            if cols[k] in t.get("text", []):      # numbers kept as text ('10' sorts before '9')
                kinds.append("VARCHAR")
            elif vals and all(num(v) is not None for v in vals):
                kinds.append("BIGINT" if all(float(num(v)).is_integer() for v in vals) else "DOUBLE")
            elif vals and all(re.fullmatch(r"\d{2}:\d{2}", str(v)) for v in vals):
                kinds.append("TIME")
            elif vals and all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)) for v in vals):
                kinds.append("DATE")
            else:
                kinds.append("VARCHAR")
        db.execute(f'CREATE TABLE "{t["name"]}" (' + ", ".join(f'"{c}" {k}' for c, k in zip(cols, kinds)) + ")")
        for r in t["rows"]:
            vals = [None if v is None or str(v).lower() == "null" else
                    (int(num(v)) if k == "BIGINT" else num(v) if k == "DOUBLE" else str(v)) for v, k in zip(r, kinds)]
            db.execute(f'INSERT INTO "{t["name"]}" VALUES (' + ",".join("?" * len(vals)) + ")", vals)
    return db


def kind(line):
    m = re.match(KW, line.strip(), re.I)
    return m.group(1).upper() if m else None


LINE_MAX = 100    # characters per query line; the editor wraps long lines (user 2026-12-25: famous + hard questions first)
MAX_LINES = 8     # query lines
MIN_LINES = 3     # (after CTEs the main SELECT may be 2 lines)
MAX_RES_ROWS = 4  # result rows (a CTE step of the main reel may give 6)
MIN_RES_ROWS = 1  # type_reel.py sets 0 for a wrong query whose empty result is the point (= NULL, NOT IN + NULL)
MAX_RES_COLS = 3  # result columns (the main reel's live table allows 4)
MAX_COLS = 3    # columns per table (1-2 tables); the main reel's live table allows 4
SUBQ_MAX = 130  # a line with a subquery may be this long


def check_plan(plan):
    """Raise ValueError with a reason the AI can fix; returns the DuckDB connection."""
    seen = set()  # drop self-join display copies left in a saved plan
    plan["tables"] = [t for t in plan.get("tables", []) if not (t["name"].lower() in seen or seen.add(t["name"].lower()))]
    for t in plan["tables"]:
        t.pop("label", None)
    if not 1 <= len(plan.get("tables", [])) <= 3:
        raise ValueError("use 1 to 3 tables")
    for t in plan["tables"]:
        if not t.get("rows") or len(t["rows"]) > 6 or len(t["columns"]) > (2 if len(plan["tables"]) == 3 else MAX_COLS):
            raise ValueError(f'table {t.get("name")}: too many rows / columns for the screen')
        if len(t["name"]) < 3 or any(len(c) < 2 for c in t["columns"]):
            raise ValueError(f'table "{t["name"]}": use real names (table >= 3 letters like products, columns >= 2 letters)')
        if any(len(show(v)) > 12 for r in t["rows"] for v in r) or any(len(c) > 14 for c in t["columns"]):
            raise ValueError(f'table {t["name"]}: a value is longer than 12 characters (or a column name than 14)')
    lines = [l.rstrip().rstrip(";") for l in plan.get("lines", []) if l.strip()]
    if not MIN_LINES <= len(lines) <= MAX_LINES:
        raise ValueError(f"the query needs {MIN_LINES}-{MAX_LINES} lines")
    for l in lines:
        if not kind(l):
            raise ValueError(f'line "{l}" must start with SELECT / FROM / JOIN / WHERE / GROUP BY / HAVING / ORDER BY / LIMIT')
        if len(l) > (SUBQ_MAX if "(SELECT" in l.upper().replace("( SELECT", "(SELECT") else LINE_MAX):
            raise ValueError(f'line "{l}" is too long: {len(l)} characters, the limit is {LINE_MAX - 2} ({SUBQ_MAX - 2} with a '
                             'subquery). Keep it on ONE line and use shorter column names / aliases and no needless table prefixes')
        if l.count("(") != l.count(")"):
            raise ValueError(f'line "{l}": keep a subquery / function call on ONE line (brackets must close on the same line)')
    for a, b in zip(lines, lines[1:]):
        if kind(b) in ("AND", "OR") and kind(a) not in ("WHERE", "HAVING", "JOIN", "LEFT JOIN", "INNER JOIN", "RIGHT JOIN", "AND", "OR"):
            raise ValueError(f'line "{b}": AND / OR must follow a WHERE / HAVING / JOIN ... ON line')
    if kind(lines[0]) != "SELECT" or any(kind(l) == "SELECT" for l in lines[1:]):
        raise ValueError("SELECT only on the first line; a subquery stays on the line of its clause")
    q = " ".join(lines)
    for t in plan["tables"]:
        if not re.search(rf'\b{re.escape(t["name"])}\b', q, re.I):
            raise ValueError(f'table {t["name"]} is shown but the query does not use it: drop it or use it')
    plan["lines"] = lines
    db = load_db(plan)
    try:
        cur = db.execute("\n".join(lines))
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"the query does not run: {str(e).splitlines()[0][:160]}")
    rows = cur.fetchall()
    if not MIN_RES_ROWS <= len(rows) <= MAX_RES_ROWS or len(cur.description) > MAX_RES_COLS:
        raise ValueError(f"the result must be 1-{MAX_RES_ROWS} rows and <= {MAX_RES_COLS} columns, it is {len(rows)} rows x {len(cur.description)} columns")
    return db


# ---------------------------------------------------------------- same answer as the real (carousel) query

def rows_of(db, sql):
    return sorted(tuple(show(v) for v in r) for r in db.execute(sql).fetchall())


def random_plan(plan, seed):
    """Same tables / columns, 8-10 rows mixed from each column's own values (+ small number changes)."""
    import random
    rnd = random.Random(seed)
    out = {**plan, "tables": []}
    for t in plan["tables"]:
        cols = list(zip(*t["rows"]))
        rows = []
        for _ in range(rnd.randint(8, 10)):
            row = []
            for vals in cols:
                v = rnd.choice(vals)
                n = num(v)
                if n is not None and rnd.random() < 0.3 and str(v).lower() != "null":
                    v = int(n) + rnd.choice([-1, 1, 2]) if float(n).is_integer() else round(n + rnd.choice([-1, 1]), 2)
                row.append(v)
            rows.append(row)
        rows = rows + [list(r) for r in t["rows"]]
        # an "id" key stays unique and gap-free (1, 2, 3, ...): random repeats/gaps made correct answers disagree
        # (Consecutive Numbers, 2026-12-22: LAG vs self-join on id-1 differ only on such broken data)
        for ci, c in enumerate(t["columns"]):
            if str(c).lower() == "id" and len(set(map(str, cols[ci]))) == len(cols[ci]):
                for i, r in enumerate(rows):
                    r[ci] = i + 1
        out["tables"].append({**t, "rows": rows})
    return out


def same_answer(plan, ref_sql, tries=5):
    """The quick query must give the SAME result as the verified carousel query, on the reel's own tables and on
    random mixes of them - so a dropped condition (e.g. half of Consecutive Numbers' WHERE) is caught."""
    ref = re.sub(r";\s*$", "", ref_sql.strip())
    mine = "\n".join(plan["lines"])
    if re.search(r"\bLIMIT\b|\bTOP\b", ref + mine, re.I):
        tries = 0  # ties on random data make LIMIT answers ambiguous: check on the reel's own tables only
    for k in range(tries + 1):
        p = plan if k == 0 else random_plan(plan, k)
        db = load_db({**p, "tables": [dict(t, columns=list(t["columns"])) for t in p["tables"]]})
        try:
            want = rows_of(db, ref)
        except Exception as e:  # noqa: BLE001
            raise ValueError("use the SAME table and column names as the carousel query, so I can check your query "
                             f"against it (the carousel query does not run on your tables: {str(e).splitlines()[0][:100]})")
        try:
            got = rows_of(db, mine)
        except Exception as e:  # noqa: BLE001 - a rejected plan, not a crashed run
            raise ValueError(f"your query does not run on other data with the same columns: {str(e).splitlines()[0][:100]}")
        if got != want:
            where = "your tables" if k == 0 else "other data with the same columns"
            raise ValueError(f"on {where} your query returns {got[:4]} but the real answer (carousel query) returns "
                             f"{want[:4]}: a condition or step of the real answer is missing - keep ALL of its logic")


# ---------------------------------------------------------------- what happens on screen at each line

def run(db, lines):
    cur = db.execute("\n".join(lines))
    return [d[0] for d in cur.description], cur.fetchall()


def aliases(plan, lines):
    """alias -> table index, plus the FROM alias."""
    names = {t["name"].lower(): i for i, t in enumerate(plan["tables"])}
    out, first = {}, None
    for l in lines:
        m = re.match(r"\s*(?:FROM|(?:LEFT |RIGHT |INNER |CROSS )?JOIN)\s+(\w+)(?:\s+(?:AS\s+)?(\w+))?", l, re.I)
        if m and m.group(1).lower() in names:
            al = m.group(2) if m.group(2) and m.group(2).upper() not in ("ON", "WHERE", "USING") else m.group(1)
            ti = names[m.group(1).lower()]  # a self join shows the table ONCE, tagged with its aliases (user 2026-12-22)
            out[al.lower()] = ti
            first = first or al.lower()
    return out, first


SELECT_STEP = round(1.9 * K, 2)   # the SELECT step: unasked columns leave the RESULT (SQL runs SELECT after WHERE / GROUP BY)
COUNTDOWN = 3.4                   # a guess line runs 3 s under the RESULT before the last change, no blur (user 2026-12-25)
ANSWER_HOLD = 3.4                 # the ANSWER card (answer + query + trick), then the loop back to the topic card
LOOP = 0.7


HAV_RE = re.compile(r"^\s*HAVING\s+((?:COUNT|SUM|AVG|MIN|MAX)\((?:[^()]|\([^()]*\))*\))\s*(>=|<=|<>|!=|=|>|<)\s*(.+?);?\s*$", re.I)


def group_counts(db, lines, kinds, expr, gk, gmap, prows):
    """Adds to each grouped row "n" (how many rows are in its group) and, for a simple HAVING <aggregate> <op> <value>,
    "h" = the check the viewer sees ("5 ≥ 5 ?"). Both come from DuckDB. A SELECT that already shows COUNT gets no badge."""
    if re.search(r"\bCOUNT\s*\(", lines[0], re.I):
        return False
    src = [l for l, k in zip(lines, kinds) if k in JOINISH + ("WHERE",)]
    try:  # the group of each row, by its real key (values can look alike)
        got = db.execute(f"{lines[0]}, {expr}\n" + "\n".join(src) + f"\nGROUP BY {expr}").fetchall()
        w = len(prows[0]["v"]) if prows else 0
        left, new = [([show(v) for v in r[:w]], tuple(show(v) for v in r[w:])) for r in got], []
        for p in prows:
            hit = next(x for x in left if x[0] == p["v"])
            left.remove(hit)
            new.append(gk.index(hit[1]))
    except Exception:  # noqa: BLE001 - no safe count: no badge
        return False
    size = list(gmap.values())
    for p, g in zip(prows, new):
        p["g"], p["n"] = g, size.count(g)
    hv = [l for l, k in zip(lines, kinds) if k == "HAVING"]
    m = HAV_RE.match(hv[0]) if len(hv) == 1 else None
    if not m or re.search(r"\b(AND|OR)\b", re.sub(r"\(.*\)", "", m.group(3)), re.I):
        return False
    try:
        rhs = show(db.execute(f"SELECT {m.group(3)}").fetchone()[0])
        val = {tuple(show(v) for v in r[1:]): show(r[0]) for r in db.execute(
            f"SELECT {m.group(1)}, {expr}\n" + "\n".join(src) + f"\nGROUP BY {expr}").fetchall()}
        sign = {">=": "≥", "<=": "≤", "<>": "≠", "!=": "≠"}.get(m.group(2), m.group(2))
        checks = [f"{val[gk[p['g']]]} {sign} {rhs} ?" for p in prows]
    except Exception:  # noqa: BLE001 - a HAVING that needs its row: only the row counts
        return False
    for p, c in zip(prows, checks):
        p["h"] = c
    return True


def build_events(plan, db, intro_at=None, line_min=None, countdown=True, max_dur=42):
    """Every state of the live RESULT table, computed by DuckDB (user 2026-12-20: the result filters live while the
    query is typed - rows and columns leave as the clauses run)."""
    lines = plan["lines"]
    kinds = [kind(l) for l in lines]
    for i, k in enumerate(kinds):  # an AND / OR line belongs to the clause above it
        if k in ("AND", "OR") and i:
            kinds[i] = kinds[i - 1]
    cont = [kind(l) in ("AND", "OR") for l in lines]
    al, base = aliases(plan, lines)
    base_t = al[base]
    tabs = plan["tables"]
    qual = lambda a: a if a != tabs[al[a]]["name"].lower() else f'"{tabs[al[a]]["name"]}"'
    allnames = [c for a in al for c in tabs[al[a]]["columns"]]

    def state(upto_alias, extra_lines):
        """RESULT rows (id, values) + headers for the FROM / JOIN rows of the given aliases, filtered by extra_lines."""
        heads, exprs, keys = [], [], []
        for a in upto_alias:
            for c in tabs[al[a]]["columns"]:
                heads.append(c if allnames.count(c) == 1 else f"{a}.{c}")
                exprs.append(f'{qual(a)}."{c}"')
            keys.append(f"{qual(a)}.rowid")
        src = [l for j, (l, k) in enumerate(zip(lines, kinds)) if k in JOINISH and j <= last_src(upto_alias)]
        rows = db.execute("SELECT " + ", ".join(exprs + keys) + "\n" + "\n".join(src + extra_lines)).fetchall()
        n = len(exprs)
        return heads, [{"id": "k" + "_".join("n" if x is None else str(int(x)) for x in r[n:]),
                        "v": [show(v) for v in r[:n]]} for r in rows]

    alias_line = {}  # alias -> index of the FROM / JOIN line that brings it in
    for j, (l, k) in enumerate(zip(lines, kinds)):
        if k in JOINISH and not cont[j]:
            m = re.match(r"\s*(?:FROM|(?:LEFT |RIGHT |INNER |CROSS )?JOIN)\s+(\w+)(?:\s+(?:AS\s+)?(\w+))?", l, re.I)
            if m:
                a = (m.group(2) if m.group(2) and m.group(2).upper() not in ("ON", "WHERE", "USING") else m.group(1)).lower()
                alias_line[a] = j

    def last_src(upto_alias):
        last = max(alias_line[a] for a in upto_alias)
        while last + 1 < len(lines) and cont[last + 1] and kinds[last + 1] in JOINISH:
            last += 1  # an AND line of the ON condition
        return last

    order_al = sorted(al, key=lambda a: alias_line.get(a, 0))
    where_lines = lambda i: [l for j, (l, k) in enumerate(zip(lines, kinds)) if j <= i and k == "WHERE"]
    without = lambda drop: [l for l, k in zip(lines, kinds) if k not in drop]
    res_cols, final = run(db, lines)
    grouped = "GROUP BY" in kinds or (re.search(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(", lines[0], re.I) and "GROUP BY" not in kinds
                                         and not re.search(r"\bOVER\s*\(", lines[0], re.I))  # a window function keeps every row
    plain = not grouped and not re.match(r"\s*SELECT\s+DISTINCT\b", lines[0], re.I)

    # ---- what each line does to the RESULT table
    acts = {i: [] for i in range(len(lines))}   # line -> [(offset, event)]
    cur = None                                   # current rows (list of dicts) for value matching
    present = [base]
    for i, (l, k) in enumerate(zip(lines, kinds)):
        if k == "FROM":
            heads, rows = state([base], [])
            acts[i] += [(0, {"do": "step", "name": "FROM"}), (0, {"do": "focus", "table": base_t}),
                        (0.15, {"do": "r_init", "cols": heads, "rows": rows})]
            cur = rows
        elif k in JOINISH and k != "FROM" and not cont[i]:
            new = next((a for a, j in alias_line.items() if j == i), None)
            if new is None:
                continue
            present.append(new)
            acts[i].append((0, {"do": "step", "name": "JOIN"}))
            if k == "CROSS JOIN":
                acts[i].append((0, {"do": "cross", "a": base_t, "b": al[new]}))
            else:
                refs = [a.lower() for a in re.findall(r"(\w+)\.\w+", l.split(" ON ", 1)[-1] if re.search(r"\bON\b", l, re.I) else "")]
                left = next((a for a in refs if a != new and a in al), base)
                pairs = db.execute(f"SELECT {qual(left)}.rowid, {qual(new)}.rowid " + "\n".join(
                    [x for j, (x, kk) in enumerate(zip(lines, kinds)) if kk in JOINISH and j <= last_src(present)])).fetchall()
                acts[i].append((0, {"do": "links", "a": al[left], "b": al[new],
                                    "pairs": [[int(x), int(y)] for x, y in pairs if x is not None and y is not None],
                                    "unmatched": sorted({int(x) for x, y in pairs if y is None and x is not None}) if k == "LEFT JOIN" else []}))
            heads, rows = state(order_al[:len(present)] if len(present) == len(order_al) else present, [])
            acts[i].append((1.6 * K, {"do": "r_reshape", "cols": heads, "rows": rows}))
            cur = rows
        elif k == "WHERE":
            if not cont[i]:
                acts[i].append((0, {"do": "step", "name": "WHERE"}))
            end = i  # last line of this WHERE; with an OR in it the rows are checked once, when the whole condition is
            while end + 1 < len(lines) and cont[end + 1] and kinds[end + 1] == "WHERE":  # typed: a row that fails the
                end += 1  # first half can still pass the OR half (user's simple questions, 2026-12-27: it never came back)
            if any(kind(x) == "OR" for x in lines[i + 1:end + 1]):
                continue
            heads, rows = state(present, where_lines(i))
            if len(present) > 0:
                keep = {r["id"] for r in rows}
                acts[i].append((0, {"do": "r_filter", "gone": [r["id"] for r in cur if r["id"] not in keep],
                                     "marks": [r["id"] not in keep for r in cur]}))
                cur = [r for r in cur if r["id"] in keep]
            for ti, tt in enumerate(tabs):  # a subquery on this line reads another table
                if ti != base_t and "label" not in tt and re.search(rf"\(\s*SELECT\b.*\bFROM\s+{re.escape(tt['name'])}\b", l, re.I):
                    acts[i].append((-0.15, {"do": "flash", "table": ti}))
        elif k == "GROUP BY" and not cont[i]:
            expr = re.sub(r"^\s*GROUP BY\s+", "", l, flags=re.I)
            sel = [c.strip() for c in re.sub(r"^\s*SELECT\s+(DISTINCT\s+)?", "", lines[0], flags=re.I).split(",")]
            if re.fullmatch(r"[\d,\s]+", expr):
                expr = ", ".join(sel[int(x) - 1] for x in re.findall(r"\d+", expr))
            keysql = ", ".join(f"{qual(a)}.rowid" for a in present)
            got = db.execute(f"SELECT {keysql}, {expr} " + "\n".join(
                [x for j, (x, kk) in enumerate(zip(lines, kinds)) if kk in JOINISH] + where_lines(len(lines)))).fetchall()
            npres, gk, gmap = len(present), [], {}
            for r in got:
                key = tuple(show(v) for v in r[npres:])
                if key not in gk:
                    gk.append(key)
                gmap["k" + "_".join("n" if x is None else str(int(x)) for x in r[:npres])] = gk.index(key)
            _, pre = run(db, without({"HAVING", "ORDER BY", "LIMIT"}))
            prows = [{"id": f"p{j}", "v": [show(v) for v in r],
                      "g": next((g for g, key in enumerate(gk) if all(v in [show(x) for x in r] for v in key)), -1)}
                     for j, r in enumerate(pre)]
            hav = group_counts(db, lines, kinds, expr, gk, gmap, prows)  # "5 rows" on every group (user 2026-12-25)
            acts[i] += [(0, {"do": "step", "name": "GROUP BY"}), (0, {"do": "r_group", "groups": gmap}),
                        (1.3 * K, {"do": "r_collapse", "cols": res_cols, "rows": prows, "groups": gmap, "hav": hav})]
            cur = prows
        elif k == "HAVING":
            _, after = run(db, [x for j, (x, kk) in enumerate(zip(lines, kinds)) if kk not in ("ORDER BY", "LIMIT") and (kk != "HAVING" or j <= i)])
            left_rows, keep = list(cur), []
            for r in after:
                hit = next((x for x in left_rows if x["v"] == [show(v) for v in r]), None)
                if hit:
                    keep.append(hit["id"])
                    left_rows.remove(hit)
            if not cont[i]:
                acts[i].append((0, {"do": "step", "name": "HAVING"}))
            acts[i].append((0, {"do": "r_filter", "gone": [r["id"] for r in cur if r["id"] not in keep],
                                "marks": [r["id"] not in keep for r in cur]}))
            cur = [r for r in cur if r["id"] in keep]

    # ---- the SELECT step (columns), after the last FROM / JOIN / WHERE / GROUP BY / HAVING line
    sel_at = max(j for j, k in enumerate(kinds) if k in JOINISH + ("WHERE", "GROUP BY", "HAVING"))
    _, shaped = run(db, without({"ORDER BY", "LIMIT"}))
    select_ev = None
    if not grouped:
        cur_heads = None
        for j in range(sel_at, -1, -1):
            for _, e in acts[j]:
                if e["do"] in ("r_init", "r_reshape"):
                    cur_heads = cur_heads or e["cols"]
        names = [c.split(".")[-1].lower() for c in (cur_heads or [])]
        want = [c.lower() for c in res_cols]
        if plain and cur_heads and all(w in names for w in want) and len(shaped) == len(cur):
            keepi = [names.index(w) for w in want]
            remap = {}
            left_rows = list(cur)
            for j, r in enumerate(shaped):
                hit = next((x for x in left_rows if [x["v"][q] for q in keepi] == [show(v) for v in r]), None)
                if hit:
                    remap[hit["id"]] = f"p{j}"
                    left_rows.remove(hit)
            if len(remap) == len(cur):
                select_ev = {"do": "r_cols", "drop": [q for q in range(len(names)) if q not in keepi], "order": keepi,
                             "remap": remap, "cols": res_cols}
        if select_ev is None:
            select_ev = {"do": "r_reshape", "cols": res_cols, "rows": [{"id": f"p{j}", "v": [show(v) for v in r]} for j, r in enumerate(shaped)]}
        cur = [{"id": f"p{j}", "v": [show(v) for v in r]} for j, r in enumerate(shaped)]
    elif "GROUP BY" not in kinds:  # COUNT / MAX ... without GROUP BY: every row squeezes into one at the SELECT step
        select_ev = {"do": "r_collapse", "cols": res_cols, "groups": {r["id"]: 0 for r in cur},
                     "rows": [{"id": f"p{j}", "v": [show(v) for v in r], "g": 0} for j, r in enumerate(shaped)]}
        cur = select_ev["rows"]
    for i, k in enumerate(kinds):
        if k == "ORDER BY":
            _, after = run(db, without({"LIMIT"}))
            left_rows, order = list(cur), []
            for r in after:
                hit = next((x for x in left_rows if x["v"] == [show(v) for v in r]), None)
                order.append(hit["id"])
                left_rows.remove(hit)
            acts[i] += [(0, {"do": "step", "name": "ORDER BY"}), (0, {"do": "r_sort", "order": order})]
            cur = [next(x for x in cur if x["id"] == o) for o in order]
        elif k == "LIMIT":  # which rows stay is decided by the real answer (LIMIT n OFFSET m skips rows too)
            left_rows, keep = list(cur), []
            for r in final:
                hit = next((x for x in left_rows if x["v"] == [show(v) for v in r]), None)
                if hit:
                    keep.append(hit["id"])
                    left_rows.remove(hit)
            acts[i] += [(0, {"do": "step", "name": "LIMIT"}), (0, {"do": "r_limit", "keep": keep})]
            cur = [x for x in cur if x["id"] in keep]
    # safety net: what stays on screen must be exactly the real answer, or the plan is rejected
    want = sorted([show(v) for v in r] for r in final)
    if sorted(x["v"] for x in cur) != want:
        raise ValueError(f"the on-screen result {sorted(x['v'] for x in cur)[:4]} differs from the real answer {want[:4]}; "
                         "use a simpler query shape")

    # ---- times: each line is typed, its change lands right after; the countdown comes before the last change
    question = plan.get("ask") or plan.get("sub", "")
    # user 2026-12-24: no slow title card - the question is on screen from frame 0, the query starts at 1.6 s
    intro = FAST_INTRO if intro_at is None else intro_at
    ev, t_line, d_line, t = [], [], [], intro + 0.5
    last = len(lines) - 1
    for i, (l, k) in enumerate(zip(lines, kinds)):
        d = min(2.6, len(l) * CHAR)
        t_line.append(round(t, 2))
        d_line.append(d)
        at = t + d + 0.25
        t_start = t
        if i == last and countdown:
            ev.append({"t": round(t + d + 0.2, 2), "do": "countdown"})
            at += COUNTDOWN
            t += COUNTDOWN
        for off, e in acts[i]:
            ev.append({**e, "t": round(at + off, 2)})
        t = t + d + (WATCH.get(k, 2.4) if acts[i] else 0.45) + (1.3 * K if any(e["do"] == "r_collapse" for _, e in acts[i]) else 0)
        if line_min:  # scenario reels: a line stays until its voice line is spoken
            t = max(t, t_start + line_min[i])
        if i == sel_at and select_ev is not None:
            ev.append({"t": round(t, 2), "do": "step", "name": "SELECT"})
            ev.append({"t": round(t, 2), "do": "hl_select"})
            ev.append({**select_ev, "t": round(t + 0.35, 2)})
            t += SELECT_STEP
    if not any(e["do"] == "step" and e["name"] == "SELECT" for e in ev):
        col = next((e for e in ev if e["do"] == "r_collapse"), None)
        if col:
            at = col["t"] + 0.55 * K
            if "HAVING" in kinds:  # SQL runs HAVING before SELECT: light SELECT once its rows have left, just before the next line
                h = max(j for j, k in enumerate(kinds) if k == "HAVING")
                ran = max(e["t"] for e in ev if e["do"] == "r_filter")
                at = max(ran + 0.4, (t_line[h + 1] if h < last else t + 0.3) - 0.9)
            ev.append({"t": round(at, 2), "do": "step", "name": "SELECT"})
    ORDER_X = ["FROM", "JOIN", "WHERE", "GROUP BY", "HAVING", "SELECT", "ORDER BY", "LIMIT"]  # how SQL really runs
    steps = [n for n in ORDER_X if any(e["do"] == "step" and e["name"] == n for e in ev)]
    ev.sort(key=lambda e: e["t"])
    if len(cur) > 7:
        raise ValueError(f"the result shows {len(cur)} rows at one step; keep it <= 7 so it fits")
    for e in ev:
        if e["do"] in ("r_init", "r_reshape", "r_collapse") and (len(e["rows"]) > 7 or len(e["cols"]) > 6):
            raise ValueError(f"after one line the result has {len(e['rows'])} rows x {len(e['cols'])} columns; keep it <= 7 x 6 (fewer rows / columns)")
    vals = [show(r[0]) if len(r) == 1 else " ".join(show(v) for v in r[:2]) for r in final]
    chip = " · ".join(vals)
    if len(chip) > 30:
        chip = f"{len(final)} rows"
    end = round(t + 0.3, 2)
    ev.append({"t": end, "do": "chip", "text": chip, "cols": res_cols, "rows": [[show(v) for v in r] for r in final]})
    dur = round(end + ANSWER_HOLD + LOOP, 2)
    if dur > max_dur:
        raise ValueError(f"the reel would be {dur:.0f} s; keep it <= {max_dur - 2} s (fewer / shorter lines)")
    order = list(range(len(tabs)))
    links = [e for e in ev if e["do"] in ("links", "cross")]
    if len(order) == 3 and links and all(e["a"] == base_t for e in links):
        others = [x for x in order if x != base_t]
        order = [others[0], base_t, others[1]]      # the FROM table in the middle, a JOIN on each side
    elif len(order) >= 2:
        chain = [base_t] + [e["b"] for e in links if e["b"] != base_t]
        order = chain + [x for x in order if x not in chain]
    notes = [clean(x)[:46] for x in plan.get("notes") or []]
    level = str(plan.get("level", "")).strip().title()
    names_of = {}
    for a, ti in al.items():
        names_of.setdefault(ti, []).append(a)
    return {"order": order, "lines": lines, "t_line": t_line, "d_line": d_line, "intro": intro, "k": K,
            "steps": steps, "notes": notes if len(notes) == len(lines) else [], "base": base_t,
            "level": level if level in ("Easy", "Medium", "Hard") else "",
            "lc": LEETCODE.get(str(plan.get("topic", "")).lower()),
            "aliases": {str(ti): v for ti, v in names_of.items() if len(v) > 1},
            "wrap": 40, "dense": 7, "question": question, "q0": Q0, "qchar": QCHAR, "events": ev, "dur": dur, "loop": LOOP,
            "title": plan.get("title", ""), "sub": plan.get("sub", ""), "n": plan.get("n"), "trick": plan.get("trick", ""),
            "tables": [{"name": t.get("label", t["name"]), "cols": t["columns"], **({"text": t["text"]} if t.get("text") else {}),
                        "rows": [[show(v if str(v).lower() != "null" else None) for v in r] for r in t["rows"]]} for t in tabs]}


# ---------------------------------------------------------------- rendering

async def capture(html, out_mp4, dur):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        async def ready(errors):
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1080, "height": 1920})
            pg.on("pageerror", lambda e: errors.append(str(e)))
            await pg.goto("file://" + html)
            await pg.evaluate("document.fonts.ready.then(() => true)")
            await pg.wait_for_function("window.ready === true")
            await pg.wait_for_timeout(300)
            return b, pg
        async def plain():      # voice_look.html: no moving dots, nothing dimmed while the empty places are looked for
            b, pg = await ready([])
            await pg.evaluate("window.PLAIN = true")
            return b, pg
        places = await moving_id.plan(plain, dur)
        errors = []
        b, pg = await ready(errors)
        await moving_id.put(pg, places)
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg",
                               "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "21", "-preset", "medium",
                               "-r", str(FPS), out_mp4], stdin=subprocess.PIPE)
        for i in range(round(dur * FPS)):
            await pg.evaluate(f"window.renderFrame({i / FPS})")
            ff.stdin.write(await pg.screenshot(type="jpeg", quality=92))
            if errors:
                break
        ff.stdin.close()
        ff.wait()
        await b.close()
    if errors:  # a broken animation must never be uploaded
        raise RuntimeError(f"quick reel page error: {errors[0][:200]}")


SFX = os.path.join(HERE, "sfx")   # CC0 sounds from SoundKit (see sfx/LICENSE.txt)


# 4 sound packs, one per reel in turn (user 2026-12-20: the sounds must not be the same every time)
PACKS = [
    {"name": "arcade", "key": "mechanical-keyboard-keystroke", "space": "spacebar-keystroke", "intro": "cute-pop-up-zip",
     "out": "swipe-ui-transition", "focus": "plop-2", "link": "bubble-1", "err": "sci-fi-glitch-blip", "strike": "light-rope-whoosh",
     "leave": "punch-swish", "group": "plop-2", "result": "bubble-1", "sort": "fast-cloth-whoosh", "click": "retro-menu-click",
     "win": "uplifting-success-stinger"},
    {"name": "cartoon", "key": "mechanical-keyboard-click", "space": "spacebar-keystroke", "intro": "cartoon-pop-up-appearance",
     "out": "space-swoosh", "focus": "crisp-mouth-pop", "link": "cartoon-balloon-pop", "err": "digital-glitch-transition",
     "strike": "bamboo-swoosh-3", "leave": "fast-metal-whoosh", "group": "crisp-mouth-pop", "result": "cartoon-balloon-pop",
     "sort": "air-whoosh", "click": "toggle-1", "win": "level-up-success-fanfare"},
    {"name": "clean-ui", "key": "mechanical-keyboard-keystroke", "space": "spacebar-keystroke", "intro": "swipe-ui-transition",
     "out": "air-whoosh", "focus": "toggle-1", "link": "waterdrop-ui-click", "err": "glitchy-impact", "strike": "glassy-reverse-sweep",
     "leave": "quick-air-whoosh", "group": "waterdrop-ui-click", "result": "toggle-1", "sort": "fast-cloth-swish",
     "click": "retro-menu-click", "win": "level-complete-stinger"},
    {"name": "punchy", "key": "mechanical-keyboard-click", "space": "spacebar-keystroke", "intro": "party-popper-pop-with-air-rush",
     "out": "space-swoosh", "focus": "clean-mouth-pop", "link": "short-pop", "err": "sci-fi-glitch-blip",
     "strike": "high-cello-bow-swoosh", "leave": "fast-metal-whoosh", "group": "clean-mouth-pop", "result": "short-pop",
     "sort": "fast-cloth-swish", "click": "toggle-1", "win": "pizzicato-jingle-6"},
]
PITCH = [0.94, 1.0, 1.07, 0.97, 1.04]   # keystrokes vary a little, like real typing


def sound_events(spec):
    """(time, sound, gain) for everything that moves: no background music (user 2026-12-20)."""
    P = PACKS[(spec.get("n") or 0) % len(PACKS)]
    key = lambda i: f'{P["key"]}@{PITCH[(i * 7) % len(PITCH)]}'
    out = [(0.05, P["intro"], 0.7)]
    for i, ch in enumerate(spec.get("question", "") if spec.get("intro", 9) > 2 else ""):  # old reels: the question was typed
        if ch.strip():
            out.append((spec["q0"] + i * spec["qchar"], key(i), 0.28 + 0.05 * (i % 3)))
    out.append((spec["intro"] - 0.4, P["out"], 0.8))
    for l, t, d in zip(spec["lines"], spec["t_line"], spec["d_line"]):
        step = d / max(1, len(l))
        for i, ch in enumerate(l):
            out.append((t + i * step, P["space"] if ch == " " else key(i), 0.32 if ch == " " else 0.38 + 0.06 * (i % 3)))
    for e in spec["events"]:
        t, do, k = e["t"], e["do"], spec.get("k", 1)
        if do == "focus":
            out.append((t, P["focus"], 0.6))
        elif do == "links":
            st = min(.38, 2.2 / max(1, len(e["pairs"])))
            out += [(t + (i * st + .45) * k, P["link"], 0.55) for i in range(len(e["pairs"]))]
            tu = t + (len(e["pairs"]) * st + .4) * k
            out += [(tu + i * .25 * k, P["err"], 0.6) for i in range(len(e["unmatched"]))]
        elif do == "r_init":
            out += [(t + .12 * i, P["result"], 0.45) for i in range(len(e["rows"]))]
        elif do == "r_reshape":
            out += [(t, P["sort"], 0.6)] + [(t + .35 + .1 * i, P["result"], 0.4) for i in range(len(e["rows"]))]
        elif do == "r_filter":   # a tick per checked row (✓ click, ✗ error), then strike + leave for the ✗ rows
            marks = e.get("marks") or [True] * len(e["gone"])
            mo = e.get("mo") or [i * .22 * k for i in range(len(marks))]
            out += [(t + mo[i], P["err"] if bad else P["click"], 0.55 if bad else 0.45) for i, bad in enumerate(marks)]
            t2 = t + ((mo[-1] + .7 * k) if e.get("mo") else (len(marks) * .22 + .5) * k)
            for i in range(len(e["gone"])):
                out += [(t2 + i * .15 * k, P["strike"], 0.55), (t2 + (.8 + i * .15) * k, P["leave"], 0.6)]
        elif do == "r_group":
            out += [(t + (e["go"][g] if e.get("go") else .45 * g * k), P["group"], 0.7) for g in sorted(set(e["groups"].values()))]
        elif do == "reveal":
            out += [(t + x, P["click"], 0.6) for x in e["go"]]
        elif do == "r_collapse":
            out += [(t, P["sort"], 0.65), (t + .55 * k, P["result"], 0.5)]
        elif do == "r_cols" and e.get("drop"):
            out += [(t, P["err"], 0.5), (t + .6 * k, P["leave"], 0.6)]
        elif do == "r_sort":
            out.append((t, P["sort"], 0.7))
        elif do == "r_limit":
            out += [(t, P["err"], 0.45), (t + .7 * k, P["leave"], 0.6)]
        elif do in ("flash", "cross", "hl_select"):
            out.append((t, P["click"], 0.6))
        elif do == "countdown":
            out += [(t + .2 + i, P["click"], 0.75) for i in range(3)]
        elif do == "chip":
            out += [(t + .05, P["win"], 0.75)]
    if spec.get("loop"):
        out.append((spec["dur"] - spec["loop"], P["out"], 0.5))
    return out


def mix_sfx(events, dur, out_wav):
    """Mix the sounds sample by sample (16-bit mono, 44.1 kHz), soft-limited; plain Python, no numpy."""
    import array
    import wave
    sr = 44100
    cache, buf = {}, array.array("f", bytes(4 * int(dur * sr + sr)))
    for t, name, gain in events:
        if name not in cache:  # "sound@1.07" = that sound pitched up 7 %
            base, _, rate = name.partition("@")
            fx = ["-af", f"asetrate={int(sr * float(rate))},aresample={sr}"] if rate else []
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(SFX, f"{base}.mp3"), *fx, "-f", "s16le",
                                  "-ac", "1", "-ar", str(sr), "-"], capture_output=True, check=True).stdout
            cache[name] = array.array("h", raw)
        src, at = cache[name], int(max(0.0, t) * sr)
        n = min(len(src), len(buf) - at)
        for i in range(n):
            buf[at + i] += src[i] * gain
    peak = max(1.0, max(abs(x) for x in buf) / 30000)
    pcm = array.array("h", (int(x / peak) for x in buf[:int(dur * sr)]))
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def render(spec, wd, name):
    wd = os.path.abspath(wd)
    os.makedirs(wd, exist_ok=True)
    shutil.copy(os.path.join(GEN, "reel", "gsap.min.js"), wd)
    html = open(os.path.join(HERE, "quick.html"), encoding="utf-8").read().replace("__SPEC__", json.dumps(spec, ensure_ascii=False))
    page = os.path.join(wd, "quick.html")
    open(page, "w", encoding="utf-8").write(html)
    silent = os.path.join(wd, "silent.mp4")
    asyncio.run(capture(page, silent, spec["dur"]))
    dur = spec["dur"]
    sfx = os.path.join(wd, "sfx.wav")
    mix_sfx(sound_events(spec), dur, sfx)
    out = os.path.join(wd, f"{name}.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", sfx,
                    "-af", f"afade=t=out:st={dur - 0.4:.2f}:d=0.4", "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-shortest", out], check=True)
    os.remove(silent)
    os.remove(sfx)
    return out


def rate_unit(plan):
    """0.5 or 50? When the question does not say it, the checking writer is told which one the query returns - the same
    rate in the other unit is no mistake (Trips And Users, 2026-12-26). When the question says it, it is not told."""
    q, sel = plan.get("question", plan.get("title", "")), plan["lines"][0]
    if re.search(r"%|percent|\bpct\b|fraction|decimal between|\b0(\.0+)? ?(-|to|and) ?1", q, re.I):
        return ""
    if re.search(r"\b100(\.0+)?\b", sel) and re.search(r"/|\bAVG\(", sel, re.I):
        return "(give the rate as a percentage, 0-100)"
    if re.search(r"AVG\(\s*CASE\b|/\s*(COUNT|SUM|NULLIF)\(", sel, re.I):
        return "(give the rate as a fraction, 0-1, not a percentage)"
    return ""


def reference_sql(plan, db, attempts=(3, 4, 1)):
    """An independent solution from a DIFFERENT AI writer (Groq first), for the random-data answer check."""
    from generate import ask_writer
    cols = [d[0] for d in db.execute("\n".join(plan["lines"])).description]
    tables = [{"name": t["name"], "columns": t["columns"], "rows": t["rows"]} for t in plan["tables"]]
    question = plan.get("question", plan.get("title", ""))
    if str(plan.get("qid", "")).startswith("QUK") and plan.get("topic") in SIMPLE:
        question += f" (In detail: {SIMPLE[plan['topic']]})"
    prompt = (REF_PROMPT.replace("__COLS__", ", ".join(cols)).replace("__Q__", question).replace("__UNIT__", rate_unit(plan))
              .replace("__T__", json.dumps(tables, ensure_ascii=False)))
    for attempt in attempts:  # default: Groq, GitHub Models, then Gemini
        try:
            ans = ask_writer(prompt, attempt)
            if ans and ans.get("sql"):
                # a solution our database cannot run proves nothing (PERCENTILE_CONT(salary, 0.5), Median Salary,
                # 2026-12-26: a correct plan was lost to it): ask the next writer
                db.execute(re.sub(r";\s*$", "", ans["sql"].strip())).fetchall()
                return ans["sql"]
        except Exception as e:  # noqa: BLE001
            print(f"  reference writer {attempt} failed ({e})", flush=True)
    raise ValueError("no independent solution available to check the query; try again later")


SQL_WORDS = r"\b(SELECT|DISTINCT|JOIN|LEFT JOIN|RIGHT JOIN|CROSS JOIN|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT|OFFSET|IS NULL|IS NOT NULL|COUNT|SUM|AVG|MIN|MAX|IN|NOT IN|EXISTS|UNION|CASE)\b"


def check_trick(plan):
    """The trick line must exist, be short, and only name SQL words the query really uses."""
    tr = str(plan.get("trick", "")).strip()
    if not tr or len(tr) > 44:
        raise ValueError('add "trick": one line <= 40 chars with the key idea, e.g. "LEFT JOIN + IS NULL = no match"')
    q = " ".join(plan.get("lines", [])).upper()
    bad = [w for w in re.findall(SQL_WORDS, tr.upper()) if not re.search(rf"\b{w}\b", q)]
    if bad:
        raise ValueError(f'the trick names {bad}, but the query does not use it - the trick must describe THIS query')


def tie_break(plan, db, ref, err):
    """user 2026-12-22: when the plan and the reference disagree, a 3rd solution from Gemini (both keys, as
    ask_writer rotates them) decides - 2 of 3 agreeing wins. The reference itself is sometimes wrong (e.g. Groq
    dropping Consecutive Numbers' 3-in-a-row condition), which used to reject correct plans."""
    try:
        gem = reference_sql(plan, db, attempts=(1, 2))
    except ValueError:
        raise err
    print(f"  tie-break solution (Gemini): {gem.strip()[:160]!r}", flush=True)
    try:
        same_answer(plan, gem)
    except ValueError:
        raise err  # Gemini agrees with neither or with the reference: the plan is wrong
    try:
        same_answer({**plan, "lines": [re.sub(r";\s*$", "", ref.strip())]}, gem)
        raise err  # cannot happen (plan = gem != ref = gem); keep it safe
    except ValueError:
        pass
    print("  plan agrees with Gemini (2 of 3): the reference solution was wrong - accepted", flush=True)


def tidy_lines(plan):
    """user 2026-12-25: put back together what the AI split - a subquery or the SELECT columns over several lines, "ON ..." on its own line -
    and split two clauses written on one line, like the main reels do. Each joined line keeps its first note."""
    from make_reel import merge_open_lines, split_clauses
    lines = [str(x) for x in plan.get("lines") or [] if str(x).strip()]
    notes = plan.get("notes") or []
    paired = len(notes) == len(lines)
    v = {"lines": [{"code": c, "note": notes[i] if paired else None} for i, c in enumerate(lines)]}
    merge_open_lines(v, drop_alias=False)
    joined = []
    for l in v["lines"]:  # "SELECT day," + "ROUND(AVG(...)) AS rate" -> one line (Trips And Users, 2026-12-26)
        prev, k = (joined[-1]["code"] if joined else ""), kind(l["code"])
        if prev and not re.match(r"(WITH|UNION|EXCEPT|INTERSECT|OFFSET)\b", l["code"], re.I) and (
                k is None and (kind(prev) == "SELECT" or prev.endswith(","))
                or k in ("AND", "OR") and kind(prev) == "SELECT"):
            joined[-1] = {**joined[-1], "code": prev + " " + l["code"]}
        else:
            joined.append(l)
    out = split_clauses(joined)
    plan["lines"] = [l["code"] for l in out]
    if paired and all(l.get("note") for l in out):
        plan["notes"] = [l["note"] for l in out]


def ask_plan(item, tries=3):
    """item = {"qid": "QUK001", "n": 1, "topic": "Consecutive Numbers"}"""
    from generate import ask_writer
    prompt = PROMPT + f"\nThe question for Quick SQL #{item['n']}: {item['topic']}\n"
    if item["topic"] in SIMPLE:
        prompt += f"Use exactly this question and these tables (you choose the data): {SIMPLE[item['topic']]}\n"
    last = None
    for attempt in range(1, tries + 1):
        p = prompt + (f"\n\nYour last plan was rejected: {last[0]}\nFix it. Last plan: {json.dumps(last[1], ensure_ascii=False)}" if last else "")
        plan = ask_writer(p, attempt if attempt != 3 else 5)  # keep Groq free for the reference solution
        try:
            plan.update(qid=item["qid"], n=item["n"], topic=item["topic"])
            if not plan.get("question"):
                raise ValueError('add "question": the exact interview question')
            check_trick(plan)
            tidy_lines(plan)
            db = check_plan(plan)
            check_simple(plan)
            notes = plan.get("notes") or []
            if len(notes) != len(plan["lines"]) or any(not str(x).strip() or len(clean(x)) > 46 for x in notes):
                raise ValueError(f'"notes" needs exactly one short English note (<= 40 chars) per query line '
                                 f'({len(plan["lines"])} lines, you gave {len(notes)})')
            ref = reference_sql(plan, db)
            print(f"  reference solution: {ref.strip()[:160]!r}", flush=True)
            try:
                same_answer(plan, ref)
            except ValueError as e:
                tie_break(plan, db, ref, e)
            try:
                spec = build_events(plan, db)
            except Exception as e:  # noqa: BLE001 - a DuckDB error in a step query: let the AI simplify
                if isinstance(e, ValueError):
                    raise
                raise ValueError(f"a step of the query could not be shown ({str(e).splitlines()[0][:120]}); simplify the query")
            return plan, spec
        except (ValueError, KeyError, TypeError, StopIteration, AttributeError) as e:
            print(f"  quick plan rejected (attempt {attempt}): {e}", flush=True)
            last = (str(e) or type(e).__name__, plan)
    raise ValueError("no usable quick-reel plan")


SIMPLE_LINES, SIMPLE_LINE_MAX, SIMPLE_TABLES = 5, 80, 2


def check_simple(plan):
    """user 2026-12-27: a quick reel shows a simple query. Only for new quick reels (the main reels share check_plan)."""
    lines, q = plan["lines"], " ".join(plan["lines"])
    if len(lines) > SIMPLE_LINES:
        raise ValueError(f"the query has {len(lines)} lines: a quick reel needs a SIMPLE query of 3-{SIMPLE_LINES} lines")
    if re.search(r"\(\s*SELECT\b", q, re.I) or re.search(r"\bOVER\s*\(", q, re.I):
        raise ValueError("no subquery and no window function: a quick reel needs a SIMPLE query")
    if len(plan["tables"]) > SIMPLE_TABLES:
        raise ValueError(f"use at most {SIMPLE_TABLES} tables")
    for l in lines:
        if len(l) > SIMPLE_LINE_MAX:
            raise ValueError(f'line "{l}" is too long: {len(l)} characters, the limit is {SIMPLE_LINE_MAX}. Keep it on ONE line and use shorter names')


def quick_cover(plan, out_jpg):
    """Designed cover like the full reels' (reel/thumb.html), in English: series pill, title + emoji, topic, query."""
    import make_reel
    names = ["neon", "ocean", "fire", "candy", "matrix", "gold"]
    emo = re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "\n".join((plan.get("caption") or "").split("\n")[:2]))  # line 1 is the search line (no emoji)
    data = {"part": plan.get("n"), "hook": clean(plan.get("title", "")).rstrip("?") + "?" if "?" in plan.get("title", "") else clean(plan.get("title", "")),
            "emoji": emo[0] if emo else "⚡", "topic": plan.get("topic", ""),
            "code": " ".join(plan["lines"])[:150], "theme": make_reel.THEMES[names[(plan.get("n") or 0) % len(names)]],
            "interview": False, "pill": f"⚡ QUICK SQL<i>·</i>#{plan.get('n')}",
            "foot": "Save it<i>·</i>Asked in interviews 🔥"}
    asyncio.run(make_reel.render_thumb(data, out_jpg))
    return out_jpg


def make_quick(item, out_root):
    qid = item["qid"]
    wd = os.path.join(out_root, f"quick_{qid}")
    plan, spec = ask_plan(item)
    plan["cover_at"] = round(spec["intro"] - 0.5, 2)  # cover = the topic card (question typed, no answer) - user 2026-12-20
    os.makedirs(wd, exist_ok=True)
    json.dump(plan, open(os.path.join(wd, "plan.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"  quick reel {qid}: {len(plan['tables'])} table(s), {spec['dur']} s", flush=True)
    video = render(spec, wd, qid)
    try:
        plan["cover_jpg"] = quick_cover(plan, os.path.join(wd, f"{qid}.jpg"))
    except Exception as e:  # noqa: BLE001 - no designed cover: the topic-card frame is used instead
        print(f"  quick cover failed ({e})", flush=True)
    return video, plan


if __name__ == "__main__":
    from generate import load_env
    load_env()
    args = sys.argv[1:]
    out = os.path.join(GEN, "out")
    if args[:1] == ["--plan"]:  # re-render a saved plan
        plan = json.load(open(args[1], encoding="utf-8"))
        db = check_plan(plan)
        spec = build_events(plan, db)
        wd = args[2] if len(args) > 2 else os.path.dirname(os.path.abspath(args[1]))
        print(render(spec, wd, plan.get("qid", "QUK000")))
    else:  # python quick_reel.py "Consecutive Numbers" [n]
        n = int(args[1]) if len(args) > 1 else 0
        print(make_quick({"qid": f"QUK{n:03d}", "n": n, "topic": args[0]}, out)[0])

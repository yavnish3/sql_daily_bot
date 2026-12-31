"""Make the next topic."""

import csv
import hashlib
import json
import os
import re
import sys
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCHED = os.path.join(ROOT, "scheduler")
CONTENT = os.path.join(HERE, "content")
OUT = os.path.join(HERE, "out")
TOPICS = os.path.join(HERE, "topics.csv")
CAROUSELS = os.path.join(SCHED, "carousels.json")
POSTED = os.path.join(SCHED, "posted_posts.csv")
STOCK = int(os.environ.get("STOCK", "5"))
MODELS = [os.environ.get("GEMINI_MODEL", "gemini-3-flash-preview"), "gemini-flash-latest",
          "gemini-flash-lite-latest", "gemini-3.1-flash-lite"]


def _healthy_order(models):
    """Use the watchdog's latest model check (scheduler/model_health.json): models that did not answer go last."""
    try:
        h = json.load(open(os.path.join(SCHED_DIR_FOR_HEALTH, "model_health.json"), encoding="utf-8"))
        if time.time() - h.get("checked", 0) < 12 * 3600:
            down = set(h.get("down", []))
            return [m for m in models if m not in down] + [m for m in models if m in down]
    except (OSError, ValueError):
        pass
    return models


SCHED_DIR_FOR_HEALTH = os.path.join(os.path.dirname(HERE), "scheduler")
MODELS = _healthy_order(MODELS)
EXAMPLES = ["SQL045", "SQL068"]
MAX_PART = 4
SLIDE_TYPES = {"concept", "code", "table", "compare", "mistake", "recap"}

sys.path.insert(0, HERE)


def load_env():
    path = os.path.join(ROOT, "..", ".env")
    if os.path.exists(path):
        for line in open(path):
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def carousels():
    with open(CAROUSELS, encoding="utf-8") as f:
        return json.load(f)


def posted_ids():
    with open(POSTED, encoding="utf-8") as f:
        return {r["id"] for r in csv.DictReader(f)}


def stock_left():
    done = posted_ids()
    return [pid for pid in carousels() if pid not in done]


def topics():
    with open(TOPICS, encoding="utf-8") as f:
        return list(csv.DictReader(f))


SQL_FACTS = """SQL facts that are often stated wrongly - state them exactly like this:
- Window frame: with ORDER BY and no ROWS/RANGE clause, the default frame is RANGE BETWEEN UNBOUNDED PRECEDING
  AND CURRENT ROW (a running total / running average, ties included). Without ORDER BY the frame is the whole
  partition. A rolling N-row window needs ROWS BETWEEN N-1 PRECEDING AND CURRENT ROW.
- COUNT(*) counts all rows; COUNT(col) skips NULLs; SUM / AVG / MIN / MAX ignore NULLs (AVG divides by non-NULL count).
- NULL = NULL is not true (unknown); use IS NULL. NOT IN (subquery) returns no rows if the subquery has a NULL.
- WHERE runs before GROUP BY and SELECT, so it cannot use a SELECT alias or an aggregate (use HAVING).
- A LEFT JOIN with a WHERE filter on the right table's column drops the NULL rows (acts like INNER JOIN);
  put that filter in ON to keep them.
- UNION removes duplicates, UNION ALL keeps them. BETWEEN includes both ends.
- RANK leaves gaps after ties (1,1,3), DENSE_RANK does not (1,1,2), ROW_NUMBER is always unique.
- Without ORDER BY, row order (and which rows LIMIT returns) is not guaranteed.
- DELETE / UPDATE without WHERE changes every row. TRUNCATE cannot be rolled back in MySQL (it can in PostgreSQL).
- DISTINCT applies to the whole selected row, not only the first column."""

RULES = """
You write Instagram carousel posts for "The 30 sec developers" (@the30secdev), an Indian SQL-teaching page.
Language: friendly desi Hinglish (Roman script), like a dost explaining. Words like
"bole toh", "yaar", "bhai", "simple funda", desi analogies (chai, Swiggy, cricket,
UPI, Aadhaar...). Technical terms stay in English. Accurate SQL only.
TEACH SO A BEGINNER UNDERSTANDS (user 2026-12-10): never jump from the table straight to a long query.
Every slide must teach something; a note explains WHY using the real values of the example table
(e.g. "101 ki 2024 row: pichli salary 50000, isliye hike 20%"). No filler notes ("interview mein super hit",
"real life problem", "pro move") - if a note teaches nothing, leave it out.
SLIDE PLAN for a "write a query" question (slides 1-6):
  1 concept "Sawaal" - what we must find, then "Socho:" 2-3 points = the logic in plain words, step by step
  2 table - the sample data
  3 code - the FULL query
  4 concept "Breakdown" - each point = one clause + what it does WITH real values from the table
  5 table "Dry run" - the in-between table after the key step (show the new column, e.g. prev_salary)
  6 table "Result" - the exact answer to the hook's question (highlight the answer row); if the hook asks
    for the top / one person, the query must return only that (LIMIT / RANK = 1), not everyone
SLIDE PLAN for an "A vs B" difference question (slides 1-6):
  1 concept - the question + one line for A and one line for B
  2 table - one small example table used for both
  3 code - A on that table + what it returns (in the note)
  4 code - B on the same table + what it returns (in the note)
  5 compare - A vs B key differences
  6 concept - "Kab kya use karein" + the 2-line interview answer
SLIDE PLAN for a "What is X?" definition question (slides 1-6):
  1 concept - point 1 = the crisp one-line definition, then 1-2 simple points
  2 table or code - a small real example
  3 concept "Kaise kaam karta hai" - step by step on that example
  4 table or code - the result / effect on the rows
  5 concept or compare - types / rules / what it is NOT
  6 concept - the 2-line interview answer
INTERVIEWER FOLLOW-UP (user 2026-12-13): slide 6 has NO note; instead it has
  "followup": {"q": "the next question a real interviewer asks about this answer (<= 60 chars, Hinglish)",
               "a": "the 1-line answer with the key SQL word in **bold** (<= 110 chars)"}
  e.g. {"q": "Agar do log ki salary same ho to?", "a": "**DENSE_RANK** lagao, ROW_NUMBER nahi - same salary ko same rank milegi."}
Other (concept) topics: definition first, then a small example, how it works step by step on that example,
the result, and one deeper point - same "teach with real values" rule.
Accuracy: example tables, query and result must match each other exactly - the query is RUN on the sample
table and compared with the result slide. Use the SAME table and column names in the sample table and the query. No speed claims
unless generally true for MySQL and PostgreSQL; prefer correctness reasons (NULL-safe, readable).

Return ONE JSON object with exactly these keys:
  id, part, module, topic, next, hook, cover_sticker, slides, caption, revisit_of
Rules:
- "slides" = EXACTLY 8 slides. Slide 7 has type "mistake", slide 8 has type "recap".
  Slides 1-6 use types: concept, code, table, compare (use at least one code and
  one table or compare). Follow the examples' fields exactly:
    concept: title, sticker, points (2-4), optional note + who
    code:    title, sticker, file (name.sql), code, optional note + who
    table:   title, sticker, columns, rows, optional highlight (row indexes), note, who
    compare: title, left {label, points(3)}, right {label, points(3)}, optional note + who
    mistake: wrong, right, why
    recap:   points (4)
- "who" labels: SIMPLE BHASHA MEIN, BHAI TIP 💡, PRO MOVE, FUN FACT, INTERVIEW TIP, DHYAAN DO.
- Formatting: [[word]] = highlighted words in titles/hook (1 per title),
  **bold** for key words in points/notes. Max 1 emoji per point.
- KEEP IT SHORT so it fits 1080x1350 slides:
  hook <= 40 chars, MAX 3 short lines on the cover, SHORT words (big cover font) and [[only 1-2 short words]],
  topic <= 22 chars, title <= 28 chars, each point <= 48 chars, note <= 80 chars,
  code <= 9 lines and <= 32 chars per line, table <= 4 columns and <= 4 rows,
  cell <= 12 chars, compare points <= 22 chars, mistake wrong/right <= 70 chars.
- "next": the topic of the following post (short, <= 18 chars), a natural next step that is a NEW topic
  (NOT in the covered list below and not this post's topic).
- "caption": hook line + emoji, blank line, "Is post mein:" + 4-5 "✅ ..." lines,
  blank line, "💬 Comment karo: <one short question about this post with a one-word / one-number answer,
  e.g. 'Is query ka output kitni rows dega?'>", blank line,
  "SQL Series · Part {part}", "Save karo 📌 · Dost ko bhejo 🔁 · Follow karo @the30secdev daily SQL ke liye!",
  blank line, exactly 5 hashtags starting with #sql: the most topic-specific ones (user 2026-12-13: 4-5 focused tags, not 30),
  then broad ones (#sqlinhindi #learnsql #dataanalyst #datascience #coding ...). No duplicates.
- Prefer a NEW topic. Each covered topic below shows what that post explained.
  You MAY continue a covered topic with another part when it needs more detail
  (something important missing or explained too shallowly in ALL its earlier parts).
  Then set "revisit_of": "<id of the FIRST post of that topic>", give it its own clear name (never add
  "Part N" to a name), explain ONLY new material or explain it clearly better, and never repeat points from
  any earlier part. Use a different example table, story and angle than the earlier post (not the same format).
  For a new topic set "revisit_of": null. Prefer IMPORTANT beginner / intermediate topics that are
  used daily or asked in interviews (not niche / DBA-only depth).
"""


def gemini_keys():
    names = ["GEMINI_API_KEY"] + [f"GEMINI_API_KEY_{i}" for i in range(2, 10)]
    keys = [os.environ.get(n, "").strip() for n in names]
    keys += [k.strip() for k in os.environ.get("GEMINI_API_KEYS", "").split(",")]
    keys = list(dict.fromkeys(k for k in keys if k))
    if not keys:
        raise RuntimeError("GEMINI_API_KEY is not set")
    return keys


BACKUPS = [
    ("groq", "https://api.groq.com/openai/v1/chat/completions", ("GROQ_API_KEY",),
     os.environ.get("GROQ_MODELS", "openai/gpt-oss-120b,qwen/qwen3.8-27b")),
    ("cloudflare", "https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions", ("CF_API_TOKEN",),
     os.environ.get("CLOUDFLARE_MODELS", "@cf/openai/gpt-oss-120b,@cf/meta/llama-3.3-70b-instruct-fp8-fast")),  # user 2026-12-25; 10,000 free neurons a day
    ("github", "https://models.github.ai/inference/chat/completions", ("GH_MODELS_TOKEN", "GITHUB_TOKEN"),
     os.environ.get("GITHUB_MODELS", "openai/gpt-4.1-mini,openai/gpt-4o-mini,meta/Llama-3.3-70B-Instruct")),
    ("openrouter", "https://openrouter.ai/api/v1/chat/completions", ("OPENROUTER_API_KEY",),
     os.environ.get("OPENROUTER_MODELS", "google/gemma-4-31b-it:free,nvidia/nemotron-3-ultra-550b-a55b:free")),
]


def backup_options(name, model):
    """Groq's reasoning models spend the whole default budget thinking and return nothing:
    give them room, keep thinking short, and ask for a JSON object."""
    if name == "cloudflare":
        return {"max_tokens": 12000 if "gpt-oss" in model else 6000, **({"reasoning_effort": "low"} if "gpt-oss" in model else {})}
    if name != "groq":
        return {"max_tokens": 12000}
    opts = {"max_completion_tokens": 12000, "response_format": {"type": "json_object"}}
    if "gpt-oss" in model:
        opts["reasoning_effort"] = "low"
    elif "qwen3" in model:
        opts["reasoning_effort"] = "none"
    return opts


def ask_backup(prompt, only=None):
    import requests
    for name, url, key_vars, models in BACKUPS:
        if only and name != only:
            continue
        key = next((os.environ.get(v, "").strip() for v in key_vars if os.environ.get(v, "").strip()), "")
        if not key:
            continue
        if "{CF_ACCOUNT_ID}" in url:
            account = os.environ.get("CF_ACCOUNT_ID", "").strip()
            if not account:
                continue
            url = url.replace("{CF_ACCOUNT_ID}", account)
        for model in [m.strip() for m in models.split(",") if m.strip()]:
            try:
                r = requests.post(url, headers={"Authorization": f"Bearer {key}"},
                                  json={"model": model, "temperature": 0.9, **backup_options(name, model), "messages": [
                                      {"role": "user", "content": prompt + "\n\nAnswer with ONLY the JSON object."}]},
                                  timeout=300)
                if not r.ok:
                    print(f"{name} {model}: {r.status_code} {r.text[:100]}", flush=True)
                    continue
                text = r.json()["choices"][0]["message"]["content"] or ""
                answer = json.loads(text[text.index("{"):text.rindex("}") + 1])
                print(f"{name} {model}: answered", flush=True)
                return answer
            except (requests.RequestException, ValueError, KeyError, IndexError) as e:
                print(f"{name} {model}: failed ({type(e).__name__})", flush=True)
    return None


WRITERS = {1: "gemini", 2: "gemini", 3: "groq", 4: "github", 5: "gemini", 6: "backup"}


def ask_writer(prompt, attempt):
    """Rotate writers across attempts so one model's repeated mistake gets a second opinion."""
    w = WRITERS.get(attempt, "gemini")
    if w != "gemini":
        print(f"  writer for attempt {attempt}: {w}", flush=True)
        answer = ask_backup(prompt, None if w == "backup" else w)
        if answer is not None:
            return answer
        print(f"  {w} unavailable, using Gemini", flush=True)
    return ask_gemini(prompt)


def ask_gemini(prompt):
    import requests
    combos = [(m, k) for m in MODELS for k in gemini_keys()]  # best model on every key first, then the next model (user 2026-12-24)
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}}
    for attempt in range(3 * len(combos)):
        model, key = combos[attempt % len(combos)]
        tag = f"{model} (key {gemini_keys().index(key) + 1})"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        t0 = time.time()
        try:
            resp = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=120)
        except requests.RequestException as e:
            print(f"{tag}: no answer ({type(e).__name__}), trying again", flush=True)
            continue
        if resp.status_code in (429, 500, 503):
            print(f"{tag}: busy ({resp.status_code}), trying again", flush=True)
            if (attempt + 1) % len(combos) == 0:
                answer = ask_backup(prompt)
                if answer is not None:
                    return answer
                time.sleep(20 * (attempt + 1) // len(combos))
            continue
        resp.raise_for_status()
        print(f"{tag}: answered in {time.time() - t0:.0f}s", flush=True)
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(re.sub(r"^```(json)?|```$", "", text.strip()))
    raise RuntimeError("Gemini did not answer")


INTERVIEW_SLOTS = {1, 3}  # part % 5: 2 of every 5 topics (about 2 a day) are interview query questions
# user 2026-12-10: from SQL152 EVERY post is an interview question, cycle per 5 parts: 3 query, 1 difference, 1 definition
ALL_INTERVIEW_FROM = 152
QTYPE_CYCLE = ["query", "query", "difference", "query", "definition"]  # index = (part - 151) % 5


# Planned topics (user's list, 2026-11-29): important beginner/intermediate topics, taken in order.
PLANNED_CONCEPTS = ["COUNT(*) vs COUNT", "NULL in Aggregates", "ORDER BY 2 Columns", "OFFSET Pagination",
                    "INSERT INTO SELECT", "AUTO_INCREMENT", "CHECK Constraint", "Composite Key", "Primary vs Unique",
                    "ON DELETE CASCADE", "ROUND, CEIL, FLOOR", "STRING_AGG", "DDL DML DCL TCL", "3 Tables JOIN",
                    "Anti Join", "INTERSECT & EXCEPT", "UPDATE with JOIN", "DELETE with JOIN", "UPSERT",
                    "Scalar Subquery", "Temporary Table", "DATEDIFF & EXTRACT", "Clustered Index",
                    "Composite Index", "Materialized View", "Function vs Proc", "GRANT & REVOKE", "SAVEPOINT",
                    "SQL vs NoSQL", "OLTP vs OLAP"]
PLANNED_INTERVIEW = ["No-Order Customers", "Above Dept Average", "Dept Count with 0", "Customer 1st Order",
                     "YoY Growth %", "Find Missing IDs", "Median Salary", "Odd / Even Rows", "Swap Gender",
                     "Pass All Subjects"]
# most-asked interview questions not covered yet (user 2026-12-10), in order; type must match the slot
PLANNED_QUESTIONS = [
    ("query", "2nd Highest per Dept"), ("difference", "Primary vs Foreign Key"), ("query", "Products Never Sold"),
    ("definition", "What is Deadlock"), ("query", "Managers with 5+ Reports"), ("query", "Bought All Products"),
    ("difference", "JOIN vs Subquery"), ("query", "Rising Temperature"), ("definition", "Candidate & Super Key"),
    ("query", "Highest Avg Salary Dept"), ("query", "Repeat Customers"), ("difference", "CTE vs Temp Table"),
    ("query", "Same Salary Employees"), ("definition", "Isolation Levels"), ("query", "Request Accept Rate"),
    ("query", "Top Category per Month"), ("difference", "Clustered vs Non-Clust."), ("query", "Students & Exams"),
    ("definition", "What is a Cursor"), ("query", "Last Person in Bus"), ("query", "Price on a Date"),
    ("difference", "ISNULL vs COALESCE"), ("query", "Biggest Single Number"), ("definition", "Dirty Read"),
    ("query", "Tree Node Type"), ("query", "Employee Hierarchy"), ("difference", "View vs Table"),
    ("query", "Exchange Seats"), ("definition", "Types of Constraints")]
# user 2026-12-23: from SQL203 (200-202 were made the old way) EVERY post is a real-life SCENARIO "write a query"
# question set at a REAL, well-known company (a different one each time) with realistic sample data; never claims the
# company asked it in an interview. The full reel shows the query on a LIVE table. Taken in order, then the AI picks.
SCENARIO_FROM = 203
COMPANIES = ("Swiggy, Zomato (food delivery), Flipkart, Amazon, Myntra, Blinkit (shopping), PhonePe, Google Pay, CRED, "
             "Paytm (payments), Uber, Ola, Rapido (rides), Netflix, Spotify, YouTube, Hotstar (streaming), "
             "LinkedIn, Naukri (jobs), Instagram, WhatsApp (social), Google, Microsoft (tech), IRCTC, MakeMyTrip (travel)")
# user 2026-12-24: the main reels' questions + queries come from a hand-checked bank (real, frequently asked interview
# problems; solutions written by hand and verified on the live-table engine), not from the AI. In order; after it
# runs out the AI picks again.
BANK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "interview_bank.json")


def interview_bank():
    try:
        return json.load(open(BANK_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return []


def next_bank_topic(prefer=None):
    """The question for the next main reel: the promised one if it is in the bank and not done yet, else the first
    bank question not done; None when every question is done (user 2026-12-24: then no new main reel is made)."""
    done = {str(t["topic"]).strip().lower() for t in topics()}
    todo = [q["topic"] for q in interview_bank() if q["topic"].strip().lower() not in done]
    if prefer and prefer.strip().lower() in {t.lower() for t in todo}:
        return next(t for t in todo if t.lower() == prefer.strip().lower())
    return todo[0] if todo else None


def bank_entry(topic):
    t = re.sub(r"\s+", " ", str(topic or "")).strip().lower()
    return next((q for q in interview_bank() if q["topic"].lower() == t), None)


PLANNED_SCENARIOS = ["Swiggy Top per City", "Flipkart No Orders"] + [q["topic"] for q in interview_bank()
                                                                     if q["topic"] != "Swiggy Top per City"]
PLANNED_NAMES = [n for _, n in PLANNED_QUESTIONS] + PLANNED_SCENARIOS
QTYPE_TEXT = {
    "query": ('an INTERVIEW QUERY QUESTION ("write a query"): one real SQL interview problem - the sample table(s),'
              ' what we must find, the FULL query, a clause-by-clause breakdown and the exact result rows.'),
    "difference": ('an INTERVIEW DIFFERENCE QUESTION ("A vs B"): what the interviewer asks, a side-by-side'
                   ' "compare" slide, the key differences point by point, one small query / table example showing'
                   ' each side, when to use which, and a 2-line answer to say in the interview.'),
    "definition": ('an INTERVIEW DEFINITION QUESTION ("What is X?"): the FIRST slide after the cover gives the crisp'
                   ' one-line definition (never later), then a simple real'
                   ' example with a small table or query, the types / rules if any, a common wrong answer, and a'
                   ' 2-line answer to say in the interview.'),
}
QTYPE_NEXT = {
    "query": 'a real SQL interview "write a query" question (e.g. "Duplicate Emails", "Dept Top Earner")',
    "difference": 'a classic SQL interview "A vs B" difference question (e.g. "DELETE vs TRUNCATE")',
    "definition": 'a classic SQL interview "What is X?" definition question (e.g. "What is a Cursor")',
}


def planned_next(part, current_topic=""):
    """The next topic from the planned list (interview list for interview slots); None when the list is used up."""
    base = lambda t: re.sub(r"\s+part\s*\d+$", "", (t or "").strip().lower())  # "X Part 2" counts as done
    done = {base(t["topic"]) for t in topics()} | {base(current_topic)}
    for name in os.listdir(CONTENT):  # every "Next" already promised by a post before this one is taken
        m = re.fullmatch(r"SQL(\d{3})\.json", name)
        if m and int(m.group(1)) < part:
            try:
                done.add(base(json.load(open(os.path.join(CONTENT, name), encoding="utf-8")).get("next")))
            except (OSError, ValueError):
                pass
    if part + 1 >= SCENARIO_FROM:
        return next((n for n in PLANNED_SCENARIOS if base(n) not in done), None)
    if part + 1 >= ALL_INTERVIEW_FROM:  # a skipped (already covered) planned question is simply passed over
        want = qtype(part + 1)
        return next((n for t, n in PLANNED_QUESTIONS if t == want and base(n) not in done), None)
    pool = PLANNED_INTERVIEW if is_interview(part + 1) else PLANNED_CONCEPTS
    return next((t for t in pool if base(t) not in done), None)


def is_interview(part):
    return part >= ALL_INTERVIEW_FROM or part % 5 in INTERVIEW_SLOTS


def qtype(part):
    """query / difference / definition for an interview post (always "query" before SQL152)."""
    if part >= SCENARIO_FROM:
        return "query"
    return QTYPE_CYCLE[(part - 151) % 5] if part >= ALL_INTERVIEW_FROM else "query"


def build_prompt(pid, part, topic, feedback=None, previous=None):
    rows = topics()
    covered = "\n".join(
        f"{t['id']}: {t['topic']} ({t['module']}) - covered: {t.get('description') or '-'}"
        + (f" [part of {t['revisit_of']}]" if t.get("revisit_of") else "")
        for t in rows)
    examples = "\n\n".join(open(os.path.join(CONTENT, f"{e}.json"), encoding="utf-8").read()
                           for e in EXAMPLES)
    want = (f'Topic for this post: "{topic}" (it was promised as "Next" in the previous post, '
            f'so keep EXACTLY this topic name).' if topic
            else "Choose the best next topic yourself (not in the covered list).")
    if is_interview(part):
        want += f' This is {QTYPE_TEXT[qtype(part)]} (module "Interview Prep").'
        want += " Follow the SLIDE PLAN for this question type exactly."
    if part >= SCENARIO_FROM:
        want += (" It is a REAL-LIFE SCENARIO question: a data analyst at the real company in the topic name needs"
                 " this data. The hook tells the business problem (e.g. \"Swiggy ko har city ka top customer chahiye\");"
                 " NEVER claim the company asked this in an interview and never say the data is real: it is SAMPLE data"
                 " shaped like that company's database. The sample tables look like that company's real tables: full"
                 " snake_case names (orders, customers, drivers, rides, payments, order_date, amount, city), realistic"
                 " Indian + international first names, real Indian cities, real dates YYYY-MM-DD, realistic amounts in"
                 " Rs (349, 1299, 2450), statuses like 'delivered' / 'failed' - never toy data (A, B, x1, 1, 2, 3)."
                 " The query answers it and the result answers the business question. It is a BIG multi-step interview question (user 2026-12-24:"
                 " main posts = complex queries): solve it with 2-3 CTEs (WITH a AS (...), b AS (...) then the main"
                 " SELECT), window functions like ROW_NUMBER / RANK / DENSE_RANK / LAG only inside the CTEs, each CTE"
                 " result <= 6 rows; the sample table <= 6 rows, <= 4 columns (the reel runs it on a live table).")
    bank = bank_entry(topic) if part >= SCENARIO_FROM else None
    if bank:  # the question, its sample tables and its solution are fixed (hand-checked)
        want += (" Use EXACTLY this interview question, these sample tables and this solution query - copy table names,"
                 " columns, rows and query lines exactly, change nothing; write everything else around them: "
                 + json.dumps({k: bank[k] for k in ("ask", "tables", "lines")}, ensure_ascii=False))
    planned = planned_next(part, topic or "")
    if planned:
        want += f' "next" MUST be exactly "{planned}".'
    elif part + 1 >= SCENARIO_FROM:  # user 2026-12-24: main questions come only from our own list
        want += ' "next" MUST be "" (empty): the next question is picked from our own list.'
    elif part + 1 >= ALL_INTERVIEW_FROM:
        want += (f' "next" MUST be {QTYPE_NEXT[qtype(part + 1)]}, <= 22 chars, one of the FAMOUS, most-asked SQL'
                 ' interview questions (the classics from LeetCode SQL 50 / top-50 interview lists / product-company'
                 ' rounds, e.g. Nth Highest Salary, Department Top 3, Consecutive Numbers, Game Play Analysis, Trips &'
                 ' Users, Friend Requests, Monthly Transactions, Confirmation Rate, Running Total, Median Salary,'
                 ' Gaps & Islands, Pivot Rows) that is NOT covered yet - never a niche or made-up question.'
                 ' Only if no famous new one is left: a harder follow-up of a covered'
                 ' interview question with its own new name (it becomes a revisit, deeper material only).')
    elif is_interview(part + 1):
        want += (' "next" MUST be the title of a real SQL INTERVIEW QUERY question (<= 18 chars, e.g. "Duplicate'
                 ' Emails", "Consecutive Logins", "Dept Top Earner"), not covered yet.')
    else:
        want += (' "next" must be an IMPORTANT beginner/intermediate concept that is asked in interviews or used'
                 ' daily (not a niche / deep / DBA-only topic, not an interview query question).')
    prompt = (f"{RULES}\n{SQL_FACTS}\nAlready covered topics:\n{covered}\n\nTwo example posts:\n{examples}\n\n"
              f'Now write post id "{pid}", part {part}. {want}')
    if feedback:
        prompt += (f"\n\nYour previous attempt did not fit on the slides: {feedback}\n"
                   f"Shorten those slides (fewer/shorter points, shorter code). Previous attempt:\n"
                   f"{json.dumps(previous, ensure_ascii=False)}")
    return prompt

STOP = {"aur", "and", "vs", "ka", "ki", "ke", "kya", "hai", "hain", "the", "of", "in", "sql", "kaise", "se", "mein",
        "kyun", "chahiye", "hota", "hote", "karo", "kab", "deep", "dive", "basic", "advanced", "intro",
        "database", "table", "tables", "query", "queries", "data"}


def words(text):
    out = set()
    text = re.sub(r"\b(partition|group|order)\s+by\b", r"\1by", text.lower())
    for w in re.findall(r"[a-z0-9_]+", text):
        if w in STOP or len(w) < 3:
            continue
        if len(w) > 5 and w.endswith("ing"):
            w = w[:-3]
        elif len(w) > 4 and re.search(r"(xes|ses|ches|shes)$", w):
            w = w[:-2]
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return out


def similar_topic(topic):
    new = words(topic)
    for t in topics():
        old = words(t["topic"])
        if old and (old <= new or new <= old):
            return t
    return None


FILLER = re.compile(r"super hit|real (life )?problem|interview mein (aata|pucha|poocha)|bahut (important|common)"
                    r"|must know|game changer|life saver", re.I)


COMMENT_FROM = 166
COMMENT_Q = {"query": "Is query ka output kitni rows dega? 👇",
             "difference": "Interview mein tum kaunsa farq sabse pehle bologe? 👇",
             "definition": "Ek line mein apni definition likho 👇"}


def ensure_comment(caption, part):
    """From SQL166 every caption asks for a comment (user 2026-12-13); the AI sometimes forgets the line."""
    if part < COMMENT_FROM or re.search(r"comment karo", caption, re.I):
        return caption
    line = f"💬 Comment karo: {COMMENT_Q.get(qtype(part), COMMENT_Q['query'])}"
    m = re.search(r"\n[^\n]*SQL Series", caption)
    return caption[:m.start()] + "\n" + line + "\n" + caption[m.start():] if m else caption.rstrip() + "\n\n" + line


def check_teaching(c, part):
    """Slide plan + 'teach with real values' rules (user 2026-12-10), for the interview posts from SQL152."""
    if part < ALL_INTERVIEW_FROM:
        return
    s = c["slides"]
    if part >= COMMENT_FROM:  # interviewer follow-up card on slide 6 (user 2026-12-13)
        fu = s[5].get("followup") if len(s) > 5 else None
        if not (isinstance(fu, dict) and str(fu.get("q", "")).strip() and str(fu.get("a", "")).strip()):
            raise ValueError('slide 6 needs "followup": {"q": interviewer\'s next question, "a": 1-line answer}')
        if len(re.sub(r"\*\*", "", fu["q"])) > 70 or len(re.sub(r"\*\*", "", fu["a"])) > 130:
            raise ValueError("followup too long: q <= 60 chars, a <= 110 chars")
        s[5].pop("note", None)
        s[5].pop("who", None)
    for i, sl in enumerate(s[:6]):
        if sl.get("note") and FILLER.search(sl["note"]):
            sl.pop("note", None)  # a note that teaches nothing is dropped
            sl.pop("who", None)
    t = [x.get("type") for x in s[:6]]
    qt = qtype(part)
    if qt == "query":
        if t[1] != "table" or t[2] != "code" or t[4] != "table" or t[5] != "table":
            raise ValueError("query question: follow the SLIDE PLAN - 2 table (sample), 3 code (full query), "
                             f"5 table (dry run), 6 table (result); you sent {t}")
        hook = re.sub(r"\[\[|\]\]", "", c["hook"]).lower()
        res = s[5]
        if (re.search(r"sabse|\btop\b|highest|lowest|kis(ko|ne|ka)\b|kaun", hook)
                and len(res.get("rows") or []) > 1 and not res.get("highlight")):
            raise ValueError("the hook asks for a specific answer: the result slide must show only that answer "
                             "(or highlight the answer row)")
    elif qt == "difference" and "compare" not in t:
        raise ValueError(f'difference question: one of slides 1-6 must be a "compare"; you sent {t}')
    elif qt == "definition" and t[0] != "concept":
        raise ValueError("definition question: slide 1 must be a concept slide that starts with the definition")


def validate(c, pid, part, promised=None):
    if is_interview(part):
        c["interview"] = True
        c["module"] = "Interview Prep"
        c["qtype"] = qtype(part)
    if part > 81 and c.get("caption"):
        c["caption"] = re.sub(r"(Part\s*\d+)\s*/\s*\d+", r"\1", c["caption"])  # no "Part 166/180"
        c["caption"] = ensure_comment(c["caption"], part)
    c["id"], c["part"] = pid, part
    for k in ("module", "topic", "hook", "slides", "caption"):
        if not c.get(k):
            raise ValueError(f"missing {k}")
    planned = planned_next(part, c.get("topic", ""))
    if planned:
        c["next"] = planned  # the next topic comes from the planned list, not from the AI
    elif part + 1 >= SCENARIO_FROM:
        c["next"] = ""  # user 2026-12-24: only questions from interview_bank.json, never an AI-picked one
    elif c.get("next") and len(c["next"]) > 22:
        raise ValueError(f'"next" topic "{c["next"]}" is too long; keep it <= 18 chars')
    if c.get("next") and not planned:
        nw = words(c["next"])  # reject only a next topic that adds nothing new to a covered one
        dup = next((t for t in topics() + [{"id": c.get("id", ""), "topic": c.get("topic", "")}]
                    if nw and nw <= words(t["topic"])), None)
        if dup:
            raise ValueError(f'"next" topic "{c["next"]}" is already covered'
                             f'{" (" + dup["id"] + " " + dup["topic"] + ")" if dup else ""}; pick a NEW next topic')
    if len(c["topic"]) > 24:
        raise ValueError(f'topic "{c["topic"]}" is {len(c["topic"])} chars; keep it <= 22 (short name)')
    if len(re.sub(r"\[\[|\]\]", "", c["hook"])) > 50:
        raise ValueError("hook is too long; keep it <= 45 chars")
    for sl in c["slides"]:  # "Result [[Result]]" -> "[[Result]]": drop a word repeated right after itself
        if isinstance(sl, dict) and sl.get("title"):
            sl["title"] = re.sub(r"\b(\w+)\s+(\[\[)?\1(\]\])?", lambda m: f"{m.group(2) or ''}{m.group(1)}{m.group(3) or ''}",
                                 sl["title"], flags=re.I)
    s = c["slides"]
    if len(s) != 8:
        raise ValueError(f"{len(s)} slides, need 8")
    if s[6].get("type") != "mistake" or s[7].get("type") != "recap":
        raise ValueError("slide 7 must be mistake, slide 8 recap")
    bad = [x.get("type") for x in s if x.get("type") not in SLIDE_TYPES]
    if bad:
        raise ValueError(f"unknown slide types {bad}")
    check_teaching(c, part)
    rows = topics()
    rv = c.get("revisit_of") or None
    if promised and promised in PLANNED_CONCEPTS + PLANNED_INTERVIEW + PLANNED_NAMES:  # a planned topic keeps its exact name
        c["topic"], c["revisit_of"] = promised, None
        return c
    if promised:
        c["topic"] = promised
        old = similar_topic(promised)
        rv = (old.get("revisit_of") or old["id"]) if old else None
    if rv:
        first = next((t for t in rows if t["id"] == rv), None)
        if not first:
            raise ValueError(f"revisit_of {rv} is not a covered id")
        rv = first.get("revisit_of") or rv
        n = 2 + sum(t.get("revisit_of") == rv for t in rows)
        if n > MAX_PART:
            raise ValueError(f"{rv} already has {n - 1} parts (max {MAX_PART}); pick another topic")
        # no "Part N" in names any more (user, 2026-11-30): keep the clean topic name, revisit_of still tracks it
        c["topic"] = re.sub(r"\s*part\s*\d+\s*$", "", c["topic"], flags=re.I).strip()
    else:
        old = similar_topic(c["topic"])
        if old:
            first = old.get("revisit_of") or old["id"]
            raise ValueError(f'topic "{c["topic"]}" is too close to {old["id"]} "{old["topic"]}". '
                             f"Pick a different topic, or if it needs more detail, "
                             f'set "revisit_of": "{first}" and cover only new material')
    c["revisit_of"] = rv
    return c


def upload_slide(png, pid):
    """Slides go up as JPG (user 2026-12-13): Instagram fetches .jpg, so a JPG original needs no Cloudinary
    transformation, and the grainy covers are ~6x smaller than PNG."""
    jpg = png[:-4] + ".jpg"
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", png, "-q:v", "2", jpg], check=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"  jpg conversion failed ({e}); uploading the PNG", flush=True)
        jpg = png
    name = os.path.basename(png)[:-4]
    upload(jpg, f"insta/post/{pid}/{name}", f"insta/post/{pid}", "image")


def upload(path, public_id, folder, kind):
    import requests
    cloud = os.environ["MEDIA_BASE_URL"].rstrip("/").rsplit("/", 1)[-1]
    key, secret = os.environ["CLOUDINARY_API_KEY"], os.environ["CLOUDINARY_API_SECRET"]
    params = {"public_id": public_id, "asset_folder": folder, "invalidate": "true",
              "overwrite": "true", "timestamp": str(int(time.time()))}
    to_sign = "&".join(f"{k}={params[k]}" for k in sorted(params)) + secret
    params.update(api_key=key, signature=hashlib.sha1(to_sign.encode()).hexdigest())
    for attempt in range(3):
        with open(path, "rb") as f:
            resp = requests.post(f"https://api.cloudinary.com/v1_1/{cloud}/{kind}/upload",
                                 data=params, files={"file": f}, timeout=300)
        if resp.ok:
            return
        print(f"  upload failed ({resp.status_code}): {resp.text[:150]}")
        time.sleep(10)
    raise RuntimeError(f"Could not upload {public_id}")


def check_query_runs(c):
    """Run the post's query on its own sample table (DuckDB); a wrong result / unknown column goes back to the AI."""
    try:
        from verify_sql import verify
        status, msg = verify(c)
    except Exception as e:  # noqa: BLE001 - the check itself must never stop a post
        print(f"  query check skipped ({e})", flush=True)
        return
    print(f"  query check: {status} - {msg}", flush=True)
    if status in ("bad", "mismatch"):
        raise ValueError(f"I ran your query on your sample table: {msg}. Make the sample table (same table and "
                         "column names as the query), the query and the result slide match exactly")


NO_CAROUSEL_FROM = 200  # user 2026-12-22: no new carousels (SQL163-199 already made still post); content is still made for the reel


def last_part():
    """The newest SQLxxx made: carousels.json stops growing at SQL199, so also count the content files."""
    ids = set(carousels()) | {n[:-5] for n in os.listdir(CONTENT) if re.fullmatch(r"SQL\d{3}\.json", n)}
    return max(ids)


def make_post(pid, part, topic):
    from render import render
    if part >= NO_CAROUSEL_FROM:
        render = lambda c, out: None  # noqa: E731 - no slides any more, only the content for the reel
    feedback = previous = best = None
    for attempt in range(1, 5):
        print(f"{pid}: asking AI (attempt {attempt}) topic={topic or 'auto'}", flush=True)
        raw = None
        try:
            raw = ask_writer(build_prompt(pid, part, topic, feedback, previous), attempt)
            c = validate(raw, pid, part, topic)
            if part >= SCENARIO_FROM and bank_entry(c.get("topic")):
                c["bank"] = bank_entry(c.get("topic"))  # the reel uses exactly this question + query
            check_query_runs(c)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            print(f"  bad answer: {e}", flush=True)
            feedback, previous = str(e), raw
            continue
        warn = render(c, OUT)
        if not warn:
            return c
        print(f"  slides too full: {warn}", flush=True)
        feedback, previous, best = warn, c, c
    if best is not None:
        print("  using the last valid attempt", flush=True)
        render(best, OUT)
        return best
    raise RuntimeError(f"{pid}: Gemini could not produce a valid post")

def main():
    load_env()
    args = sys.argv[1:]
    left = stock_left()
    need = STOCK - len(left)
    if "--count" in args:
        need = int(args[args.index("--count") + 1])
    if "--check" in args:
        print(f"Unposted carousels ready: {len(left)} (stock target {STOCK})")
        sys.exit(0 if need > 0 else 1)
    if "--preview" in args:
        need = 1
    kind = args[args.index("--kind") + 1] if "--kind" in args else "both"
    if kind == "quick":  # user 2026-12-20: runs take turns, this one makes only 1 quick reel
        quick_safely()
        return
    if "--preview" not in args and "--no-reel" not in args:
        fix_flagged_carousels()
        retry_missing_reels()
        if make_next_type():
            return  # this run's main reel was a new-type one
    if need <= 0:
        print(f"Stock is fine: {len(left)} unposted carousels ready.")
        if "--preview" not in args and "--no-reel" not in args and kind == "both":
            quick_safely()
        return

    for _ in range(need):
        data = carousels()
        last = last_part()
        part = int(last[3:]) + 1
        pid = f"SQL{part:03d}"
        prev_file = os.path.join(CONTENT, f"{last}.json")
        topic = None
        if os.path.exists(prev_file):
            topic = json.load(open(prev_file, encoding="utf-8")).get("next")
            if "--preview" not in args:
                topic = fix_promised_next(last, part, topic)

        if part >= SCENARIO_FROM:  # user 2026-12-24: main reels only for questions in our list
            topic = next_bank_topic(topic)
            if not topic:
                print("No new question left in generator/interview_bank.json: no new main reel this run "
                      "(add questions to the list to make more)", flush=True)
                break
        c = make_post(pid, part, topic)
        if "--preview" in args:
            print(json.dumps(c, ensure_ascii=False, indent=1))
            print(f"Preview only: see {os.path.join(OUT, pid)}")
            return
        folder = os.path.join(OUT, pid)
        slides = []
        if part < NO_CAROUSEL_FROM:
            slides = sorted(f for f in os.listdir(folder) if f.endswith(".png"))
            for s in slides:
                upload_slide(os.path.join(folder, s), pid)
            upload(os.path.join(folder, "caption.txt"), f"insta/post/{pid}/caption.txt",
                   f"insta/post/{pid}", "raw")

        with open(os.path.join(CONTENT, f"{pid}.json"), "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
        with open(TOPICS, "a", newline="", encoding="utf-8") as f:
            recap = next((x.get("points", []) for x in c["slides"] if x.get("type") == "recap"), [])
            desc = ", ".join(re.sub(r"\*\*|\[\[|\]\]", "", p) for p in recap)
            csv.writer(f).writerow([pid, c["module"], c["topic"], desc, c.get("revisit_of") or ""])
        if part < NO_CAROUSEL_FROM:
            data[pid] = {"caption": c["caption"].strip(), "slides": [s[:-4] + ".jpg" for s in slides]}
            with open(CAROUSELS, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        print(f"{pid}: ready ({c['topic']}), next: {c.get('next')}", flush=True)
        if "--no-reel" not in args:
            make_reel_for(c)
    if "--preview" not in args and "--no-reel" not in args and kind == "both":
        quick_safely()  # "--kind full" runs leave the quick reel to the next run


REELS_CSV = os.path.join(SCHED, "sql_reel_posts.csv")


def make_reel_for(c):
    pid = c["id"]
    try:
        sys.path.insert(0, os.path.join(HERE, "reel"))
        from make_reel import make_reel
        video, cover, sc = make_reel(c, OUT)
        upload(video, f"insta/reel/{pid}", "insta/reel", "video")
        upload(cover, f"insta/thumbnails/{pid}", "insta/thumbnails", "image")
        os.makedirs(os.path.join(CONTENT, "reels"), exist_ok=True)
        json.dump(sc, open(os.path.join(CONTENT, "reels", f"{pid}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)  # the watchdog checks the voice against this script
        caption = (sc.get("caption") or c["caption"]).strip()
        caption = ensure_comment(re.sub(r"(Part\s*\d+)\s*/\s*\d+", r"\1", caption), c["part"])
        with open(REELS_CSV, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([pid, c["module"], c["topic"], c.get("revisit_of") or "",
                                    f"Part {c['part']} | {c['topic']}", caption, ""])
        print(f"{pid}: reel ready", flush=True)
        return True
    except Exception as e:
        print(f"{pid}: reel failed ({type(e).__name__}: {e}); the carousel is still queued", flush=True)
        return False


TYPE_BANK, TYPE_STOCK = os.path.join(HERE, "type_bank.json"), int(os.environ.get("TYPE_STOCK", "3"))


def make_next_type():
    """user 2026-12-25: the 09:00 slot gets a new-type reel (TYPxxx) every day. The next hand-written entry of
    type_bank.json is made while fewer than TYPE_STOCK are waiting (generate.yml: 4 at 05:00, else 3). True when one was made; any problem -> False (a normal reel instead)."""
    try:
        read = lambda p: {r["id"] for r in csv.DictReader(open(p, encoding="utf-8-sig"))}
        have, posted = read(REELS_CSV), read(os.path.join(SCHED, "posted.csv"))
        sys.path.append(SCHED)
        from tg import stopped
        stop = stopped()    # a reel that the user stopped on Telegram does not count as ready
        waiting = [i for i in have if i.startswith("TYP") and i not in posted and i not in stop]
        fpath = os.path.join(CONTENT, "types_failed.json")
        failed = json.load(open(fpath, encoding="utf-8")) if os.path.exists(fpath) else {}
        spec = next((s for s in json.load(open(TYPE_BANK, encoding="utf-8"))
                     if s["id"] not in have and failed.get(s["id"], 0) < 3), None)
        if len(waiting) >= TYPE_STOCK or not spec:
            print(f"new-type reels: {len(waiting)} waiting, " + ("enough" if spec else "no new entry in type_bank.json"), flush=True)
            return False
    except (OSError, ValueError, KeyError) as e:
        print(f"new-type reels skipped ({type(e).__name__}: {e})", flush=True)
        return False
    tid = spec["id"]
    print(f"{tid}: new-type reel ({spec['type']}) on {spec['topic']!r}", flush=True)
    try:
        subprocess.run([sys.executable, "-u", os.path.join(HERE, "reel", "type_reel.py"), tid], check=True, timeout=5400)
        wd = os.path.join(OUT, f"type_{tid}")
        saved = json.load(open(os.path.join(wd, "saved.json"), encoding="utf-8"))
        upload(os.path.join(wd, f"{tid}.mp4"), f"insta/reel/{tid}", "insta/reel", "video")
        upload(os.path.join(wd, f"{tid}.jpg"), f"insta/thumbnails/{tid}", "insta/thumbnails", "image")
        os.makedirs(os.path.join(CONTENT, "reels"), exist_ok=True)
        for path, data in ((f"{tid}.json", saved["post"]), (os.path.join("reels", f"{tid}.json"), saved["script"])):
            json.dump(data, open(os.path.join(CONTENT, path), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        with open(REELS_CSV, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([tid, "Interview Prep", spec["topic"], "", f"{spec['topic']} | {spec['caption']['head']}",
                                    saved["post"]["caption"], ""])
        print(f"{tid}: new-type reel ready", flush=True)
        return True
    except Exception as e:  # noqa: BLE001
        failed[tid] = failed.get(tid, 0) + 1
        json.dump(failed, open(fpath, "w", encoding="utf-8"), indent=1)
        print(f"{tid}: new-type reel failed ({type(e).__name__}: {e}); try {failed[tid]}/3, making a normal reel", flush=True)
        return False


QUICK_CSV = os.path.join(SCHED, "quick_posts.csv")
QUICK_DIR = os.path.join(CONTENT, "quick")


def sync_quick_csv():
    """quick_posts.csv = every uploaded quick reel in generator/content/quick/ (so a run that could not save the
    CSV loses nothing: the next run rebuilds the missing rows). "hold": true in the JSON = never on Instagram."""
    rows, have = [], set()
    if os.path.exists(QUICK_CSV):
        with open(QUICK_CSV, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        have = {r["id"] for r in rows}
    for name in sorted(os.listdir(QUICK_DIR)) if os.path.isdir(QUICK_DIR) else []:
        qid = name[:-5]
        if not re.fullmatch(r"QUK\d{3}\.json", name) or qid in have:
            continue
        plan = json.load(open(os.path.join(QUICK_DIR, name), encoding="utf-8"))
        if plan.get("uploaded") and plan.get("caption") and not plan.get("hold"):
            rows.append({"id": qid, "topic": plan.get("topic", ""), "caption": plan["caption"], "dur": plan.get("dur", 12),
                         "cover": plan.get("cover_at", 2.5)})
    with open(QUICK_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "topic", "caption", "dur", "cover"], extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: r["id"]))


def make_next_quick():
    """Quick SQL series (user 2026-12-20): QUK001, QUK002, ... one FAMOUS interview question each, picked daily
    (generator/quick/voice_bank.json with a voice, then quick_reel.py FAMOUS, then the AI, both without); every on-screen state from DuckDB and
    the query checked against an independent AI solution on random data."""
    sys.path.insert(0, os.path.join(HERE, "quick"))
    from quick_reel import make_quick, pick_topic
    os.makedirs(QUICK_DIR, exist_ok=True)
    done = sorted(n for n in os.listdir(QUICK_DIR) if re.fullmatch(r"QUK\d{3}\.json", n))
    plans = [json.load(open(os.path.join(QUICK_DIR, n), encoding="utf-8")) for n in done]
    covered = [p.get("topic", "") for p in plans]
    fpath = os.path.join(QUICK_DIR, "_failed.json")
    failed = json.load(open(fpath, encoding="utf-8")) if os.path.exists(fpath) else {}
    # user 2026-12-29: quick reels with a Hinglish voice, hand-written interview questions (quick/voice_bank.json), 2 a day
    # (the third quick run of a day is the spare one). When the bank is empty: the old quick reels without a voice.
    import voice_quick
    todo = voice_quick.open_topics(plans, failed)
    entry = todo[0] if todo else None
    if entry and sum(1 for p in plans if p.get("made") == voice_quick.today()) >= voice_quick.A_DAY:
        return print(f"quick reel: today's {voice_quick.A_DAY} are made ({len(todo)} voice questions left)", flush=True)
    topic = entry["topic"] if entry else pick_topic(covered, failed)
    if not topic:
        return print("quick reel: no topic left", flush=True)
    n = len(done) + 1
    qid = f"QUK{n:03d}"
    print(f"{qid}: quick reel on {topic!r}", flush=True)
    try:
        video, plan = voice_quick.make(entry, n, OUT) if entry else make_quick({"qid": qid, "n": n, "topic": topic}, OUT)
        upload(video, f"insta/quick/{qid}", "insta/quick", "video")
        cover = plan.pop("cover_jpg", None)
        if cover and os.path.exists(cover):  # designed cover, like the full reels' (insta/thumbnails)
            upload(cover, f"insta/thumbnails/{qid}", "insta/thumbnails", "image")
            plan["has_cover"] = True
        dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                             capture_output=True, text=True).stdout.strip() or "12"
        plan["caption"] = re.sub(r"\[\[|\]\]|\*\*", "", plan.get("caption", "")).strip()
        plan["dur"], plan["uploaded"] = round(float(dur), 2), True
        json.dump(plan, open(os.path.join(QUICK_DIR, f"{qid}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        sync_quick_csv()
        print(f"{qid}: quick reel ready ({topic})", flush=True)
    except Exception as e:  # noqa: BLE001
        failed[topic] = failed.get(topic, 0) + 1
        json.dump(failed, open(fpath, "w", encoding="utf-8"), indent=1)
        print(f"{qid}: quick reel failed ({type(e).__name__}: {e}); topic tries {failed[topic]}/2", flush=True)


def quick_safely():
    """Exactly 1 quick reel (user 2026-12-20: Generate runs every 5 h and takes turns, quick run / full run)."""
    try:
        sync_quick_csv()
        make_next_quick()
    except Exception as e:  # noqa: BLE001 - quick reels must never break the Generate run
        print(f"quick reels skipped ({type(e).__name__}: {e})", flush=True)


FIX_QUEUE = os.path.join(SCHED, "fix_queue.json")


def fix_promised_next(last, part, topic):
    """From SQL152 every post is an interview question. If the previous post (made by older code) promised a
    non-interview "Next", switch it to the planned question: patch its JSON + captions and re-render its slides."""
    if part < ALL_INTERVIEW_FROM or not topic or topic in PLANNED_NAMES:
        return topic
    want = planned_next(part - 1)
    if not want or want == topic:
        return topic
    with open(os.path.join(SCHED, "posted_posts.csv"), encoding="utf-8") as f:
        if last in {r["id"] for r in csv.DictReader(f)}:
            return topic  # already on Instagram: keep its promise
    path = os.path.join(CONTENT, f"{last}.json")
    c = json.load(open(path, encoding="utf-8"))
    c["next"] = want
    c["caption"] = c.get("caption", "").replace(topic, want)
    json.dump(c, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    data = carousels()
    if last in data:
        data[last]["caption"] = data[last]["caption"].replace(topic, want)
        json.dump(data, open(CAROUSELS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    rows = list(csv.reader(open(REELS_CSV, encoding="utf-8-sig")))
    for r in rows[1:]:
        if r and r[0] == last:
            r[5] = r[5].replace(topic, want)
    with open(REELS_CSV, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    if int(re.sub(r"\D", "", last) or 0) >= NO_CAROUSEL_FROM:  # no carousel since SQL200: nothing to re-render
        print(f"{last}: 'Next' changed from {topic!r} to {want!r}", flush=True)
        return want
    try:
        q = json.load(open(FIX_QUEUE, encoding="utf-8"))
    except (OSError, ValueError):
        q = {}
    q.setdefault("carousels", [])
    if last not in q["carousels"]:
        q["carousels"].append(last)
    json.dump(q, open(FIX_QUEUE, "w", encoding="utf-8"), indent=1)
    fix_flagged_carousels()
    print(f"{last}: 'Next' changed from {topic!r} to the planned interview question {want!r}", flush=True)
    return want


def fix_flagged_carousels():
    """Re-render (with the layout auto-fixes) and re-upload carousels the watchdog flagged, if not posted yet."""
    try:
        q = json.load(open(FIX_QUEUE, encoding="utf-8"))
    except (OSError, ValueError):
        return
    from render import render
    with open(os.path.join(SCHED, "posted_posts.csv"), encoding="utf-8") as f:
        posted = {r["id"] for r in csv.DictReader(f)}
    left = []
    for pid in q.get("carousels", []):
        path = os.path.join(CONTENT, f"{pid}.json")
        if pid in posted or not os.path.exists(path):
            continue
        try:
            c = json.load(open(path, encoding="utf-8"))
            warn = render(c, OUT)
            folder = os.path.join(OUT, pid)
            for s in sorted(f for f in os.listdir(folder) if f.endswith(".png")):
                upload_slide(os.path.join(folder, s), pid)
            print(f"{pid}: carousel re-rendered and re-uploaded (watchdog fix){' - ' + warn if warn else ''}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"{pid}: carousel fix failed ({e})", flush=True)
            left.append(pid)
    q["carousels"] = left
    json.dump(q, open(FIX_QUEUE, "w", encoding="utf-8"), indent=1)


FIRST_AUTO, MAX_REEL_TRIES, RETRIES_PER_RUN = 82, 3, 2


def retry_missing_reels():
    with open(REELS_CSV, encoding="utf-8-sig") as f:
        have = {r["id"] for r in csv.DictReader(f)}
    todo = []
    for name in sorted(os.listdir(CONTENT)):
        pid = name[:-5]
        if not (name.endswith(".json") and pid[3:].isdigit() and int(pid[3:]) >= FIRST_AUTO) or pid in have:
            continue
        path = os.path.join(CONTENT, name)
        c = json.load(open(path, encoding="utf-8"))
        if c.get("reel_tries", 1) < MAX_REEL_TRIES:
            todo.append((path, c))
    for path, c in todo[:RETRIES_PER_RUN]:
        print(f"{c['id']}: reel missing, trying again (try {c.get('reel_tries', 1) + 1}/{MAX_REEL_TRIES})", flush=True)
        ok = make_reel_for(c)
        if not ok:
            c["reel_tries"] = c.get("reel_tries", 1) + 1
            with open(path, "w", encoding="utf-8") as f:
                json.dump(c, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    sys.path.append(os.path.join(HERE, "..", "scheduler"))
    import clean
    clean.install()     # no links in the public log
    main()

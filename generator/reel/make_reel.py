"""Make a reel."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.dirname(HERE)
sys.path.insert(0, GEN)

FPS = 30
VOICES = {
    "swara": ("edge", "hi-IN-SwaraNeural", "+30%", "deva"),
    "neerja_expressive": ("edge", "en-IN-NeerjaExpressiveNeural", "+20%", "roman"),
    "neerja": ("edge", "en-IN-NeerjaNeural", "+20%", "roman"),
    "gemini": ("gemini", "Laomedeia", None, "roman"),
}
ENGINE, VOICE, RATE, SCRIPT = VOICES["swara"]


def pick_voice():
    import random
    global ENGINE, VOICE, RATE, SCRIPT
    name = os.environ.get("REEL_VOICE") or "neerja_expressive"
    if name == "random":
        name = random.choice(list(VOICES))
    ENGINE, VOICE, RATE, SCRIPT = VOICES[name]
    print(f"  voice: {name}", flush=True)
    return name
GEMINI_TTS_MODELS = ["gemini-2.5-flash-preview-tts", "gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview",
                     "gemini-3.8-flash-lite-tts"]  # 2.5 first: the expressive voice the user approved
# tested 2026-11-29: 2.5 and 3.1 act [bracket] tags (no speech_metadata support); 3.8 / 3.8-lite need the style field
# (3.8-lite reads bracket tags aloud). 3.8 Flash TTS free tier = 10 requests/day.
TAG_MODELS = {"gemini-2.5-flash-preview-tts", "gemini-3.1-flash-tts-preview"}
# Gemini 3.8 TTS reads the text verbatim: mood goes in a speech_metadata "style" per piece (Interactions API),
# sounds / pauses inline as <laugh> / <short pause>.
STYLE_FOR = {"excited": "excited, high energy", "energetic": "energetic, quick and clear",
             "playful": "playful and light", "teasing": "teasing, fun", "confident": "confident and punchy"}
VOICE_BASE = "young Gen Z desi Indian tech creator talking to a friend in casual Hinglish, "


def tts_pieces(text):
    """'[excited] line one\n\n[energetic] line two' -> [(text, style), ...] for the 3.8 models."""
    out, style = [], "excited, high energy"
    for para in text.split("\n\n"):
        for chunk in re.split(r"(\[[a-z ]+\])", para):
            tag = re.fullmatch(r"\[([a-z ]+)\]", chunk.strip())
            if tag:
                if tag.group(1) == "laughs":
                    out.append(("<laugh>", style))
                else:
                    style = STYLE_FOR.get(tag.group(1), style)
            elif chunk.strip():
                out.append((chunk.strip(), style))
        if out:
            out[-1] = (out[-1][0] + " <short pause>", out[-1][1])
    return out
MAX_TEMPO = 1.35
GAP, HOOK_GAP, TAIL = 0.18, 0.1, 0.25
MIN_SECONDS, MAX_SECONDS = 20, 90

STYLE = """
You write the voiceover for a 45-75 second Instagram Reel of "The 30 sec developers" (@the30secdev, SQL in Hinglish).
GOAL: the viewer must actually UNDERSTAND the topic after watching. Teach it like a
good teacher talking to a friend: what it is, why it matters, how to use it (walk through
the example shown on screen), and what the result / output means. Every sentence must
teach something concrete. No filler, no hype, no "save karo / follow karo / comment karo" or
any question for the viewer in the last beat.
STORY: tell ONE mini story with named Indian people (e.g. Rahul, Amit, Priya) and ONE small example
table that you keep using through the whole reel, like a real-world interview trap.
NO QUIZ: do not ask the viewer to guess; spend that time SHOWING how it works.
The SQL must be 100% correct. Accuracy rules:
- A code "output" must be what that query really returns (rows / values, e.g. "Kabir" or
  "name: Kabir | Riya"), or for EXPLAIN the real plan line. Never a made-up timing as the output
  of a normal SELECT.
- No performance claims unless they are generally true for MySQL and PostgreSQL. Prefer
  correctness reasons (e.g. "NOT EXISTS is NULL-safe") over "X is faster than Y".
- Every number, table row and result shown must match each other and the query.
- Every person / value the voice names must be in the table on screen, and a final result must show ALL rows the
  query returns (e.g. WHERE rnk = 1 keeps the top earner of EVERY department, not only one department).
Language: simple, clear Hinglish, the voice is a young FEMALE creator (feminine verbs:
"batati hoon", "samjhati hoon"). Friendly and modern, but at most ONE light word like
"yaar" or "bhai" in the whole beat; no slang like "no cap", "fr", "bestie", "it's giving".

INTERVIEW "qtype" (in the post): "difference" = an "A vs B" interview question -> one of b2-b4 is a "compare"
  of both sides and a "demo" / "code" shows each side on real rows, end with the 2-line interview answer;
  "definition" = a "What is X?" interview question -> b1 STARTS with the crisp definition in its first sentence
  ("<X> matlab ...") and shows it on a "define" card right then, then a real example ("demo" / "code" / "flow"), then the 2-line interview answer.
INTERVIEW QUERY REELS (the post has "interview": true and qtype "query" or no qtype): the QUERY is the hero - one of b2-b4 must WRITE the full
  query line by line ("query", what + why of every clause), and a live "demo" dry run usually makes it click.
QUERY TOPICS: if the topic is an interview question / a query to write, the query is the hero.
Use this plan: b1 = the sample data ("table") and what we must find; b2 = ONE "query" walkthrough with
the FULL, runnable query (SELECT ... FROM ... ;, or the full CREATE/ALTER/INSERT/UPDATE/DELETE statement for DDL/DML topics like partitioning or indexes; 4-7 lines, one clause per line); its cap EXPLAINS each
clause in order in Hinglish (what it does and why) - do NOT just read the code aloud, e.g.
"Pehle users table lo, phir LEFT JOIN se har user ke orders jodo; jinka order nahi mila unka order id
NULL aata hai, aur WHERE wahi users rakhta hai" - so b2 may use 35-55 words; b3 = how the query runs on the
sample data / the result rows, as a live "demo" (the rows change step by step on screen); b4 = the final result / a second "demo" or the
trade-off. Most words go to explaining the query.

Use your OWN fresh example (new table / story / numbers), but the reel MUST TEACH every point in
"must_teach" (taken from the carousel): say each one clearly in the voice AND show it on screen
(a checklist / flow / compare / code / query item). Explain the WHY and the HOW, not only the what:
e.g. for SQL injection show the attacker's input, the query it turns into, and why that returns
every row. A viewer who only watches the reel must understand as much as the carousel reader.
DEFINITION (only when it helps): if the topic is a term the viewer may not know (a concept / jargon like
"Covering Index", "ACID", "UPSERT"), b1 defines it in its FIRST sentence ("<topic> matlab ...") with the "define"
visual. If the topic explains itself (an interview question, a familiar command, a "vs" comparison), SKIP the
definition card: b1 goes straight into the problem / story with the visual that fits best.

YOU DESIGN THE REEL for THIS topic (no fixed template). First decide how a viewer understands this topic best,
write that decision in "plan", then pick the visuals for b2-b4 (and galti). Keep it PRACTICAL: at least one of
b2-b4 shows real SQL working (a live "demo", a typed "query", or "code" with its real output). Good matches:
  - INSERT / UPDATE / DELETE / triggers / constraints -> live "demo" (rows change on screen, 2nd table if needed)
  - a query to write / interview question -> "query" typed line by line + "demo" dry run of the result
  - JOIN -> "venn" + a two-table "demo"        - GROUP BY / aggregates -> "bars" + "demo"
  - transactions / ACID / execution order -> "timeline" / "flow"
  - performance / indexes -> "stat", "compare" (slow vs fast), EXPLAIN "code"
  - theory (normalization, keys) -> "compare", "flow", "table"
  - NULL handling / COALESCE -> "demo" (NULL cells highlighted, then filled) + "compare" (= NULL vs IS NULL)
  - CASE WHEN -> "demo" add_col with the label filling per row + typed "query"
  - window functions (ROW_NUMBER, RANK, LAG, running total) -> "demo" add_col per row + "query"
  - subquery / CTE / recursive CTE -> "flow" (inner -> outer) + "demo" of the intermediate result
  - string / date functions -> "code" with REAL output per function, or "demo" add_col
  - VIEW / stored procedure / function -> "flow" (call -> runs -> result) + "code"
  - isolation levels / locks / deadlock -> "timeline" (two sessions side by side) + "compare"
  - UNION / INTERSECT / EXCEPT -> two-table "demo" merging rows + "venn"
  - pivot / conditional aggregation -> "demo" from long rows to wide columns + "bars"
  - duplicates / DISTINCT -> "demo" (duplicate rows highlighted, then removed)
  - JSON / arrays -> "demo" add_col extracting values + "code"
  - partitioning / sharding / replication -> "flow" + two-table "demo" (rows going to different tables)
  - data types / constraints -> "demo" (a bad INSERT rejected, a good one accepted) + "compare"
  - interview patterns (top-N per group, nth highest, gaps & islands, YoY growth) -> typed "query" + "demo" dry run
STORY FORMAT - choose the one that fits THIS topic best (a format may repeat across reels; the topic decides);
put its name in "format" and say why in "plan".
SCROLL-STOPPING HOOK (user 2026-12-13): the FIRST sentence is <= 8 words and stops the scroll in 1.5 s.
Our own data (130 reels): BOLD STATEMENT / TRAP hooks got ~450 views on average, plain QUESTION hooks ~265.
So the hook is a bold claim, a surprising fact, a trap or a "you are doing it wrong" - NOT an open question
("Interviewer ne poocha ...?", "Kya tum jaante ho ...?"). A tiny teaser question is OK only if the answer comes
right after it in the hook ("SQL mein loop? Haan bhai, ho sakta hai"). Never a slow intro ("SELECT * se shuru...").
Our best hooks so far (views) - match this energy, do not copy:
  1938 "Tum SELECT pehle likhte ho, SQL usse pehle padhta hi nahi 🤯"
  1458 "SQL mein loop? Haan bhai, ho sakta hai 🔁"
  1405 "GROUP BY rows kha jaata hai, ye nahi khaata 🪟"
  1346 "Gap in IDs? Churao mat, dhundho! 🔍"
  1290 "LEFT JOIN: koi customer peeche nahi chhootega 🫂"
  1271 "LAST_VALUE ka trap jisme 90% log phaste hain 🪤"
  1269 "Do toppers ke same marks, ab rank pe jhagda 🥈"
  1198 "Grand total ke liye calculator mat uthao 🧾"
HOOK FORMULA (MUST): the hook's first sentence is built from ONE of these 4 proven viral formulas, filled with THIS
topic's real problem (fill every <...>; <= 8 words; a statement, not a question). Put the formula you used, exactly as
written below, in "hook_formula" in the JSON. The story format below still decides the rest of the reel:
__HOOKS__
NEVER invent numbers or percentages ("90% log fail", "10x fast") - only numbers that are true or shown on screen.
The HOOK line follows the format's hook pattern (Hinglish, a bold line):
  - BUG HUNT: "Ye query galat rows de rahi hai, bug dhoondo 👀" -> wrong rows -> find the bug -> fix -> right rows
  - BEFORE / AFTER: "Meri query pehle vs ab" (no made-up timings: show the difference in rows read / steps) -> the slow / wrong way, then the right way, side by side
  - REAL WORLD: "Swiggy tumhara order aise dhoondta hai" -> a Swiggy / bank / Instagram / Flipkart table
  - BUILD-UP: "Ek query, 3 clause, poora jawab" -> the result changes on screen after each clause
  - INTERVIEWER ASKS: "Interviewer ye pakka poochega: ___" (a statement, not a question) -> think -> solve live
  - MYTH VS FACT: "Sab bolte hain ___. Sach ye hai" -> the belief, then a demo that breaks it
  - SPEED RUN: "___ 3 tareekon se, 30 second mein" -> 2-3 ways, which one to use when
  - POV: "POV: tumne ___ kar diya 💀" -> the disaster on the rows -> how the topic saves you
  - DO THIS, NOT THAT: "___ band karo. Ye likho" -> wrong habit on screen -> the right way and why
  - LISTICLE: "3 baatein ___ ke baare mein jo pehle pata honi chahiye thi" -> b2-b4 = one point each
  - NOBODY TELLS YOU: "___ ke baare mein ye koi nahi batata" -> the hidden behaviour, shown on rows
  - STORYTIME: "Meri query galat rows de rahi thi, phir ye seekha" (no made-up timings) -> problem -> what I tried -> the fix
  - HOT TAKE: "Unpopular opinion: ___" -> a bold (but TRUE) claim -> proof with a demo
  - TIER LIST: "Saare ___ ranked, worst to best" -> each option on rows -> the ranking + when to use which
  - REPLY TO COMMENT: "Kisi ne poocha: ___? Dekho" -> answer it live on a table
  - MISTAKES: "Interview clear karna hai? Ye galti mat karna" -> the mistake on rows -> the fix
  - STEAL MY CHEAT SHEET: "Meri ___ cheat sheet le lo 📸" -> the key rules, each one shown working
Every format still teaches: definition in b1, practical SQL in b2-b4, the galti and the recap.
Most of the words go to b2-b4. Every demo step shows its SQL line; the voice narrates what happens and why.
Pick the visuals that fit THIS topic (any JOIN / anti-join topic MUST include one "venn" beat; aggregates -> bars, transactions / order -> timeline,
queries -> query walkthrough...), and a colour "theme" for the mood of the topic:
"fire" (performance, speed, slow queries), "ocean" (joins, relations), "matrix" (data quality, NULLs,
cleaning), "gold" (transactions, money, banking), "candy" (functions, strings, dates), "neon" (anything else).

Return JSON: {"format": "one STORY FORMAT name", "hook_formula": "the formula used", "plan": "1-2 lines: why this format and these visuals teach THIS topic best", "theme": "...", "beats": [...], "caption": "..."}
beats = exactly 7, in this order, ids: "hook", "b1", "b2", "b3", "b4", "galti", "recap"
  hook:  the chosen format's hook line, about the real problem this topic solves (__W_HOOK__ words).
         It also has "teaser": the PAYOFF shown on screen from 0.3 s, before the viewer can scroll away
         (the viewer must SEE the problem or the answer, not only read a sentence):
         {"lines": ["<= 32 chars SQL", ... 1-3 lines: the key line(s) of the answer, or the WRONG line for a trap],
          "result": "<= 28 chars: what it gives, e.g. 'Rahul ✅ (5 reports)' or 'ERROR ❌'", "bad": true if the lines are the wrong way}
         The recap's closing line comes BACK to this teaser (same query / same trap, now understood), so the end
         echoes the start and the reel loops cleanly.
  b1-b4: teach the topic step by step (__W_BEAT__ words each; a "query" walkthrough beat needs 6-8 words
         PER query line, e.g. 5 lines -> 30-40 words); together they explain it fully.
  galti: the common mistake, why it is wrong, and the right way (__W_GALTI__ words)
  recap: 1-2 punchy takeaways and one strong closing line the viewer will remember (__W_RECAP__ words).
         No question, no call to action. Visual: "checklist" or "kinetic".
Each beat (except hook) has:
  "title": short on-screen heading (<= 22 chars, Hinglish, one **bold** word)
  "visual": what the screen shows WHILE this beat is spoken. Every element has "at": one word
      copied exactly from this beat's cap; the element appears when that word is spoken,
      so pick the word where you talk about it. Types (use at least 4 different types overall,
      never the same type twice in a row):
    {"type":"code","file":"x.sql","lines":[{"code":"<= 40 chars","at":"word"}, ... max 7],
       "output":"<= 60 chars result shown after RUN (optional)","output_at":"word"}
    {"type":"query","file":"x.sql","lines":[{"code":"one clause per line, <= 60 chars (a one-line subquery <= 95)","at":"word","explain":"4-7 Hinglish words: what it does + why"}, ... 3-9],
       "tables":[{"name":"snake_case table","columns":["full_snake_case", ... 2-3],"rows":[[...], ... 3-6 realistic rows]}, ... 1-2]}
       (WALKTHROUGH with a LIVE TABLE: the query runs on these sample rows and the screen shows each line changing them -
        FROM brings the rows, JOIN widens them, WHERE / HAVING drop rows, GROUP BY squeezes groups, ORDER BY / LIMIT - all
        computed by really running the query (DuckDB), so the query MUST run on exactly these tables. Rules for a SELECT query:
        every line starts with SELECT / FROM / JOIN / LEFT JOIN / WHERE / AND / OR / GROUP BY / HAVING / ORDER BY / LIMIT;
        ON stays on its JOIN line; SELECT only on line 1 (a subquery stays on its clause's line, brackets closed on it);
        each table 2-4 columns (2 if 3 tables), <= 6 rows, values <= 12 chars;
        REALISTIC data like a real company database (user 2026-12-23), never toy data: table names like orders, customers,
        rides, payments; full snake_case column names (customer_id, order_date, amount, city, status) - never cid, x, a;
        real first names (Aarav, Priya, Rohan, Meera, Sara, John), real Indian cities, dates 'YYYY-MM-DD', realistic
        amounts in Rs (349, 1299, 2450), ids like 101, 102, statuses like 'delivered' / 'failed'; no A, B, x1, item1, user1;
        if the topic names a company (Swiggy, Uber, ...) the tables look like that company's data;
        column names fit the topic's story (e.g. Swiggy: customer_name, city, order_amount; Uber: driver_name, trips);
        1-2 tables may have 4 columns;
        the final result 1-4 rows and <= 4 columns; dates as 'YYYY-MM' via STRFTIME(col, '%Y-%m'). DDL/DML statements need no tables.
        ONE CTE is fine (user 2026-12-24): "WITH ranked AS (" on line 1, its inner SELECT on the next lines (window
        functions like ROW_NUMBER() / RANK() / DENSE_RANK() OVER (...) are allowed INSIDE the CTE only), ")" on its own
        line, then the main SELECT on clause lines using the CTE (e.g. "WHERE rnk <= 3"); the CTE result <= 6 rows.
        Without a CTE: top / max per group -> a one-line WHERE subquery, e.g.
        "WHERE amount = (SELECT MAX(amount) FROM orders WHERE city = o.city)", or GROUP BY + HAVING.)
    {"type":"table","columns":["<= 10 chars", ... max 4],"rows":[[...], ... max 4],
       "row_at":["word for row 1", ...],"highlight":[row indexes]}
    {"type":"flow","steps":[{"text":"<= 16 chars","at":"word"}, ... 3-5]}   (how it works, step by step)
    {"type":"stat","value":100000,"prefix":"","suffix":" rows","label":"<= 26 chars","at":"word"}
    {"type":"compare","left":{"label":"<= 12 chars","at":"word","points":[{"text":"<= 20 chars","at":"word"}, ... max 3]},
                      "right":{ same }}
    {"type":"chat","name":"<= 16 chars","messages":[{"side":"l|r","text":"<= 40 chars Gen Z style","at":"word"}, ... max 4]}
    {"type":"checklist","items":[{"text":"<= 30 chars","at":"word"}, ... max 4]}   (best for recap)
    {"type":"venn","left":"users","right":"orders","highlight":"left_only|both|right_only|left|all",
       "label":"<= 26 chars","left_at":"word","right_at":"word","at":"word"}   (JOIN topics: which part is returned)
    {"type":"bars","unit":"k","bars":[{"label":"<= 8 chars","value":90,"at":"word"}, ... 2-5]}   (GROUP BY / SUM / COUNT / AVG)
    {"type":"timeline","events":[{"text":"<= 14 chars","note":"<= 26 chars","at":"word"}, ... 3-5]}   (transactions, execution order, steps in time)
    {"type":"kinetic","lines":[{"text":"<= 12 chars","at":"word"}, ... max 3]}  (big words, use sparingly)
    {"type":"demo","name":"emp","columns":["<= 10 chars", ... max 4],"rows":[[...], ... 2-5 rows that exist BEFORE the operation],
       "link":"<= 14 chars label between the two tables, e.g. ⚡ TRIGGER / 🔗 JOIN / 🔑 FOREIGN KEY",
       "table2":{"name":"audit","columns":[...],"rows":[... 0-3 rows]}  (OPTIONAL second table for triggers / joins /
        foreign keys / copies; with table2 keep 2-3 rows per table; a step with "table":2 acts on table2),
       "steps":[{"op":"insert","row":[...],"table":1,"sql":"<= 40 chars","note":"<= 40 chars what just happened, Hinglish","at":"word"} |
                {"op":"delete","row_index":2,"sql":"...","at":"word"} |
                {"op":"update","row_index":1,"col":2,"value":"60000","sql":"...","at":"word"} |
                {"op":"filter","keep":[0,2],"sql":"WHERE ...","at":"word"} |
                {"op":"sort","order":[2,0,1],"sql":"ORDER BY ...","at":"word"} |
                {"op":"highlight","rows":[1],"at":"word"} |
                {"op":"add_col","name":"rn","values":[1,2,3],"sql":"ROW_NUMBER() ...","at":"word"}, ... 2-5 steps]}
       (LIVE table: the viewer WATCHES the operation happen on the rows; indexes are positions in the table
        as it is at that step; every value must be exactly what the SQL would produce; 3-5 steps; the voice narrates
        each step as it happens, 25-40 words; for two-table topics like triggers / joins, show the table that changes,
        e.g. UPDATE a salary in "emp" -> a new row appears in "audit" (table2))
    {"type":"define","term":"<= 24 chars, the topic","meaning":"<= 80 chars, simple ROMAN HINGLISH definition (not English), e.g. Input mein SQL ghusa ke DB ko bewakoof banana","at":"word","meaning_at":"word"}
       (ONLY for b1, and only when the topic needs a definition)
__SAYCAP__
  "cues": 3-5 extra effects on exact words (spread across the beat, something new every 2-3 seconds; at least one
     "zoom" or "shake" per beat), each {"word": "<word from this beat's cap>", "do": "...", "target": ...}
     "kinetic" -> big sticker text <target> (<= 14 chars, e.g. "SLOW 🐢", "FULL SCAN", "0.2 ms ⚡")
     "emoji"   -> emoji burst <target>
     "flash"   -> quick white flash (big reveal)
     "zoom"    -> punch-in on visual element number <target> (1 = first element)
     "shake"   -> shake element <target> (wrong / slow / error)
caption: line 1 = a plain SEARCH line with the words people type in Instagram search, no emoji, e.g.
"SQL Interview Question: top customer in every city (Swiggy)" (user 2026-12-24: captions are searchable);
then the reel caption like the carousel's (hook line + emoji, 3-4 "✅" lines,
"💬 Comment karo: <short question with a one-word answer>", "SQL Series · Part N",
"Save karo 📌 · Follow karo @the30secdev daily SQL ke liye!", exactly 5 focused hashtags).
"""


SAYCAP = {
    "deva": """Each beat has:
  "say": what the TTS speaks: Hindi words in Devanagari, English/tech words in Latin
         (e.g. "EXPLAIN लगाओ और plan देखो, no cap!"). SQL keywords stay English.
  "cap": the SAME sentence in Roman Hinglish with EXACTLY the same number of words as "say"
         (word by word, same order). Count carefully.
Total words of all "say" must be 135-155 (about 50-70 seconds of speech).""",
    "roman": """Each beat has:
  "cap": the sentence in natural Roman Hinglish (it is spoken by the voice AND shown as captions),
         e.g. "EXPLAIN lagao aur plan dekho, no cap!". SQL keywords stay English.
  "say": same text as "cap".
Total words of all beats must be __TOTAL__ (about 30-45 seconds of speech: short reels get watched to the end).""",
}
WORDS = {"edge": ("10-14", "24-30", "18-24", "14-20", "135-155"),
         "gemini": ("8-11", "18-26", "10-14", "8-12", "90-110")}  # user 2026-12-13: 30-45 s reels



# Viral hook formulas, adapted to Hinglish SQL from rediumvex/viral-hooks-skill (MIT, 100 formulas / 10 triggers).
# Open-question hooks (category 06) are left out: our own data says statement / trap hooks win.
# Each script request shows 4 random ones, so hooks keep changing from reel to reel.
HOOK_FORMULAS = [
    ("curiosity", "<topic> ke baare mein ye koi nahi batata"),
    ("curiosity", "Main saalon tak <X> galat likh raha tha"),
    ("curiosity", "<topic> ka chhupa hua trap"),
    ("curiosity", "Interviewer ka favourite trap: <X>"),
    ("contrarian", "<common habit> band karo, ye likho"),
    ("contrarian", "Sab <X> karte hain, par <detail> miss kar dete hain"),
    ("contrarian", "Agar abhi bhi <X> likhte ho, ruk jao"),
    ("contrarian", "Unpopular opinion: <bold but TRUE claim>"),
    ("listicle", "<topic> cheat sheet, save kar lo 📌"),
    ("listicle", "Bas <N> cheezein chahiye <result> ke liye"),
    ("listicle", "<N> galtiyan jo maine ki, tum mat karna"),
    ("story", "POV: interviewer ne <X> pooch liya 💀"),
    ("story", "Ek <X> ne poori report bigaad di"),
    ("story", "Main galat query production mein bhejne wala tha"),
    ("negation", "<X> nahi. <Y>."),
    ("negation", "Problem <X> nahi hai, problem <Y> hai"),
    ("negation", "Myth: <belief>. Sach: <truth>"),
    ("negation", "<popular way> yahan kaam nahi karta"),
    ("specificity", "1 line ka farq: <A> vs <B>"),
    ("specificity", "<N> clause, poora jawab"),
    ("confession", "Sach bolun? Main bhi ye galti karta tha"),
    ("confession", "Real talk: <X> mujhe interview mein phasa chuka hai"),
]


def hook_formulas(k=4):
    import random
    pick = random.sample(HOOK_FORMULAS, k)
    return "\n".join(f'  - [{cat}] "{f}"' for cat, f in pick)


SCENARIO_WORDS = ("6-9", "12-18", "8-10", "6-8", "85-105")  # user 2026-12-24: fast reels, but a big CTE query needs its words
SCENARIO_RULES = """
SCENARIO REEL (this post): the hook screen ALREADY shows the sample table and "Answer in N sec" from 0.3 s, so:
- the hook is ONE short line naming the company + the task ("Swiggy ko har city ka top customer chahiye"); no teaser needed;
- b1 = ONE short sentence of what we must find (no definition card, no long setup), then b2 = the live "query" at once;
- b3 / b4 short (one idea each), galti + recap one punchy line each. Fast pace: the answer must land by ~15-20 s.
- The query is a BIG, real interview question (user 2026-12-24: main reels = complex queries, quick reels = simple):
  solve it step by step with 2-3 CTEs - "WITH step1 AS ( ... ), step2 AS ( ... )" then the main SELECT - each CTE one
  clear step (totals -> ranks -> final filter); window functions (ROW_NUMBER / RANK / DENSE_RANK / LAG / SUM OVER)
  only INSIDE the CTEs; every CTE result <= 6 rows and <= 4 columns; the main SELECT uses <= 3 tables / CTEs; the
  b2 voice explains each CTE in one short sentence (what it builds and why), then the main SELECT.
"""


def clause_explain(code):
    """A plain Hinglish explanation of one query line (used only when the AI's lines did not fit the bank query)."""
    c = code.strip().upper()
    m = re.match(r"(?:WITH|,)?\s*(\w+)\s+AS\s*\(", code.strip(), re.I)
    if m:
        return f"Ek step banate hain, naam {m.group(1)}"
    if not re.sub(r"[\s(),;]", "", c):
        return ""
    for key, text in (("OVER", "har group mein rank ya total lagao"), ("SELECT", "ye columns result mein chahiye"),
                      ("LEFT JOIN", "saari rows rakho, match ho ya na ho"), ("JOIN", "dono tables ko match karke jodo"),
                      ("FROM", "is table se rows lo"), ("WHERE", "sirf sahi rows rakho, baaki hatao"),
                      ("GROUP BY", "same value wali rows ka group banao"), ("HAVING", "sirf sahi groups rakho"),
                      ("ORDER BY", "result ko sahi order mein lagao"), ("LIMIT", "sirf upar ki rows rakho")):
        if key in c:
            return text
    return "is line se answer aage badhta hai"


def post_bank(post):
    """The hand-checked interview question of this post (user 2026-12-24: main reels never use an AI-made query)."""
    if (post or {}).get("bank"):
        return post["bank"]
    try:
        from generate import bank_entry
        return bank_entry((post or {}).get("topic")) if is_scenario(post) else None
    except ImportError:
        return None


def is_scenario(post):
    try:
        from generate import SCENARIO_FROM
        return (post or {}).get("part", 0) >= SCENARIO_FROM
    except ImportError:
        return False


def word_limits(post):
    """(min, max, target text) for the words of the whole script. user 2026-12-25: the bank's CTE queries need more words
    (SQL206, 12 lines, was rejected 8 times at 135 words); the reel is then ~65-75 s."""
    if not is_scenario(post):
        return 80, 165, "90-110"
    bank = post_bank(post)
    if not bank:
        return 65, 135, SCENARIO_WORDS[4]
    return 65, 170, "110-140" if len(bank["lines"]) >= 10 else SCENARIO_WORDS[4]


def style(post=None):
    w = WORDS[ENGINE]
    scen = is_scenario(post)
    if scen:
        w = SCENARIO_WORDS[:4] + (word_limits(post)[2],)
    tone = os.environ.get("REEL_TONE", "").strip()
    base = STYLE
    if tone:
        base = re.sub(r'Friendly and modern, but at most ONE light word like\n"yaar" or "bhai" in the whole beat; no slang like "no cap", "fr", "bestie", "it\'s giving"\.',
                      "Gen Z desi creator energy: use Gen Z phrases (bro, scene kya hai, literally, no cap, full on, "
                      "lowkey, sach mein, ekdum, chill) - at least ONE in every beat and 5+ in the whole reel.", base)
    from generate import SQL_FACTS
    base = base.replace("Accuracy rules:\n", "Accuracy rules:\n" + SQL_FACTS + "\n", 1)
    base = base.replace("__HOOKS__", hook_formulas())
    return (base.replace("__SAYCAP__", SAYCAP[SCRIPT].replace("__TOTAL__", w[4]))
            .replace("__W_HOOK__", w[0]).replace("__W_BEAT__", w[1])
            .replace("__W_GALTI__", w[2]).replace("__W_RECAP__", w[3])
            + (SCENARIO_RULES if scen else "")
            + (f"\nTONE (overrides the tone rules above, the teaching rules still apply): {tone}\n" if tone else ""))


def targets(s):
    t = s.get("type")
    if t == "concept":
        out = list(s.get("points", [])[:4])
        return out + ([s["note"]] if s.get("note") and len(s.get("points", [])) <= 3 else [])
    if t == "code":
        return [ln for ln in str(s.get("code", "")).split("\n")[:10]]
    if t == "table":
        return [" | ".join(map(str, r)) for r in s.get("rows", [])[:5]] + ([s["note"]] if s.get("note") else [])
    if t == "compare":
        return [s["left"]["label"], s["right"]["label"]]
    if t == "mistake":
        return ["GALAT: " + s.get("wrong", ""), "SAHI: " + s.get("right", ""), s.get("why", "")]
    if t == "recap":
        return list(s.get("points", [])[:4])
    return []


def must_teach(post):
    """The carousel's key points the reel has to cover: recap points + concept slide titles + the mistake."""
    clean = lambda t: re.sub(r"\[\[|\]\]|\*\*", "", str(t)).strip()
    pts = [clean(p) for s in post["slides"] if s.get("type") == "recap" for p in s.get("points", [])]
    pts += [clean(s.get("title")) for s in post["slides"] if s.get("type") in ("concept", "code") and s.get("title")]
    mk = next((s for s in post["slides"] if s.get("type") == "mistake"), None)
    if mk:
        pts.append("Common mistake: " + clean(mk.get("wrong")) + " -> " + clean(mk.get("right")))
    return list(dict.fromkeys(p for p in pts if p))[:10]


KEY_STOP = {"hota", "hoti", "karna", "karo", "jaata", "jaati", "sirf", "kabhi", "hamesha", "zaroor", "pehle",
            "baad", "liye", "wala", "wali", "matlab", "bahut", "query", "table", "using", "always", "never",
            "karta", "karte", "karti", "sakta", "sakte", "rakho", "banta", "nahin", "aapka", "apna", "dekho"}


def missing_points(post, caps):
    """Recap points whose key words never appear in the reel voice."""
    said = set(re.findall(r"[a-z0-9_]+", caps.lower()))
    miss = []
    for s in post["slides"]:
        if s.get("type") != "recap":
            continue
        for p in s.get("points", []):
            keys = {w for w in re.findall(r"[a-z0-9_]+", re.sub(r"\*\*|\[\[|\]\]", "", p).lower())
                    if len(w) >= 5 and w not in KEY_STOP}
            if keys and not keys & said:
                miss.append(re.sub(r"\*\*|\[\[|\]\]", "", p))
    return miss


# Best visual idea per planned topic (a starting point: the AI may do better, never worse)
VISUAL_IDEAS = {
    "COUNT(*) vs COUNT": "demo: table with NULL cells glowing; three live counters COUNT(*)=5, COUNT(col)=3, COUNT(DISTINCT)=2 tick up as rows are scanned",
    "NULL in Aggregates": "demo: NULL salary cells highlighted, AVG computed live (sum / non-NULL count) vs COALESCE(salary,0) average; compare the two numbers",
    "ORDER BY 2 Columns": "demo sort step: first by dept (rows jump into groups), then by salary inside each group; bars optional",
    "OFFSET Pagination": "demo: 10 rows split into page cards (page 1, 2, 3) as LIMIT/OFFSET change; flow for page = (n-1)*size",
    "INSERT INTO SELECT": "two-table demo: rows filtered in table1 fly into table2 one by one",
    "AUTO_INCREMENT": "demo: inserts without id get 1,2,3; delete row 3, next insert gets 4 (gap stays)",
    "CHECK Constraint": "demo: bad INSERT (age = -5) rejected with a red shake, good one accepted",
    "Composite Key": "demo: (student, course) pairs; a duplicate pair rejected, same student other course accepted",
    "Primary vs Unique": "compare card + demo: NULL accepted in UNIQUE column, rejected in PRIMARY KEY; one PK vs many UNIQUE",
    "ON DELETE CASCADE": "two-table demo with link label FOREIGN KEY: delete a customer -> their orders vanish from table2",
    "ROUND, CEIL, FLOOR": "code with real outputs for 4.567 / -4.5; number line (flow) showing which way each rounds",
    "STRING_AGG": "demo: rows of one group merge into one cell 'Amit, Riya, Kabir' (add_col)",
    "DDL DML DCL TCL": "flow / checklist: four boxes, each command flying into its box (CREATE, INSERT, GRANT, COMMIT)",
    "3 Tables JOIN": "two-table demo chained: customers -> orders -> products, link labels, the final joined row",
    "Anti Join": "venn with only the left part lit + demo: customers with no matching order stay highlighted",
    "INTERSECT & EXCEPT": "venn: middle lit for INTERSECT, left-only for EXCEPT + two-table demo",
    "UPDATE with JOIN": "two-table demo: price from table2 flows into matching rows of table1 (update steps)",
    "DELETE with JOIN": "two-table demo: rows of table1 with a match in a blocklist table get struck and removed",
    "UPSERT": "demo: insert of an existing key turns into an update (cell flips), a new key inserts a row",
    "Scalar Subquery": "flow: inner query returns ONE number (stat) -> outer query uses it per row (add_col)",
    "Temporary Table": "timeline: session starts -> temp table created -> used -> session ends -> table gone",
    "DATEDIFF & EXTRACT": "demo add_col: days between dates, then year/month extracted per row; code with real outputs",
    "Clustered Index": "compare: phone book (data sorted by key) vs book index at the back (pointers); flow of a lookup",
    "Composite Index": "demo: index on (city, age); query on city uses it, query only on age does not (leftmost rule)",
    "Materialized View": "compare: view runs the query every time vs materialized view stores the result + refresh timeline",
    "Function vs Proc": "compare card: returns value / used in SELECT vs CALL / can change data; code for both",
    "GRANT & REVOKE": "timeline: user Riya tries SELECT (denied) -> GRANT -> allowed -> REVOKE -> denied",
    "SAVEPOINT": "timeline: insert A -> SAVEPOINT s1 -> insert B -> ROLLBACK TO s1 -> only A stays (demo)",
    "SQL vs NoSQL": "compare: table rows vs JSON documents of the same data; when to use which (checklist)",
    "OLTP vs OLAP": "compare: many small inserts (UPI payments) vs one big monthly report query; stat counters",
    "No-Order Customers": "venn left-only + typed query (LEFT JOIN ... WHERE o.id IS NULL) + demo: NULL order cells appear, those customers stay",
    "Above Dept Average": "bars of salaries with a dept-average line + query + demo add_col dept_avg, then filter",
    "Dept Count with 0": "two-table demo: LEFT JOIN keeps the empty dept, COUNT(e.id) shows 0 vs COUNT(*) wrongly shows 1",
    "Customer 1st Order": "demo: orders sorted per customer, add_col rn, filter rn = 1 + typed query",
    "YoY Growth %": "bars per year + demo add_col LAG(prev) then growth %; typed query",
    "Find Missing IDs": "demo: ids 1,2,4,7 with gaps glowing; add_col next_id via LEAD, filter where gap > 1",
    "Median Salary": "demo: sort salaries, middle row(s) highlighted; odd vs even count; typed query",
    "Odd / Even Rows": "demo: add_col rn, filter rn % 2 = 0 (even rows stay)",
    "Swap Gender": "demo: one UPDATE with CASE flips every M<->F cell at once (update steps)",
    "Pass All Subjects": "demo: GROUP BY student, HAVING MIN(marks) >= 40; failing students drop out",
}


def screen_hook(sc, post, max_words=9):
    """The big hook text on screen = the reel's own spoken hook (first sentence, short), not the carousel's."""
    said = re.sub(r"\[[a-z ]+\]", "", str(sc["beats"][0].get("cap") or sc["beats"][0].get("say") or "")).strip()
    first = re.split(r"(?<=[?!.])\s+", said)[0].strip() if said else ""
    if not first:
        return post.get("hook", "")
    w = first.split()
    if len(w) > max_words:
        first = " ".join(w[:max_words]).rstrip(",;:") + "…"
    key = next((x for x in w[:max_words] if x.strip("?!.,:").lower() in
                {t.lower() for t in re.findall(r"[A-Za-z]+", post.get("topic", "")) if len(t) > 3}), None)
    return first.replace(key, f"[[{key}]]", 1) if key else first


def earlier_reels(post):
    """Saved reel scripts of the earlier posts on the same topic (for a follow-up / advanced post)."""
    rv = post.get("revisit_of")
    if not rv:
        return []
    d = os.path.join(HERE, "..", "content")
    out = []
    for name in sorted(os.listdir(d)):
        if not re.fullmatch(r"SQL\d{3}\.json", name) or name[:-5] == post.get("id"):
            continue
        try:
            c = json.load(open(os.path.join(d, name), encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if name[:-5] == rv or c.get("revisit_of") == rv:
            sc = {}
            try:
                sc = json.load(open(os.path.join(d, "reels", name), encoding="utf-8"))
            except (OSError, ValueError):
                pass
            out.append({"id": name[:-5], "topic": c.get("topic"), "format": sc.get("format"),
                        "visuals": [(b.get("visual") or {}).get("type") for b in sc.get("beats", [])],
                        "hook": c.get("hook")})
    return out


def ask_script(post, feedback=None, previous=None, attempt=1):
    from generate import ask_writer
    slides = [{"index": i, **s, "targets": targets(s)} for i, s in enumerate(post["slides"][:6])]
    bank = post_bank(post)
    bank_txt = ("\nFIXED QUERY (hand-checked, user 2026-12-24): the \"query\" visual MUST use exactly these \"tables\" and"
                " exactly these lines in this order, one entry per line - copy every code line as it is and write only"
                " \"explain\" (4-7 Hinglish words) and \"at\" for each; the voice explains this query: "
                + json.dumps({"ask": bank["ask"], "tables": bank["tables"], "lines": bank["lines"]}, ensure_ascii=False) + "\n") if bank else ""
    prompt = (style(post) + bank_txt + "\nThe post (carousel content) this reel is about:\n"
              + json.dumps({"part": post["part"], "topic": post["topic"], "hook": post["hook"],
                            "next": post.get("next"), "interview": bool(post.get("interview")),
                            "qtype": post.get("qtype") or ("query" if post.get("interview") else None),
                            "must_teach": must_teach(post), "slides": slides,
                            "mistake": {**post["slides"][6], "targets": targets(post["slides"][6])},
                            "recap": {**post["slides"][7], "targets": targets(post["slides"][7])}},
                           ensure_ascii=False))
    before = earlier_reels(post)
    if before:
        prompt += ("\n\nThis topic was taught before in: " + json.dumps(before, ensure_ascii=False)
                   + ". This post goes DEEPER / explains it better: use a DIFFERENT story format, a different example "
                     "table and story, and different visuals than those earlier posts; teach only what is new.")
    idea = VISUAL_IDEAS.get(post["topic"])
    if idea:
        prompt += (f"\n\nBest visual idea for this topic (use it if it fits your story, or do something even "
                   f"clearer - never more generic): {idea}")
    if feedback:
        prompt += f"\n\nFix this problem from your last attempt: {feedback}"
    if previous:
        prompt += ("\nYour last attempt (keep everything that was fine, change only what the problem needs):\n"
                   + json.dumps(previous, ensure_ascii=False))
    return ask_writer(prompt, attempt)


VISUALS = {"venn": "left", "bars": "bars", "timeline": "events", "query": "lines", "code": "lines", "table": "columns", "flow": "steps", "stat": "value", "compare": "left",
           "chat": "messages", "checklist": "items", "kinetic": "lines", "quiz": "question", "cliff": "question", "demo": "steps",
           "define": "meaning"}


AUTO_EMOJI = ["🔥", "⚡", "🤯", "💯", "👀", "🚀"]


def auto_cues(b, i):
    """Keep every beat lively: top up to 3 effects (2 on the hook), spread over the beat, on real words."""
    want = 2 if i == 0 else 3
    words = [w for w in b["cap"].split() if len(re.sub(r"[^A-Za-z0-9]", "", w)) >= 4]
    used = {re.sub(r"[^a-z0-9]", "", str(c.get("word", "")).lower()) for c in b["cues"]}
    kinds = ["zoom", "emoji", "shake"] if i else ["emoji", "zoom"]
    for k, pos in enumerate((0.3, 0.6, 0.85)):
        if len(b["cues"]) >= want or not words:
            break
        w = words[min(len(words) - 1, int(pos * len(words)))]
        key = re.sub(r"[^a-z0-9]", "", w.lower())
        if key in used:
            continue
        do = kinds[k % len(kinds)]
        b["cues"].append({"word": w, "do": do, "target": AUTO_EMOJI[(i + k) % len(AUTO_EMOJI)] if do == "emoji" else 1})
        used.add(key)


def fix_define(b):
    """A definition card shows up when the definition is SPOKEN (user 2026-12-10): the term on the word before
    "matlab"/"yaani" (or where the term is said), the meaning right after it - never late in the beat."""
    v = b.get("visual") or {}
    if v.get("type") != "define":
        return
    raw = b["cap"].split()
    if not raw:
        return
    n = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in raw]
    k = next((i for i, w in enumerate(n) if w in ("matlab", "yaani", "yani", "means", "definition")), None)
    if k is None:
        term = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in str(v.get("term", "")).split()]
        k = next((i for i, w in enumerate(n) if term and w == term[0]), 0)
        v["at"], v["meaning_at"] = raw[k], raw[min(k + 2, len(raw) - 1)]
    else:
        v["at"], v["meaning_at"] = raw[max(0, k - 1)], raw[min(k + 1, len(raw) - 1)]


def fix_demo(b):
    """Make a beat's demo watchable without another AI round: a b2 'table' becomes a live demo (rows appear
    one by one), 2-step demos get a closing highlight, and step words follow the order they are spoken."""
    v = b.get("visual") or {}
    caps = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in b.get("cap", "").split()]
    if v.get("type") == "table" and b.get("id") == "b2" and v.get("rows"):
        rows = v["rows"][:5]
        at = v.get("row_at") or []
        v = {"type": "demo", "columns": v.get("columns", []), "rows": [],
             "steps": [{"op": "insert", "row": r, "at": at[k] if k < len(at) else ""} for k, r in enumerate(rows)]
             + ([{"op": "highlight", "rows": v.get("highlight") or [0]}] if v.get("highlight") else [])}
        b["visual"] = v
    if v.get("type") != "demo":
        return
    steps = v.get("steps") or []
    if len(steps) in (1, 2):  # too short to watch: close with a highlight of the result
        last = steps[-1]
        steps.append({"op": "highlight", "table": last.get("table", 1), "rows": [0],
                      "note": "Ye raha result 👀"})
    pos = -1
    for st in steps:  # each step's word must come after the previous step's word
        key = re.sub(r"[^a-z0-9]", "", str(st.get("at", "")).lower())
        found = next((i for i in range(pos + 1, len(caps)) if caps[i] == key), None)
        if found is None:
            found = min(len(caps) - 1, pos + max(2, len(caps) // (len(steps) + 1)))
            st["at"] = b["cap"].split()[found] if caps else ""
        pos = found
    v["steps"] = steps
    fix_sorts(v)


def fix_sorts(v):
    """Sort steps with an ORDER BY in their SQL: compute the order from the rows ourselves (the scene reads
    'order' as positions in the CURRENT table; the AI often writes original row numbers)."""
    cols = [str(c).lower() for c in v.get("columns", [])]
    cur = [list(map(str, r)) for r in (v.get("rows") or [])]
    def key(val):
        try:
            return (0, float(str(val).replace(",", "")), "")
        except ValueError:
            return (1, 0.0, str(val).lower())
    for st in v.get("steps") or []:
        if str(st.get("table", 1)) == "2":
            continue
        op = st.get("op")
        try:
            if op == "insert":
                cur.append(list(map(str, st.get("row") or [])))
            elif op == "delete":
                cur.pop(max(0, min(len(cur) - 1, int(st.get("row_index") or 0))))
            elif op == "filter":
                cur = [cur[i] for i in st.get("keep") or [] if 0 <= i < len(cur)]
            elif op == "update":
                cur[int(st.get("row_index") or 0)][int(st.get("col") or 0)] = str(st.get("value", ""))
            elif op == "add_col":
                cols.append(str(st.get("name", "new")).lower())
                vals = st.get("values") or []
                for i, r in enumerate(cur):
                    r.append(str(vals[i]) if i < len(vals) else "")
            elif op == "sort":
                m = re.search(r"order\s+by\s+(.+?)(?:\blimit\b|;|$)", str(st.get("sql", "")), re.I)
                if not m:
                    continue
                spec = []
                for part in m.group(1).split(","):
                    w = part.strip().split()
                    if not w:
                        continue
                    name = w[0].split(".")[-1].strip('"`').lower()
                    if name not in cols:
                        spec = None
                        break
                    spec.append((cols.index(name), len(w) > 1 and w[1].lower() == "desc"))
                if not spec or any(str(r[i]).upper() == "NULL" for r in cur for i, _ in spec if i < len(r)):
                    continue  # unknown column or NULLs (DB-specific order): keep the AI's order
                order = list(range(len(cur)))
                for i, desc in reversed(spec):  # stable multi-key sort
                    order.sort(key=lambda k: key(cur[k][i] if i < len(cur[k]) else ""), reverse=desc)
                st["order"] = order
                cur = [cur[k] for k in order]
        except (ValueError, IndexError, TypeError):
            continue


# story format -> words its hook must contain (all regexes must match) + an example hook
HOOK_PATTERNS = {
    "BUG HUNT": ([r"bug|galat|wrong"], "Ye query galat rows de rahi hai, bug dhoondo 👀"),
    "BEFORE AFTER": ([r"pehle|before", r"\bab\b|after|baad|now"], "Meri query pehle poori table padhti thi, ab sirf index - kaise?"),
    "REAL WORLD": ([r"swiggy|zomato|flipkart|instagram|bank|upi|amazon|uber|netflix|paytm|zepto|blinkit|ola"],
                   "Swiggy tumhara order aise dhoondta hai"),
    "BUILD UP": ([r"clause|step by step|ek ek|line by line"], "Ek query, 3 clause, poora jawab"),
    "INTERVIEWER ASKS": ([r"interview"], "Interviewer ye pakka poochega: ___"),
    "MYTH VS FACT": ([r"sab bolte|log bolte|myth|sach"], "Sab bolte hain ___. Sach ye hai"),
    "SPEED RUN": ([r"tareek|ways|\d+\s*sec"], "___ 3 tareekon se, 30 second mein"),
    "POV": ([r"^\W*pov"], "POV: tumne WHERE bhool ke DELETE chala diya 💀"),
    "DO THIS NOT THAT": ([r"band karo|mat karo|mat likho|stop"], "SELECT * band karo. Ye likho"),
    "LISTICLE": ([r"\b\d+\s+(baatein|baate|cheezein|things|tips|galtiyan|tricks|rules)"],
                 "3 baatein ___ ke baare mein jo pehle pata honi chahiye thi"),
    "NOBODY TELLS YOU": ([r"koi nahi batata|nobody"], "___ ke baare mein ye koi nahi batata"),
    "STORYTIME": ([r"\b(meri|mera|maine|mujhe)\b"], "Meri query galat rows de rahi thi, phir ye seekha"),
    "HOT TAKE": ([r"unpopular|hot take"], "Unpopular opinion: ___"),
    "TIER LIST": ([r"rank|tier"], "Saare ___ ranked, worst to best"),
    "REPLY TO COMMENT": ([r"poocha|pucha|comment|asked"], "Kisi ne comment kiya: ___. Jawab ye raha"),
    "MISTAKES": ([r"galti|mistake"], "Interview clear karna hai? Ye galti mat karna"),
    "STEAL MY CHEAT SHEET": ([r"cheat ?sheet|steal"], "Meri ___ cheat sheet le lo 📸"),
}


def check_hook(sc, hook):
    """The hook must follow the chosen story format's hook pattern."""
    fmt = re.sub(r"[^A-Z ]", " ", str(sc.get("format", "")).upper())
    fmt = re.sub(r"\s+", " ", fmt).strip()
    if fmt not in HOOK_PATTERNS:
        raise ValueError(f'"format" must be one of: {", ".join(HOOK_PATTERNS)} (got "{sc.get("format")}")')
    pats, example = HOOK_PATTERNS[fmt]
    text = re.sub(r"\[[a-z ]+\]", "", hook.lower())
    if not all(re.search(p, text) for p in pats):
        raise ValueError(f'hook must follow the {fmt} hook pattern, e.g. "{example}" (your hook: "{hook}")')
    sc["format"] = fmt


LIVE_STRICT = True  # make_reel turns it off for the last attempts: a reel is never lost over its live table
LIVE_K = 1.0  # live table speed inside a main reel (the voice explains each line; Quick SQL itself uses 1.25)


def toy_data(tables):
    """user 2026-12-23: the live table must look like real company data. Returns what looks fake, or ''."""
    bad = []
    for t in tables:
        if re.fullmatch(r"t\d*|tbl\d*|table\d*|[a-z]", t["name"].lower()):
            bad.append(f'table name "{t["name"]}"')
        for c in t["columns"]:
            if re.fullmatch(r"[a-z]\d*|col\d*|c\d+|val\d*", str(c).lower()):
                bad.append(f'column "{c}"')
        for r in t["rows"]:
            for v in r:
                if isinstance(v, str) and re.fullmatch(r"[A-Za-z]\d*|(item|user|name|emp|cust|prod|x|test)_?\d+|foo|bar|bob|alice|ana",
                                                       v.strip(), re.I):
                    bad.append(f'value "{v}"')
    return ", ".join(dict.fromkeys(bad))[:200]


def split_cte(lines):
    """[CTE lines], [main query lines], [(name, inner SQL, last CTE line index), ...]  - or [], lines, [].
    user 2026-12-24: main reels show 1-3 CTEs on the live table - each CTE's result becomes a new table, the main query
    then runs live on them."""
    codes = [str(l.get("code", "")) for l in lines]
    if not codes or not re.match(r"\s*WITH\s+\w+\s+AS\s*\(", codes[0], re.I):
        return [], lines, []
    depth, end = 0, None
    for i, c in enumerate(codes):
        if i and depth == 0:
            st, prev = c.strip(), codes[i - 1].strip()
            if not (prev.endswith(",") or st.startswith(",") or re.match(r",?\s*\w+\s+AS\s*\(", st, re.I)):
                end = i
                break
        depth += c.count("(") - c.count(")")
    if end is None:
        raise ValueError("after the CTE(s) the main SELECT must follow on its own clause lines")
    ctes, depth, cur = [], 0, None
    for i, c in enumerate(codes[:end]):
        m = re.match(r"\s*(?:WITH\s+|,\s*)?(\w+)\s+AS\s*\((.*)$", c, re.I) if depth == 0 else None
        if m:
            cur = [m.group(1), m.group(2)]
            depth = 1 + m.group(2).count("(") - m.group(2).count(")")
        else:
            cur[1] += " " + c
            depth += c.count("(") - c.count(")")
        if depth <= 0:
            body = cur[1].rstrip().rstrip(",").rstrip()
            ctes.append((cur[0], body[:body.rfind(")")].strip(), i))
            depth = 0
    if not 1 <= len(ctes) <= 3:
        raise ValueError("use 1-3 CTEs (WITH a AS (...), b AS (...))")
    return lines[:end], lines[end:], ctes


def wrap_query_lines(lines, width=40):
    """Plain query walkthrough: a line longer than the panel is split at spaces into indented continuation lines."""
    out = []
    for l in lines:
        code = str(l.get("code", ""))
        if len(code) <= width + 4:
            out.append(l)
            continue
        parts, cur = [], ""
        for w in code.split():
            if cur and len(cur) + 1 + len(w) > width:
                parts.append(cur)
                cur = "  " + w
            else:
                cur = f"{cur} {w}" if cur else w
        parts.append(cur)
        out.append({**l, "code": parts[0]})
        out += [{"code": p, "at": "", "explain": ""} for p in parts[1:]]
    return out


def merge_open_lines(v, drop_alias=True):
    """A subquery the AI split over lines ("WHERE amount = (" / "SELECT MAX(amount)" / ... / ")") goes back on ONE line:
    the live table runs one line at a time."""
    out, buf = [], None
    for l in v.get("lines", []):
        code = str(l.get("code", "")).strip().rstrip(";")
        if buf is None and out and re.match(r"ON\b", code, re.I) and re.match(r"(LEFT |RIGHT |INNER |FULL |CROSS )?(OUTER )?JOIN\b", out[-1]["code"], re.I):
            out[-1] = {**out[-1], "code": out[-1]["code"] + " " + code}  # "ON ..." belongs on its JOIN line
            continue
        if buf is None and out and (code.startswith("(") or re.search(r"(=|<|>|\bIN|\bAND|\bOR|\bNOT)\s*$", out[-1]["code"], re.I)):
            buf = out.pop()  # "WHERE amount =" + "(SELECT ...)" -> one line
        if buf is not None and "FROM" in buf["code"].upper().rsplit("(", 1)[-1] \
                and re.match(r"(ORDER BY|LIMIT|(LEFT |INNER |RIGHT )?JOIN)\b", code, re.I):
            buf["code"] += ")" * (buf["code"].count("(") - buf["code"].count(")"))  # forgot to close the subquery
            out.append(buf); buf = None
        if buf is None:
            buf = {**l, "code": code}
        else:
            buf["code"] = re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", buf["code"] + " " + code))
            if l.get("explain") and len(str(buf.get("explain", ""))) < 30:
                buf["explain"] = (str(buf.get("explain", "")) + " - " + str(l["explain"])).strip(" -")
        if buf["code"].count("(") <= buf["code"].count(")"):
            out.append(buf); buf = None
    if buf is not None:
        out.append(buf)
    for l in out[-1:]:  # the last line's subquery was never closed
        if l["code"].count("(") > l["code"].count(")"):
            l["code"] += ")" * (l["code"].count("(") - l["code"].count(")"))
    for l in (out if drop_alias else []):  # "(SELECT MAX(amount) FROM orders o2 WHERE o2.city = o1.city)" -> "... FROM orders WHERE city = o1.city"
        m = re.search(r"\(SELECT\b[^()]*(?:\([^()]*\)[^()]*)*\)", l["code"], re.I)
        if m:
            sub = m.group(0)
            a = re.search(r"\bFROM\s+(\w+)\s+(?:AS\s+)?(\w+)\b", sub, re.I)
            if a and a.group(2).upper() not in ("WHERE", "GROUP", "ORDER", "LIMIT", "JOIN", "HAVING"):
                new = sub[:a.start()] + "FROM " + a.group(1) + sub[a.end():]
                l["code"] = l["code"].replace(sub, re.sub(rf"\b{a.group(2)}\.", "", new))
    v["lines"] = [l for l in out if l["code"]]


def cte_phases(lines):
    """WITH a AS (...), b AS (...) + main SELECT -> [("a", [its inner lines]), ("b", [...]), (None, [main lines])], or None.
    user 2026-12-24: each CTE is built LIVE (its rows appear / group / rank), then fixed as a table; the main SELECT
    finally runs live on those tables."""
    pre, main, ctes = split_cte(lines)
    if not ctes:
        return None
    phases, start = [], 0
    for name, _, last in ctes:
        block = [dict(l) for l in pre[start:last + 1]]
        block[0]["code"] = re.sub(r"^\s*(?:WITH\s+|,\s*)?\w+\s+AS\s*\(", "", str(block[0].get("code", "")), flags=re.I)
        cl = str(block[-1].get("code", "")).rstrip().rstrip(",").rstrip()
        block[-1]["code"] = cl[:-1] if cl.endswith(")") else cl
        out, carry = [], ""
        for l in block:  # empty lines ("WITH a AS (", ")") give their explanation to the next real line
            code, ex = str(l.get("code", "")).strip(), str(l.get("explain", "")).strip()
            if not code:
                carry = (carry + " " + ex).strip()
                continue
            out.append({**l, "code": code, "explain": (carry + " " + ex).strip()})
            carry = ""
        if carry and out:
            out[-1]["explain"] = (out[-1]["explain"] + " " + carry).strip()
        phases.append((name, out))
        start = last + 1
    phases.append((None, [dict(l) for l in main]))
    return phases


CLAUSE_RE = re.compile(r"\b(?:FROM|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT|(?:LEFT |RIGHT |INNER |FULL |CROSS )?(?:OUTER )?JOIN)\b", re.I)


def split_clauses(lines):
    """'FROM orders GROUP BY city' -> 'FROM orders' + 'GROUP BY city' (the live table needs one clause per line);
    a clause inside brackets (a subquery) stays where it is."""
    out = []
    for l in lines:
        code = str(l.get("code", ""))
        cuts, depth = [], 0
        for i, ch in enumerate(code):
            depth += (ch == "(") - (ch == ")")
            if depth == 0 and i > 0 and code[i - 1] == " ":
                m = CLAUSE_RE.match(code, i)
                if m and not re.match(r"(LEFT|RIGHT|INNER|FULL|CROSS|OUTER)\s*$", code[:i].rstrip().split(" ")[-1] + " ", re.I):
                    cuts.append(i)
        if not cuts:
            out.append(l)
            continue
        parts = [code[a:b].strip() for a, b in zip([0] + cuts, cuts + [len(code)])]
        out.append({**l, "code": parts[0]})
        out += [{"code": p, "at": "", "explain": ""} for p in parts[1:]]
    return out


def live_one(Q, tables, lines, min_lines, max_rows, orig):
    """One live query (a CTE step or the main SELECT) -> (spec, its cleaned lines). Raises ValueError for the AI."""
    import copy
    for drop in (True, False):  # first with the subquery alias dropped (shorter line); if that breaks the query, as written
        vv = {"lines": copy.deepcopy(lines)}
        merge_open_lines(vv, drop)
        vv["lines"] = split_clauses(vv["lines"])
        plan = {"tables": copy.deepcopy(tables), "lines": [str(l.get("code", "")) for l in vv["lines"]],
                "notes": [str(l.get("explain", "")) for l in vv["lines"]]}
        changed = drop and any(re.search(r"\(SELECT", l["code"], re.I) for l in vv["lines"])
        Q.MIN_LINES, Q.MAX_RES_ROWS = min_lines, max_rows
        try:
            db = Q.check_plan(plan)
            spec = Q.build_events(plan, db, intro_at=0, countdown=False, max_dur=999)
            break
        except ValueError as e:
            if changed and re.search(r"not found|does not run|Binder|Catalog", str(e)):
                continue
            hint = (" - window functions only inside a CTE (WITH ranked AS ( SELECT ..., ROW_NUMBER() OVER (...) AS rnk"
                    " FROM ... ) then WHERE rnk = 1), or a one-line WHERE subquery") \
                if re.search(r"\b(OVER|ROW_NUMBER|RANK|DENSE_RANK)\b", " ".join(plan["lines"]), re.I) else ""
            print("  live query was: " + " | ".join(str(l.get("code", "")) for l in orig)[:400], flush=True)
            raise ValueError(f"query visual (live table): {e}{hint}")
        except Exception as e:  # noqa: BLE001  (DuckDB errors)
            if changed:
                continue
            print("  live query was: " + " | ".join(str(l.get("code", "")) for l in orig)[:400], flush=True)
            raise ValueError(f"query visual (live table): the query does not run on its tables: {str(e).splitlines()[0][:160]}")
    for e in spec["events"]:  # which query line each change belongs to (the page re-times it to the voice)
        e["li"] = max([i for i, t in enumerate(spec["t_line"]) if t <= e["t"] + 0.01] or [0])
    # bottom: the tables may reach into the caption area (user 2026-12-23)
    spec.update(wrap=36, dur=9999, intro=0, bottom=1900, question="", title="", sub="", tag=" ", n=None, trick="", level="", lc=None)
    return spec, vv["lines"]


def live_spec(v, min_lines=3):
    """user 2026-12-23: the main reel's query walkthrough gets the Quick SQL LIVE table - the rows change as each
    line is explained; every state comes from DuckDB. With CTEs (user 2026-12-24) it is a list of live steps:
    {"phases": [spec per CTE ..., spec of the main SELECT]}. Raises ValueError with a reason the AI can fix."""
    sys.path.insert(0, os.path.join(GEN, "quick"))
    import quick_reel as Q
    import copy
    if Q.K != LIVE_K:
        Q.WATCH = {k: round(x / Q.K * LIVE_K, 2) for k, x in Q.WATCH.items()}
        Q.SELECT_STEP, Q.K = round(1.9 * LIVE_K, 2), LIVE_K
    tabs = v.get("tables")
    if not isinstance(tabs, list) or not tabs:
        raise ValueError('the "query" visual needs "tables": the sample rows the query runs on (a live table shows them changing)')
    Q.MAX_COLS = 4
    Q.MAX_RES_COLS = 4
    Q.SUBQ_MAX, Q.LINE_MAX, Q.MAX_LINES = 125, 125, 9  # user 2026-12-24: the live box wraps long lines - complex queries fit
    base_tabs = [{"name": str(t.get("name", "")), "columns": [str(c) for c in t.get("columns", [])],
                  "rows": [list(r) for r in t.get("rows", [])]} for t in tabs if isinstance(t, dict)]
    toy = toy_data(base_tabs)
    if toy:
        raise ValueError(f"query visual (live table): use realistic data like a real company database, not toy data ({toy})")
    orig = copy.deepcopy(v["lines"])
    phases = cte_phases(copy.deepcopy(orig))
    if not phases:
        spec, v["lines"] = live_one(Q, base_tabs, orig, min_lines, 4, orig)
        return spec
    db = Q.load_db(copy.deepcopy({"tables": base_tabs}))
    cte_tabs, specs, all_lines = [], [], []
    for name, plines in phases:
        txt = " ".join(str(l.get("code", "")) for l in plines)
        use = [t for t in cte_tabs + base_tabs if re.search(rf'\b{re.escape(t["name"])}\b', txt, re.I)]
        step = f"CTE {name}" if name else "the main SELECT"
        if not use:
            raise ValueError(f"query visual (live table): {step} uses none of the tables")
        if len(use) > 3:
            raise ValueError(f"query visual (live table): {step} may use at most 3 tables / CTEs")
        spec, lines = live_one(Q, use, plines, 2, 6 if name else 4, orig)
        if name:  # its result becomes a fixed table for the next steps
            inner = " ".join(l["code"] for l in lines)
            try:
                cur = db.execute(inner)
                cols, rows = [d[0] for d in cur.description], cur.fetchall()
                db.execute(f'CREATE TABLE "{name}" AS {inner}')
            except Exception as e:  # noqa: BLE001
                raise ValueError(f"query visual (live table): CTE {name} does not run: {str(e).splitlines()[0][:140]}")
            cte_tabs.append({"name": name, "columns": cols,
                             "rows": [[Q.show(x) if x is not None else None for x in r] for r in rows]})
        names = [t["name"] for t in use]
        done = [f"{c['name']} AS ( … )" for c in cte_tabs if c["name"] != name]  # the CTEs already built, folded
        head = "WITH " + ", ".join(done + ([f"{name} AS ("] if name else []))
        spec.update(head=head, file=f"🧩 {name} AS (" if name else "query.sql", res_name=name or "",
                    cte_tis=[i for i, n in enumerate(names) if n in {c["name"] for c in cte_tabs} and n != name],
                    n0=len(all_lines))
        all_lines += lines
        specs.append(spec)
    v["lines"] = all_lines
    v["full_lines"] = [str(l.get("code", "")) for l in orig]  # the whole query as written (pinned card, first comment)
    return {"phases": specs}


def live_pages(beats):
    """beat id -> the Quick SQL page (quick.html) for its live table, shown inside the reel in an iframe."""
    base = open(os.path.join(GEN, "quick", "quick.html"), encoding="utf-8").read()
    css = ('<link href="https://fonts.googleapis.com/css2?family=DM+Mono:wght@400;500&family=Inter:wght@500;600;800'
           '&family=Space+Grotesk:wght@500;700&display=swap" rel="stylesheet"><style>html,body{background:transparent!important}'
           '#grid,#glow,#tag,#title,#sub,#intro,#cd,#ans,#dim,#handle{display:none!important}'
           '#ed{left:20px!important;width:1040px!important}#hl{width:1004px!important}'
           '#res{left:90px!important;width:880px!important}</style>')  # room for the ✓/✗ marks  # user: query box full width
    retime = """window.retime = (jt, start) => {  // line i starts when the voice says it, never sooner than its animation allows
  const n = S.lines.length, nt = [];
  for (let i = 0; i < n; i++) nt[i] = i ? Math.max(jt[i] ?? 0, nt[i - 1] + (S.t_line[i] - S.t_line[i - 1])) : Math.max(jt[0] ?? start, start + 0.3);
  const sh = nt.map((x, i) => x - S.t_line[i]);
  S.events.forEach(e => { if (!e.abs) e.t += sh[e.li ?? n - 1]; });
  S.t_line = nt; S.intro = start + 0.05;  // the editor is on screen as soon as the beat starts (no blank gap)
  return Math.max(nt[n - 1] + (S.d_line[n - 1] || 0), ...S.events.map(e => e.t));  // when this step is done
};
"""
    out = {}
    for b in beats:
        v = b.get("visual") or {}
        if v.get("type") == "query" and v.get("live"):
            pages = []
            for sp in v["live"].get("phases") or [v["live"]]:  # CTE steps: one live page each (user 2026-12-24)
                html = base.replace("</head>", css + "</head>", 1).replace("__SPEC__", json.dumps({**sp, "bottom": 1800, "wrap": 34, "lh": 76, "efs": 42, "dense": 7, "edw": 1040, "maxScale": 1.0, "dimSrc": True}, ensure_ascii=False))
                pages.append(html.replace("window.renderFrame = t =>", retime + "window.renderFrame = t =>", 1))
            out[b["id"]] = pages
    return out


def check_script(sc, post):
    if isinstance(sc, list) and len(sc) == 1 and isinstance(sc[0], dict):  # the AI wrapped the script in a list
        sc = sc[0]
    if not isinstance(sc, dict):
        raise ValueError('return ONE JSON object {"format": ..., "plan": ..., "beats": [...]}, not a list')
    beats = sc.get("beats") or []
    if len(beats) != 7:
        raise ValueError(f"need 7 beats, got {len(beats)}")
    # check_hook(sc, ...) disabled 2026-12-13: forcing the format's example pattern made the AI copy it; data-driven hook rules below instead
    used = {e["format"] for e in earlier_reels(post) if e.get("format")}
    if sc.get("format") in used:  # a follow-up on a topic must not look like the earlier post
        raise ValueError(f'this topic already had a {sc["format"]} reel; pick a different story format')
    for i, b in enumerate(beats):
        b["id"] = ["hook", "b1", "b2", "b3", "b4", "galti", "recap"][i]
        if i > 0:
            v = b.get("visual")
            if not isinstance(v, dict) or v.get("type") not in VISUALS:
                raise ValueError(f"beat {b['id']}: visual.type must be one of {sorted(VISUALS)}")
            need = VISUALS[v["type"]]
            if not v.get(need):
                raise ValueError(f"beat {b['id']}: {v['type']} visual needs '{need}'")
            if v["type"] == "query":
                full = " ".join(str(l.get("code", "")) for l in v["lines"]).upper()
                is_select = "SELECT" in full and "FROM" in full
                is_other = re.search(r"\b(CREATE|ALTER|INSERT|UPDATE|DELETE|MERGE|DROP|TRUNCATE|GRANT|EXPLAIN|BEGIN|START TRANSACTION)\b", full)
                # a SELECT needs its clauses on 3+ lines; a short DDL/DML statement (CREATE INDEX ...) may be 1-2 lines
                if not (is_select or is_other) or len(v["lines"]) < (1 if is_other else 3):
                    raise ValueError(f"beat {b['id']}: a query visual must hold the FULL statement, 3-7 lines "
                                     f"(SELECT ... FROM ..., or CREATE/ALTER/INSERT/UPDATE/DELETE ... for DDL/DML topics)")
                bank = post_bank(post)
                if bank:  # the bank's query + tables, never the AI's own (the AI only explains them)
                    if len(v["lines"]) != len(bank["lines"]):
                        if LIVE_STRICT:
                            raise ValueError(f'the "query" visual must have exactly these {len(bank["lines"])} lines, in this '
                                             f'order, each with its own explain: ' + json.dumps(bank["lines"], ensure_ascii=False))
                        # late attempts: never lose the reel - the bank's lines with simple explanations
                        print(f"  {b['id']}: AI kept the wrong lines; using the bank query with simple explanations", flush=True)
                        v["lines"] = [{"code": c, "at": "", "explain": clause_explain(c)} for c in bank["lines"]]
                    for l, code in zip(v["lines"], bank["lines"]):
                        l["code"] = code
                    v["tables"] = json.loads(json.dumps(bank["tables"]))
                if is_select and not is_other:
                    try:
                        v["live"] = live_spec(v)  # the live table (user 2026-12-23)
                        v.pop("output", None)     # the RESULT table shows the answer
                    except ValueError as e:
                        if LIVE_STRICT:
                            raise
                        print(f"  {b['id']}: live table still failing ({e}); using the plain query walkthrough", flush=True)
                if not all(len(str(l.get("explain", "")).split()) >= 4 for l in v["lines"]
                           if len(re.sub(r"[\s(),;]", "", str(l.get("code", "")))) > 0):  # a bare ")" line needs none
                    raise ValueError(f"beat {b['id']}: every query line needs an 'explain' of 4-7 Hinglish words "
                                     f"saying what the clause does and why (e.g. 'Har user rakho, order ho ya na ho')")
                code_words = set(re.findall(r"[a-z_]+", full.lower()))
                said = re.findall(r"[a-z_]+", str(b.get("cap", "")).lower())
                need = (max(20, 4 * sum(len(str(l.get("code", "")).strip()) > 3 for l in v["lines"])) if is_scenario(post)
                        else max(40 if post.get("interview") else 28, 6 * len(v["lines"])))
                reads_code = said and sum(w in code_words for w in said) / len(said) > 0.5
                if reads_code or len(str(b.get("cap", "")).split()) < need:
                    lead = ["Pehle,", "Phir,", "Uske baad,", "Phir,", "Uske baad,", "Phir,", "Aur"]
                    parts = []
                    spoken = [l for l in v["lines"] if str(l.get("explain", "")).strip()]  # bare ")" lines are not spoken
                    for k, l in enumerate(spoken):
                        intro = "Aakhir mein," if k == len(spoken) - 1 and k > 0 else lead[min(k, len(lead) - 1)]
                        ex = str(l["explain"]).strip().rstrip(".")
                        first = re.sub(r"[^a-z ]", "", ex.lower()).split()[:2]
                        if first and (first[0] in ("pehle", "phir", "aakhir", "aur") or first == ["uske", "baad"]):
                            ex = re.sub(r"^\W*(pehle|phir|aakhir mein|aur|uske baad)\W*", "", ex, flags=re.I)
                        if len(ex) > 1 and ex[0].isupper() and ex[1].islower():
                            ex = ex[0].lower() + ex[1:]
                        sentence = f"{intro} {ex}."
                        l["at"] = sentence.split()[0]
                        parts.append(sentence)
                    b["cap"] = b["say"] = " ".join(parts)
                    print(f"  {b['id']}: voice now explains each query line ({len(b['cap'].split())} words)", flush=True)
            if v["type"] == "query" and not v.get("live"):  # live table failed (late attempts): wrap long lines, never lose the reel
                v["lines"] = wrap_query_lines(v["lines"])
            if v["type"] in ("code", "query") and not v.get("live") and any(len(str(l.get("code", ""))) > 44 for l in v["lines"]):
                raise ValueError(f"beat {b['id']}: code lines must be <= 40 chars (split long clauses over two lines)")
            if v["type"] == "table" and (len(v["columns"]) > 4 or len(v.get("rows", [])) > 5):
                raise ValueError(f"beat {b['id']}: table max 4 columns, 4 rows")
            if len(str(b.get("title", ""))) > 30:  # shorten instead of rejecting the whole script
                t = str(b["title"])[:28]
                b["title"] = t.rsplit(" ", 1)[0] if " " in t else t
            if i > 1 and v["type"] not in ("query", "demo", "code", "table") \
                    and v["type"] == beats[i - 1].get("visual", {}).get("type"):
                raise ValueError(f"beat {b['id']}: don't use the same visual type twice in a row")
        if SCRIPT == "roman":
            b["say"] = b.get("cap") or b.get("say")
        if not b.get("say") or not b.get("cap"):
            raise ValueError(f"beat {i + 1}: say/cap missing")
        capw = {re.sub(r"[^a-z0-9]", "", w.lower()) for w in b["cap"].split()}
        b["cues"] = [c for c in (b.get("cues") or []) if isinstance(c, dict)
                     and re.sub(r"[^a-z0-9]", "", str(c.get("word", "")).lower()) in capw
                     and c.get("do") in ("pop", "highlight", "zoom", "shake", "kinetic", "emoji", "flash")]
        auto_cues(b, i)
        if SCRIPT == "deva" and not re.search(r"[\u0900-\u097F]", b["say"]):
            raise ValueError(f'beat {i + 1}: "say" must have Hindi words in Devanagari')
    b1 = beats[1]
    if not b1.get("visual", {}).get("type"):  # no visual at all: fall back to a definition card
        words = b1["cap"].split()
        b1["visual"] = {"type": "define", "term": post.get("topic", "")[:24],
                        "meaning": " ".join(words[:14])[:80], "at": words[0] if words else "",
                        "meaning_at": words[min(3, len(words) - 1)] if words else ""}
    for b in beats:
        fix_define(b)
    keys = r"\b(matlab|yaani|yani|means|kehte|definition|ka matlab)\b"
    if post.get("interview"):
        keys = keys[:-3] + r"|nikalna|nikalo|nikaalna|dhundhna|dhundho|find|chahiye|sawaal|problem|question)\b"
    if b1["visual"]["type"] == "define" and not re.search(keys, b1["cap"].lower()):
        raise ValueError('b1 must say what the topic is ("<topic> matlab ...")' +
                         (' or what the interview question asks ("har department ka top earner nikalna hai")'
                          if post.get("interview") else ''))
    miss = missing_points(post, " ".join(b["cap"] for b in beats))
    if len(miss) > 1:
        raise ValueError(f"the reel must teach the carousel's key points; these are missing from the voice: {miss}")
    for b in beats[2:5]:
        fix_demo(b)
    kinds = [b.get("visual", {}).get("type") for b in beats[1:]]
    if "quiz" in kinds:
        raise ValueError('no quiz: use that beat to SHOW the query working on the rows (a live "demo")')
    total = sum(len(b["cap"].split()) for b in beats)
    lo, hi, aim = word_limits(post)
    if ENGINE == "gemini" and total > hi:  # target 30-45 s; user allows ~10-15 s more (<= ~60 s)
        raise ValueError(f"the script is {total} words (~{total // 3} s); cut it to {aim} words - shorter lines, "
                         "keep only what teaches the topic")
    parts = re.split(r"(?<=[.!?])\s", beats[0]["cap"].strip())
    first = parts[0]
    if ENGINE == "gemini" and first.rstrip(" 🤔👀🧐").endswith("?") and (len(first.split()) > 5 or len(parts) < 2):
        raise ValueError(f'hook "{first}" is an open question - question hooks get ~40% fewer views here. Use a bold '
                         'statement / trap (e.g. "GROUP BY rows kha jaata hai, ye nahi khaata"), or a 2-4 word teaser '
                         'question answered right away ("SQL mein loop? Haan bhai, ho sakta hai")')
    if ENGINE == "gemini" and len(first.split()) > 13:  # target 8 words; user allows 4-5 more
        raise ValueError(f'hook first sentence "{first}" is {len(first.split())} words; make it <= 8 words that stop '
                         'the scroll (a challenge / bold claim, e.g. "90% log ye query galat likhte hain")')
    if ENGINE == "gemini" and total < lo:
        raise ValueError(f"the script is only {total} words (~{total // 3} s); write {aim} words - give the practical "
                         "beats (demo / query / code) more explanation of what happens and why")
    practical = [k for k in kinds[1:4] if k in ("demo", "query", "code")]
    if not practical:
        raise ValueError('make it practical: at least one of b2-b4 must show real SQL working - a live "demo", '
                         'a typed "query" walkthrough, or "code" with its real output')
    qt = post.get("qtype") or "query"
    if post.get("interview") and qt == "difference" and "compare" not in kinds[1:4]:
        raise ValueError('difference interview reel: one of b2-b4 must be a "compare" of both sides')
    if post.get("interview") and qt == "query" and "query" not in kinds[1:4]:
        raise ValueError('interview reel: one of b2-b4 must be the "query" walkthrough (write the full query line by line)')
    for b in beats[2:5]:
        if b.get("visual", {}).get("type") == "query" and len(b["cap"].split()) < 14:
            raise ValueError(f"{b['id']}: explain every line of the query (what + why), 15-25 words")
    demo_beats = [b for b in beats[2:5] if b.get("visual", {}).get("type") == "demo"]
    for b in demo_beats:
        if len(b["visual"].get("steps") or []) < 2:
            raise ValueError(f'{b["id"]}: a live "demo" needs 2-5 steps so the rows visibly change')
    for b in demo_beats:
        rows = [list(map(str, r)) for r in b["visual"].get("rows") or []]
        for st in b["visual"].get("steps") or []:
            if st.get("op") == "insert":
                new_row = list(map(str, st.get("row") or []))
                if new_row in rows:
                    raise ValueError(f"demo: inserted row {new_row} is already in the starting rows - start with the rows that "
                                     "exist BEFORE the operation (the table may even start empty)")
                rows.append(new_row)
        if len(b["cap"].split()) < 14:
            raise ValueError(f"{b['id']} demo: too fast - narrate each step (what changes on the table and why), 15-25 words")
    if "cliff" in kinds:
        raise ValueError('do not use the "cliff" visual; the recap ends with takeaways (checklist / kinetic)')
    if os.environ.get("REEL_TONE", "").strip():
        slang = r"\b(bro|scene|literally|no cap|full on|lowkey|sach mein|ekdum|chill|bhai|yaar)\b"
        extras = [" No cap!", " Literally!", " Ekdum simple, bro!", " Full on clear!"]
        for k, b in enumerate([b for b in beats if b["id"] in ("hook", "b1", "b3", "galti", "recap")]):
            if len(re.findall(slang, " ".join(x["cap"] for x in beats).lower())) >= 5:
                break
            if not re.search(slang, b["cap"].lower()):  # top up Gen Z flavour instead of rejecting the script
                b["cap"] = b["say"] = b["cap"].rstrip() + extras[k % len(extras)]
        n = len(re.findall(slang, " ".join(b["cap"] for b in beats).lower()))
        if n < 5:
            raise ValueError(f"Gen Z tone: only {n} Gen Z phrases; use at least one per beat (bro, scene kya hai, "
                             f"literally, no cap, full on, lowkey, ekdum...) and 5+ in total")
    if re.search(r"\b(comment|next reel|agli reel)\b", beats[-1]["cap"].lower()):
        raise ValueError("the recap beat must not ask for comments or promise a next reel")
    return sc


async def tts_beat(text, path, rate=RATE):
    import edge_tts
    comm = edge_tts.Communicate(text, VOICE, rate=rate, boundary="WordBoundary")
    words = []
    with open(path, "wb") as f:
        async for ch in comm.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                words.append({"w": ch["text"], "t": ch["offset"] / 1e7, "d": ch["duration"] / 1e7})
    return words


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", path])
    return float(out.strip())


TTS_LOCK = []


def gemini_tts(text, wav, trim=True):
    import base64
    import time
    import wave
    import requests
    from generate import gemini_keys
    combos = TTS_LOCK[:1] or [(m, k) for m in GEMINI_TTS_MODELS for k in gemini_keys()]  # 2.5 on every key first
    voice = os.environ.get("REEL_GEMINI_VOICE", "").strip() or VOICE
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    plain = re.sub(r"\[[a-z ]+\]\s*", "", text)  # only the 2.5 model performs audio tags; others read them aloud
    for attempt in range(5 * len(combos)):
        model, key = combos[attempt % len(combos)]
        body["contents"][0]["parts"][0]["text"] = text if model in TAG_MODELS else plain
        styled = model.startswith("gemini-3.8")
        try:
            if styled:  # Interactions API: verbatim text + a style annotation per piece
                r = requests.post("https://generativelanguage.googleapis.com/v1beta/interactions",
                                  headers={"x-goog-api-key": key}, timeout=180, json={
                                      "model": model, "response_format": {"type": "audio"},
                                      "generation_config": {"speech_config": [{"voice": voice}]},
                                      "input": [{"type": "user_input", "content": [
                                          {"type": "text", "text": t, "annotations": [
                                              {"type": "speech_metadata", "style": VOICE_BASE + st}]}
                                          for t, st in tts_pieces(text)]}]})
            else:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  headers={"x-goog-api-key": key}, json=body, timeout=180)
        except requests.RequestException:
            continue
        if r.status_code in (429, 500, 503):
            print(f"  {model} (key {gemini_keys().index(key) + 1}): busy ({r.status_code})", flush=True)
            if (attempt + 1) % len(combos) == 0:
                time.sleep(30 * (attempt + 1) // len(combos))
            continue
        r.raise_for_status()
        if not TTS_LOCK:
            TTS_LOCK.append((model, key))
        raw = wav + ".raw.wav"
        try:  # a 200 answer can still hold no audio (e.g. finishReason OTHER): try the next model / key
            if styled:  # already a WAV file
                out = next(c for st in r.json().get("steps", []) for c in st.get("content", []) if c.get("type") == "audio")
                audio = base64.b64decode(out["data"])
            else:
                pcm = base64.b64decode(r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        except (KeyError, IndexError, StopIteration, ValueError):
            why = "no audio"
            try:
                why = str(r.json()["candidates"][0].get("finishReason", why))[:40]
            except (KeyError, IndexError, ValueError):
                pass
            print(f"  {model}: answered without audio ({why}), trying again", flush=True)
            continue
        if styled:
            open(raw, "wb").write(audio)
        else:
            with wave.open(raw, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(24000)
                w.writeframes(pcm)
        if trim:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af", TRIM, wav], check=True)
            os.remove(raw)
        else:
            os.replace(raw, wav)
        return duration(wav)
    raise RuntimeError("Gemini TTS did not answer")


TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
        "silenceremove=start_periods=1:start_threshold=-45dB,areverse")


TAGS = {"hook": "[excited]", "b1": "[excited]", "b2": "[energetic]", "b3": "[energetic]", "b4": "[playful]",
        "galti": "[teasing]", "recap": "[confident]"}


def tagged(b, hook_tag=True, tags=True):
    """Gemini TTS audio tags for an energetic Gen Z delivery (not spoken, not shown in captions).
    The very first tag of a recording is sometimes read aloud, so the hook's tag goes after its first sentence."""
    if not tags:
        return b["say"]
    say = re.sub(r"\b(Galat|galat)\b", r"[laughs] \1", b["say"], count=1)
    tag = TAGS.get(b.get("id"), "[energetic]")
    if b.get("id") == "hook":
        if not hook_tag:
            return say
        m = re.search(r"[?!.]\s", say)
        return f"{say[:m.end()]}{tag} {say[m.end():]}" if m else say
    return f"{tag} {say}"


TAG_WORDS = ("excited", "playful", "energetic", "teasing", "confident", "laughs")


def leaked_tags(wav, script=""):
    """Right after TTS: transcribe the WHOLE recording and return audio-tag words that were spoken aloud
    (words the script itself says do not count). Groq Whisper first (own quota), Gemini as backup."""
    import base64
    import requests
    from generate import gemini_keys
    clip = wav + ".check.mp3"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-ac", "1", "-ar", "16000", "-b:a", "48k", clip],
                   check=False)
    said = set(re.findall(r"[a-z]+", script.lower()))
    found = lambda text: [t for t in TAG_WORDS if t in re.findall(r"[a-z]+", text.lower()) and t not in said]
    try:
        audio = open(clip, "rb").read()
    except OSError:
        return []
    finally:
        if os.path.exists(clip):
            os.remove(clip)
    if os.environ.get("GROQ_API_KEY"):
        for model in ("whisper-large-v3", "whisper-large-v3-turbo"):
            try:
                r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=120,
                                  headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
                                  files={"file": ("voice.mp3", audio, "audio/mpeg")},
                                  data={"model": model, "language": "en"})
                if r.ok:
                    return found(r.json().get("text", ""))
            except requests.RequestException:
                pass
    data = base64.b64encode(audio).decode()
    for k in gemini_keys()[:2]:
        for m in ("gemini-flash-lite-latest", "gemini-3.1-flash-lite"):
            try:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                                  headers={"x-goog-api-key": k}, timeout=90, json={"contents": [{"parts": [
                                      {"inline_data": {"mime_type": "audio/mp3", "data": data}},
                                      {"text": "Transcribe every spoken word exactly. Output only the words."}]}]})
                if r.ok:
                    return found(r.json()["candidates"][0]["content"]["parts"][0]["text"])
            except (requests.RequestException, KeyError, IndexError):
                pass
    return []


def gemini_tts_once(texts, wd):
    """One TTS request for the whole script (one consistent voice), then cut it into beats at the
    pause nearest to where each beat should end (by word count)."""
    full = os.path.join(wd, "voice", "full.wav")
    gemini_tts("\n\n".join(texts), full, trim=False)
    out = subprocess.run(["ffmpeg", "-i", full, "-af", "silencedetect=noise=-38dB:d=0.12", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
    total = duration(full)
    mids = [((st + e) / 2, e - st) for st, e in zip(starts, ends) if st > 0.3 and e < total - 0.3]
    words = [len(re.sub(r"\[[^]]*\]", "", t).split()) for t in texts]
    cum, cuts, last = 0, [], 0.0
    for i in range(len(texts) - 1):
        cum += words[i]
        want = total * cum / sum(words)
        win = 0.35 * total * words[i] / sum(words) + 0.6
        near = [(abs(m - want) - 0.4 * d, m) for m, d in mids if m > last + 0.4 and abs(m - want) <= win]
        if not near:
            return None
        last = min(near)[1]
        cuts.append(last)
    bounds = [0.0] + cuts + [total]
    lens = []
    for i in range(len(texts)):
        wav = os.path.join(wd, "voice", f"beat_{i}.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", full, "-ss", f"{bounds[i]:.3f}",
                        "-to", f"{bounds[i + 1]:.3f}", "-af", TRIM, wav], check=True)
        lens.append(duration(wav))
    return lens


def spread_words(cap, t0, length):
    ws = cap.split()
    weight = [len(w) + 2 for w in ws]
    total, acc, out = sum(weight), 0, []
    for w, k in zip(ws, weight):
        out.append({"w": w, "t": round(t0 + 0.05 + length * acc / total, 3), "d": 0.2})
        acc += k
    return out


def build_timeline(sc, wd, rate=RATE):
    os.makedirs(os.path.join(wd, "voice"), exist_ok=True)
    if ENGINE == "gemini":
        lens = gemini_tts_once([tagged(b) for b in sc["beats"]], wd)
        full = os.path.join(wd, "voice", "full.wav")
        script = " ".join(b["say"] for b in sc["beats"])
        leak = leaked_tags(full, script) if lens is not None and os.path.exists(full) else []
        if leak:  # the TTS read tags aloud: record again with no tags at all (plain but clean)
            print(f"  voice read tags aloud ({leak}): recording again without any audio tags", flush=True)
            lens = gemini_tts_once([tagged(b, tags=False) for b in sc["beats"]], wd)
        if lens is None:
            print("  could not split the voice cleanly, using one request per beat", flush=True)
            lens = [gemini_tts(tagged(b, tags=not leak), os.path.join(wd, "voice", f"beat_{i}.wav"))
                    for i, b in enumerate(sc["beats"])]
        gaps = HOOK_GAP + GAP * (len(lens) - 1)
        tempo = min(MAX_TEMPO, max(1.0, sum(lens) / (80 - gaps)))  # user 2026-12-23: 1.1x felt too fast, normal speed
        beats, t = [], 0.0
        for i, b in enumerate(sc["beats"]):
            wav, mp3 = os.path.join(wd, "voice", f"beat_{i}.wav"), os.path.join(wd, "voice", f"beat_{i}.mp3")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-af", f"atempo={tempo:.3f}",
                            "-ar", "44100", mp3], check=True)
            speech = duration(mp3)
            dur = speech + (HOOK_GAP if i == 0 else GAP)
            beats.append({"id": b["id"], "start": round(t, 3), "end": round(t + dur, 3),
                          "voice_start": round(t, 3), "words": spread_words(b["cap"], t, speech)})
            t += dur
        print(f"  gemini voice: {sum(lens):.1f}s raw, tempo x{tempo:.2f}", flush=True)
        return {"fps": FPS, "duration": round(t, 3), "beats": beats}

    beats, t = [], 0.0
    for i, b in enumerate(sc["beats"]):
        mp3 = os.path.join(wd, "voice", f"beat_{i}.mp3")
        words = asyncio.run(tts_beat(b["say"], mp3, rate))
        vlen = duration(mp3)
        speech = min(vlen, words[-1]["t"] + words[-1]["d"] + TAIL) if words else vlen
        dur = speech + (HOOK_GAP if i == 0 else GAP)
        cap = b["cap"].split()
        n = len(words)
        cw = [{"w": c, "t": round(t + words[min(n - 1, j * n // len(cap))]["t"], 3), "d": 0.2}
              for j, c in enumerate(cap)] if n else []
        beats.append({"id": b["id"], "start": round(t, 3), "end": round(t + dur, 3),
                      "voice_start": round(t, 3), "words": cw})
        t += dur
    return {"fps": FPS, "duration": round(t, 3), "beats": beats}


THEMES = {
    "neon":   ["#C6FF3D", "#FF4FD8", "#3DF5FF", "#0B0716"],
    "fire":   ["#FFC93D", "#FF5A36", "#FF9F45", "#140806"],
    "ocean":  ["#3DF5FF", "#4F7BFF", "#9DFFDF", "#05101C"],
    "matrix": ["#5CFF8A", "#00C26E", "#C6FF3D", "#03100A"],
    "gold":   ["#FFD23F", "#FF7EB6", "#B79BFF", "#100C04"],
    "candy":  ["#FF7EB6", "#B79BFF", "#7CC4FF", "#120818"],
    "interview": ["#FFD23F", "#FF3B3B", "#FFFFFF", "#0A0A0A"],
}


def theme_of(post, theme=None):
    names = list(THEMES)
    return theme if theme in THEMES else names[(post.get("part") or 0) % len(names)]


def thumb_data(post, theme=None):
    code = ""
    for s in post.get("slides", []):
        if s.get("type") == "code" and s.get("code"):
            lines = [ln for ln in str(s["code"]).split("\n") if ln.strip() and not ln.strip().startswith("--")]
            code = " ".join(" ".join(lines).split())
            break
    if len(code) > 150:
        code = code[:150].rsplit(" ", 1)[0] + " ..."
    return {"part": post.get("part"), "hook": re.sub(r"\[\[|\]\]", "", str(post.get("hook", ""))),
            "emoji": post.get("cover_sticker") or "", "topic": post.get("topic", ""), "code": code,
            "theme": THEMES["interview" if post.get("interview") else theme_of(post, theme)],
            "interview": bool(post.get("interview"))}


async def render_thumb(data, out_jpg):
    from playwright.async_api import async_playwright
    html = open(os.path.join(HERE, "thumb.html"), encoding="utf-8").read().replace(
        "__THUMB__", json.dumps(data, ensure_ascii=False))
    tmp = out_jpg + ".html"
    open(tmp, "w", encoding="utf-8").write(html)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1080, "height": 1920})
        await pg.goto("file://" + os.path.abspath(tmp))
        await pg.evaluate("document.fonts.ready.then(() => true)")
        await pg.wait_for_function("window.ready === true")
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=out_jpg, type="jpeg", quality=92)
        await b.close()
    os.remove(tmp)


async def capture(scene, out_mp4, cover_jpg, dur):
    import moving_id
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        async def ready():
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1080, "height": 1920})
            await pg.goto("file://" + scene)
            await pg.evaluate("document.fonts.ready.then(() => true)")
            await pg.wait_for_function("[...document.querySelectorAll('iframe.lvf')].every(f => f.contentWindow && f.contentWindow.ready && f.contentDocument.fonts.status === 'loaded')",
                                       timeout=60000)  # live tables (user 2026-12-23)
            await pg.wait_for_timeout(800)
            return b, pg
        places = await moving_id.plan(ready, dur)
        b, pg = await ready()
        await moving_id.put(pg, places)
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe",
                               "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264",
                               "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium",
                               "-r", str(FPS), out_mp4], stdin=subprocess.PIPE)
        n = round(dur * FPS)
        for i in range(n):
            for tries in range(3):  # a single stuck frame must not kill the whole reel
                try:
                    await pg.evaluate(f"window.renderFrame({i / FPS})")
                    ff.stdin.write(await pg.screenshot(type="jpeg", quality=92, timeout=90000))
                    break
                except Exception as e:  # noqa: BLE001
                    if tries == 2:
                        raise
                    print(f"  frame {i}: {type(e).__name__}, retrying", flush=True)
                    await pg.wait_for_timeout(2000)
            if i % (FPS * 10) == 0:
                print(f"  frame {i}/{n}", flush=True)
        ff.stdin.close()
        ff.wait()
        await pg.evaluate("window.renderFrame(1.2)")
        await pg.screenshot(path=cover_jpg, type="jpeg", quality=92)
        await b.close()


OUTRO = 2.2


TAIL = 0.6


def stretch_live(tl, beats):
    """user 2026-12-23 (option A): a live-table beat lasts until its last change (e.g. LIMIT) has landed and is
    readable; the voice waits, later beats move back. Mirrors scene.html's word matching + the page's retime()."""
    norm = lambda w: re.sub(r"[^a-z0-9_]", "", str(w).lower())
    for b in beats:
        v = b.get("visual") or {}
        if v.get("type") != "query" or not v.get("live"):
            continue
        bt = next(x for x in tl["beats"] if x["id"] == b["id"])
        words, frm, jt = bt["words"], 0, []
        for l in v["lines"]:  # the word each line lands on (same rule as scene.html find())
            k, hit = norm(l.get("at", "")), None
            if len(k) >= 2:
                for w in range(frm, len(words)):
                    x = norm(words[w]["w"])
                    if x == k or (len(k) >= 4 and x.startswith(k[:4]) and k.startswith(x[:4])):
                        frm, hit = w + 1, words[w]["t"] - 0.1
                        break
            jt.append(hit)
        first, last = bt["start"] + 0.25, max(bt["start"] + 0.65, bt["end"] - 0.55)
        for i, x in enumerate(jt):  # unmatched -> between neighbours
            if x is None:
                a = max([j for j in range(i) if jt[j] is not None] or [-1])
                z = min([j for j in range(i + 1, len(jt)) if jt[j] is not None] or [len(jt)])
                ta = jt[a] if a >= 0 else first
                tz = jt[z] if z < len(jt) else last
                jt[i] = ta + (tz - ta) * (i - a) / (z - a)
        phases = v["live"].get("phases") or [v["live"]]
        ps, all_nt, need = bt["start"], [], None
        for p, sp in enumerate(phases):  # mirrors scene.html: step p starts at its first line, never before step p-1 is done
            n0 = sp.get("n0", 0)
            n1 = phases[p + 1]["n0"] if p + 1 < len(phases) else len(jt)
            sub = jt[n0:n1]
            if p > 0:
                ps = max((sub[0] if sub else ps) - 0.6, ps)
            nt = []
            for i, x in enumerate(sub):
                nt.append(max(x, nt[-1] + sp["t_line"][i] - sp["t_line"][i - 1]) if i else max(x, ps + 0.3))
            sh = [a - b for a, b in zip(nt, sp["t_line"])]
            ev_end = [e["t"] + sh[min(e.get("li", len(sh) - 1), len(sh) - 1)] for e in sp["events"]]
            done = max([nt[-1] + (sp["d_line"][-1] if sp.get("d_line") else 0)] + ev_end)
            all_nt.append({"ps": round(ps, 3), "nt": [round(x, 3) for x in nt]})
            chip = next((e for e in sp["events"] if e["do"] == "chip"), None)
            if chip and p == len(phases) - 1:
                need = chip["t"] + sh[min(chip.get("li", len(sh) - 1), len(sh) - 1)] + 1.6
            ps = done + 1.0
        bt["live_nt"] = all_nt   # when each step's lines start (for the live sounds)
        if need is None:
            continue
        extra = round(need - bt["end"], 3)
        if extra <= 0.05:
            continue
        print(f"  {b['id']}: live table needs {extra:.1f}s more, the beat waits for it", flush=True)
        bt["end"] = round(bt["end"] + extra, 3)
        for x in tl["beats"][tl["beats"].index(bt) + 1:]:
            x["start"], x["end"], x["voice_start"] = (round(x[k] + extra, 3) for k in ("start", "end", "voice_start"))
            for w in x["words"]:
                w["t"] = round(w["t"] + extra, 3)
        tl["duration"] = round(tl["duration"] + extra, 3)
        for k in ("outro",):
            if k in tl:
                tl[k] = round(tl[k] + extra, 3)
    return tl


def read_hold(tl, beats):
    """user 2026-12-24: the last beats went by too fast to read. A beat stays on screen at least as long as its
    on-screen text needs (~22 chars/s + 1.2 s, 3.5-7 s); the voice of the next beat waits."""
    def text(x):
        if isinstance(x, str):
            return "" if x.startswith(("#", "http")) else x
        if isinstance(x, dict):
            return " ".join(text(v) for k, v in x.items() if k not in ("type", "at", "row_at", "file", "op", "live", "highlight"))
        if isinstance(x, list):
            return " ".join(text(v) for v in x)
        return str(x) if isinstance(x, (int, float)) else ""
    has_live = any((b.get("visual") or {}).get("live") for b in beats)
    for b in beats:
        v = b.get("visual") or {}
        if b["id"] == "hook" or v.get("live") or (has_live and b["id"] == "b1"):  # b1's table is already on the hook
            continue
        bt = next((x for x in tl["beats"] if x["id"] == b["id"]), None)
        if not bt:
            continue
        chars = len(re.sub(r"\s+", " ", text(v) + " " + str(b.get("title", ""))).strip())
        need = min(7.0, max(3.5, 1.2 + chars / 22))
        extra = round(need - (bt["end"] - bt["start"]), 3)
        if extra <= 0.1:
            continue
        print(f"  {b['id']}: holds {extra:.1f}s longer so its text can be read", flush=True)
        bt["end"] = round(bt["end"] + extra, 3)
        for x in tl["beats"][tl["beats"].index(bt) + 1:]:
            x["start"], x["end"], x["voice_start"] = (round(x[k] + extra, 3) for k in ("start", "end", "voice_start"))
            for w in x["words"]:
                w["t"] = round(w["t"] + extra, 3)
        tl["duration"] = round(tl["duration"] + extra, 3)
        if "outro" in tl:
            tl["outro"] = round(tl["outro"] + extra, 3)
    return tl


def live_sfx(tl, beats, part):
    """user 2026-12-23: the live table gets the Quick SQL sounds (keystrokes, ✓/✗ clicks, whooshes, success stinger),
    timed like the page's retime(), so the reel is not silent while the table is still changing."""
    sys.path.insert(0, os.path.join(GEN, "quick"))
    import quick_reel as Q
    out = []
    for b in beats:
        v = b.get("visual") or {}
        bt = next((x for x in tl["beats"] if x["id"] == b["id"]), None)
        if v.get("type") != "query" or not v.get("live") or not bt or not bt.get("live_nt"):
            continue
        timing = bt["live_nt"]
        if timing and not isinstance(timing[0], dict):  # an older saved timeline: one step
            timing = [{"nt": timing}]
        for sp, tm in zip(v["live"].get("phases") or [v["live"]], timing):  # every CTE step + the main SELECT
            nt = tm["nt"]
            sh = [x - t for x, t in zip(nt, sp["t_line"])]
            ev = [{**e, "t": e["t"] + sh[min(e.get("li", len(sh) - 1), len(sh) - 1)]} for e in sp["events"]]
            spec = {"n": part, "question": "", "q0": 0, "qchar": 0, "intro": 0.4, "lines": sp["lines"], "t_line": nt,
                    "d_line": sp["d_line"], "events": ev, "k": sp.get("k", 1)}
            snd = Q.sound_events(spec)[2:]   # no intro pop / page swoosh: the reel has its own beat whoosh
            out += [(round(t, 3), name, round(g * 0.8, 3)) for t, name, g in snd if bt["start"] - 0.2 <= t <= bt["end"] + 0.5]
    return sorted(out)


def add_outro(tl):
    """No outro any more (user 2026-12-10: no 'screenshot le lo' sheet, no cut back to the hook frame).
    The reel ends on the recap with a short tail after the last word; an old outro is removed on --rerender."""
    if "outro" in tl:
        tl["duration"] = round(tl.pop("outro") + TAIL, 3)
        tl["tail"] = True
    elif not tl.get("tail"):
        tl["duration"] = round(tl["duration"] + TAIL, 3)
        tl["tail"] = True
    return tl


def sfx_times(sc, tl):
    """Whoosh on every beat change, a 'ding' when the quiz answer and the cliffhanger CTA appear."""
    norm = lambda w: re.sub(r"[^a-z0-9]", "", str(w).lower())
    out = [{"t": round(b["start"], 3), "s": "whoosh"} for b in tl["beats"][1:]]
    for b, tb in zip(sc["beats"], tl["beats"]):
        v = b.get("visual") or {}
        key = v.get("right_at") if v.get("type") == "quiz" else v.get("cta_at") if v.get("type") == "cliff" else None
        hit = next((w["t"] for w in tb["words"] if key and norm(w["w"]) == norm(key)), None)
        if hit is not None:
            out.append({"t": round(hit, 3), "s": "drop" if v.get("type") == "quiz" else "ding"})
            if v.get("type") == "quiz":
                out.append({"t": round(max(tb["start"], hit - 1.3), 3), "s": "riser"})
        if v.get("type") == "demo":
            for st in v.get("steps") or []:
                t = next((w["t"] for w in tb["words"] if norm(w["w"]) == norm(st.get("at"))), None)
                if t is not None:
                    out.append({"t": round(t + 0.15, 3), "s": "pop"})
        if v.get("type") in ("code", "query") and not v.get("live"):  # live table: its own keystrokes
            for ln in v.get("lines") or []:
                t = next((w["t"] for w in tb["words"] if norm(w["w"]) == norm(ln.get("at"))), None)
                if t is not None:
                    out.append({"t": round(t, 3), "s": "type" if v["type"] == "code" else "tick"})
        for c in b.get("cues") or []:
            t = next((w["t"] for w in tb["words"] if norm(w["w"]) == norm(c.get("word"))), None)
            if t is not None and c.get("do") in ("kinetic", "emoji", "zoom", "shake", "flash"):
                out.append({"t": round(t + 0.05, 3), "s": "pop"})
    if tl.get("outro"):
        out += [{"t": tl["outro"], "s": "ding"}, {"t": round(tl["duration"] - 0.4, 3), "s": "whoosh"}]
    return sorted(out, key=lambda e: e["t"])


CHORDS = [(220, 261.63, 329.63), (174.61, 220, 261.63), (261.63, 329.63, 392), (196, 246.94, 293.66)]


def music_expr(dur):
    """Original synth loop (Am-F-C-G, 100 bpm): soft pad, bass, kick, offbeat hat. No samples, no copyright."""
    c = "floor(mod(t,9.6)/2.4)"
    pick = lambda k: "if(lt(%s,1),%s,if(lt(%s,2),%s,if(lt(%s,3),%s,%s)))" % (
        c, CHORDS[0][k], c, CHORDS[1][k], c, CHORDS[2][k], CHORDS[3][k])
    r, th, fi = pick(0), pick(1), pick(2)
    e = (f"0.045*(sin(2*PI*({r})*t)+sin(2*PI*({th})*t)+sin(2*PI*({fi})*t))*(0.65+0.35*sin(2*PI*0.25*t))"
         f"+0.07*sin(PI*({r})*t)*exp(-3*mod(t,0.6))"
         f"+0.22*sin(2*PI*52*t)*exp(-14*mod(t,0.6))"
         f"+0.025*(2*random(0)-1)*exp(-45*mod(t+0.3,0.6))")
    return f"aevalsrc=exprs='{e}':s=44100:d={dur:.2f}"


def mix(wd, tl, silent, final):
    inputs, filters, labels = ["-i", silent], [], []
    for i, b in enumerate(tl["beats"]):
        inputs += ["-i", os.path.join(wd, "voice", f"beat_{i}.mp3")]
        ms = int(round(b["voice_start"] * 1000))
        filters.append(f"[{i + 1}:a]adelay={ms}|{ms},volume=1.6[v{i}]")
        labels.append(f"[v{i}]")
    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,"
                   f"aresample=44100,aformat=channel_layouts=mono,asplit=2[vo][key]")
    filters.append(f"{music_expr(tl['duration'] + 0.5)},volume=0.55,afade=t=in:d=0.8,"
                   f"afade=t=out:st={max(0, tl['duration'] - 1.2):.2f}:d=1.2[mraw]")
    filters.append("[mraw][key]sidechaincompress=threshold=0.03:ratio=6:attack=15:release=350[mu]")
    fx = []
    for k, e in enumerate(tl.get("sfx", [])):
        ms = int(round(max(0, e["t"] - (0.12 if e["s"] == "whoosh" else 0)) * 1000))
        if e["s"] == "drop":
            ms = max(0, ms - 30)
        if e["s"] == "whoosh":
            src = "aevalsrc=exprs='0.35*(2*random(0)-1)*sin(PI*t/0.32)':s=44100:d=0.32,highpass=f=900,lowpass=f=6000"
        elif e["s"] == "type":
            src = ("aevalsrc=exprs='0.22*(2*random(0)-1)*exp(-60*mod(t,0.07))*lt(t,0.6)':s=44100:d=0.6,"
                   "highpass=f=1800,lowpass=f=7000")
        elif e["s"] == "tick":
            src = "aevalsrc=exprs='0.25*sin(2*PI*1800*t)*exp(-60*t)':s=44100:d=0.08"
        elif e["s"] == "riser":
            src = ("aevalsrc=exprs='(0.05+0.18*t/1.3)*((2*random(0)-1)*0.5+sin(2*PI*(200+700*t*t)*t))':s=44100:d=1.3,"
                   "highpass=f=300")
        elif e["s"] == "drop":
            src = "aevalsrc=exprs='0.55*sin(2*PI*(48+60*exp(-8*t))*t)*exp(-3.2*t)+0.2*(2*random(0)-1)*exp(-40*t)':s=44100:d=1.1"
        elif e["s"] == "pop":
            src = "aevalsrc=exprs='0.32*sin(2*PI*(520+900*exp(-30*t))*t)*exp(-22*t)':s=44100:d=0.18"
        else:
            src = "aevalsrc=exprs='0.30*sin(2*PI*1320*t)*exp(-9*t)+0.18*sin(2*PI*1980*t)*exp(-12*t)':s=44100:d=0.5"
        filters.append(f"{src},adelay={ms}|{ms}[fx{k}]")
        fx.append(f"[fx{k}]")
    if tl.get("live_sfx"):  # the live table's sounds, pre-mixed into one track
        sys.path.insert(0, os.path.join(GEN, "quick"))
        import quick_reel as Q
        lw = os.path.join(wd, "live_sfx.wav")
        Q.mix_sfx([tuple(x) for x in tl["live_sfx"]], tl["duration"] + 0.5, lw)
        inputs += ["-i", lw]
        filters.append(f"[{len(tl['beats']) + 1}:a]volume=1.0[lsx]")
        fx.append("[lsx]")
    filters.append(f"[vo][mu]{''.join(fx)}amix=inputs={2 + len(fx)}:normalize=0:duration=first,"
                   f"alimiter=limit=0.89:level=disabled[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters),
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    "-t", str(tl["duration"]), "-movflags", "+faststart", final], check=True)


def make_reel(post, out_root):
    pid = post["id"]
    voice_name = pick_voice()
    wd = os.path.join(out_root, f"reel_{pid}")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    feedback = None
    best = None
    previous = None
    fb_hist = []
    for attempt in range(1, 9):
        print(f"{pid} reel: asking AI for the script (attempt {attempt})", flush=True)
        global LIVE_STRICT
        LIVE_STRICT = attempt < 6
        raw = None
        try:
            raw = ask_script(post, feedback, previous, attempt)
            sc = check_script(raw, post)
            if sc.get("plan"):
                print(f"  format: {sc.get('format', '-')} | plan: {str(sc['plan'])[:200]}", flush=True)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            print(f"  bad script: {e}", flush=True)
            fb_hist.append(str(e))
            earlier = [f for f in dict.fromkeys(fb_hist[:-1]) if f != str(e)][-4:]
            feedback = str(e) + ("\nAlso keep these earlier problems fixed: " + " | ".join(earlier) if earlier else "")
            previous = raw if isinstance(raw, dict) else None
            continue
        voice_name = os.environ.get("REEL_VOICE") or "neerja_expressive"
        try:
            tl = build_timeline(sc, wd)
        except RuntimeError as e:
            if ENGINE != "gemini":
                raise
            print(f"  {e}: switching to the backup voice (neerja_expressive)", flush=True)
            wanted = os.environ.get("REEL_VOICE", "")
            os.environ["REEL_VOICE"] = voice_name = "neerja_expressive"
            pick_voice()
            try:
                tl = build_timeline(sc, wd)
            finally:  # only this reel uses the backup; the next one tries Gemini again
                os.environ["REEL_VOICE"] = wanted
                pick_voice()
        tl["voice"] = voice_name
        d = tl["duration"]
        words = sum(len(b["say"].split()) for b in sc["beats"])
        print(f"  voice: {d:.1f}s ({words} words)", flush=True)
        if MIN_SECONDS <= d <= MAX_SECONDS:
            break
        if d < MAX_SECONDS and (best is None or d > best[1]["duration"]):
            best = (sc, tl)
        need = round(words * 54 / d)
        feedback = (f"the reel is {d:.0f}s with {words} words; it must be 20-90s. "
                    f"Write about {need} words in total"
                    + (" (add a concrete example / one more detail per beat)." if d < MIN_SECONDS else " (cut words)."))
    else:
        if best is None:
            raise RuntimeError(f"{pid}: could not make a reel script of 20-90 seconds")
        sc, tl = best
        for rate in (("+22%", "+15%", "+8%") if ENGINE == "edge" else ()):
            tl = build_timeline(sc, wd, rate)
            print(f"  slower voice {rate}: {tl['duration']:.1f}s", flush=True)
            if tl["duration"] >= MIN_SECONDS:
                break
        if not MIN_SECONDS <= tl["duration"] <= MAX_SECONDS:
            raise RuntimeError(f"{pid}: reel is {tl['duration']:.0f}s, outside 20-90 s")

    stretch_live(tl, sc["beats"])
    read_hold(tl, sc["beats"])
    add_outro(tl)
    tl["sfx"] = sfx_times(sc, tl)
    tl["live_sfx"] = live_sfx(tl, sc["beats"], post.get("part") or 0)
    for f in ("reel_lib.js", "reel_base.css", "gsap.min.js"):
        shutil.copy(os.path.join(HERE, f), wd)
    html = open(os.path.join(HERE, "scene.html"), encoding="utf-8").read()
    caps = [[w["w"] for w in b["words"]] for b in tl["beats"]]
    html = (html.replace("__TL__", json.dumps(tl, ensure_ascii=False))
                .replace("__CAPS__", json.dumps(caps, ensure_ascii=False))
                .replace("__REEL__", json.dumps({"post": {**post, "hook": screen_hook(sc, post)}, "beats": sc["beats"],
                                              "theme": sc.get("theme"), "format": sc.get("format")}, ensure_ascii=False))
                .replace("__LIVE__", json.dumps(live_pages(sc["beats"]), ensure_ascii=False).replace("</", "<\\/")))
    scene = os.path.join(wd, "scene.html")
    open(scene, "w", encoding="utf-8").write(html)

    silent, final, cover = (os.path.join(wd, "silent.mp4"), os.path.join(wd, f"{pid}.mp4"),
                            os.path.join(wd, f"{pid}.jpg"))
    print("  rendering frames...", flush=True)
    asyncio.run(capture(scene, silent, cover, tl["duration"]))
    asyncio.run(render_thumb(thumb_data(post, sc.get("theme")), cover))
    mix(wd, tl, silent, final)
    sc["beat_times"] = [[round(b["start"], 2), round(b["end"], 2)] for b in tl["beats"]]
    sc["voice"] = voice_name = tl.get("voice", voice_name)
    json.dump({"voice": voice_name, "script": sc, "caption": sc.get("caption", "")},
              open(os.path.join(wd, "reel.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"  done: {final}", flush=True)
    return final, cover, sc


def rerender(wd):
    old = open(os.path.join(wd, "scene.html"), encoding="utf-8").read()
    tl = add_outro(json.loads(re.search(r"const TL = (\{.*?\}); const CAPS", old, re.S).group(1)))
    caps = re.search(r"const CAPS = (\[.*?\]); const R =", old, re.S).group(1)
    reel = re.search(r"const R = (\{.*\});</script>", old.split("; const LIVE = ")[0] + ";</script>", re.S).group(1)
    r = json.loads(reel)
    r["post"]["hook"] = screen_hook({"beats": r["beats"]}, r["post"])  # hook text = the spoken hook
    for b in r["beats"]:
        if (b.get("visual") or {}).get("type") == "demo":
            fix_sorts(b["visual"])  # older scripts may carry a wrong sort order
    try:
        r.setdefault("format", json.load(open(os.path.join(wd, "reel.json"), encoding="utf-8"))["script"].get("format"))
    except (OSError, ValueError, KeyError):
        pass
    stretch_live(tl, r["beats"])
    read_hold(tl, r["beats"])
    add_outro(tl)  # the short tail after the last beat (again, if the recap was cut)
    reel = json.dumps(r, ensure_ascii=False)
    for f in ("reel_lib.js", "reel_base.css", "gsap.min.js"):
        shutil.copy(os.path.join(HERE, f), wd)
    html = (open(os.path.join(HERE, "scene.html"), encoding="utf-8").read()
            .replace("__TL__", json.dumps(tl, ensure_ascii=False)).replace("__CAPS__", caps).replace("__REEL__", reel)
            .replace("__LIVE__", json.dumps(live_pages(r["beats"]), ensure_ascii=False).replace("</", "<\\/")))
    scene = os.path.join(wd, "scene.html")
    open(scene, "w", encoding="utf-8").write(html)
    if os.environ.get("SCENE_ONLY"):  # quick design preview: write the scene, no video (frames via a screenshot tool)
        print(f"  scene written: {scene}", flush=True)
        return
    pid = os.path.basename(wd).replace("reel_", "")
    try:
        tl["sfx"] = sfx_times({"beats": json.loads(reel)["beats"]}, tl)
        tl["live_sfx"] = live_sfx(tl, r["beats"], r["post"].get("part") or 0)
    except (ValueError, KeyError):
        pass
    frame = os.path.join(wd, "frame.jpg")
    asyncio.run(capture(scene, os.path.join(wd, "silent.mp4"), frame, tl["duration"]))
    if os.path.exists(frame):
        os.remove(frame)
    mix(wd, tl, os.path.join(wd, "silent.mp4"), os.path.join(wd, f"{pid}.mp4"))
    print(f"  re-rendered: {os.path.join(wd, pid + '.mp4')}", flush=True)


if __name__ == "__main__":
    from generate import load_env
    load_env()
    if sys.argv[1:2] == ["--thumb"]:
        post = json.load(open(sys.argv[2], encoding="utf-8"))
        asyncio.run(render_thumb(thumb_data(post, sys.argv[4] if len(sys.argv) > 4 else None), sys.argv[3]))
        sys.exit()
    if sys.argv[1:2] == ["--rerender"]:
        for wd in sys.argv[2:]:
            rerender(os.path.abspath(wd))
    else:
        for path in sys.argv[1:]:
            make_reel(json.load(open(path, encoding="utf-8")), os.path.join(GEN, "out"))

"""Voice Quick Reels (user 2026-12-29): a Hinglish voice like the other reels, the same Quick design, interview questions only.
Everything is hand-written in voice_bank.json (no AI text); the live engine (quick_reel.py) computes every table state.
  python voice_quick.py --check             no AI: every entry (query, words, timing)
  python voice_quick.py --draw "Topic"      no AI: guessed voice times -> out/vq_<topic>/sheet.jpg (LOOK at it)
  python voice_quick.py "Topic" [n]         the real one (Gemini voice, Whisper word times, video)
Entry: topic, title, ask, tables, lines, trick, comment (question in the caption), emoji, stick [[emoji, sentence, word]],
say [{"say", "line"}]: line = null (hook) | the query line it belongs to | "ans" (answer card, 6+ words; it comes on the 3rd word).
Tone since 2026-12-31 (user): desi Gen Z, a joke tied to the table, every ending different.
Extras of a sentence: "marks" = one word per RESULT row for the ✓ / ✗ (word#2 = its second time), "type_at" = the line is typed on this
word, "select" = the SELECT step runs on this word, "cut" = the last table change of the line runs on this word.
"deep": true = a famous question that needs a window function / subquery / ROLLUP / UNION (user 2026-12-30): longer lines, 4 result columns."""
import asyncio, datetime, json, os, re, shutil, subprocess, sys  # noqa: E401
HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.dirname(HERE)
sys.path[:0] = [HERE, GEN, os.path.join(GEN, "reel")]
import quick_reel as Q  # noqa: E402
BANK = os.path.join(HERE, "voice_bank.json")
A_DAY = 2          # 07:00 and 21:00; a third quick run of the day is only the spare one
QUIET = 2.1        # a longer silence between two sentences runs faster, at most FASTER times (user 2027-01-01)
FASTER = 1.8
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
norm = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())
today = lambda: datetime.datetime.now(IST).strftime("%Y-%m-%d")


def bank():
    with open(BANK, encoding="utf-8") as f:
        return json.load(f)


def open_topics(plans, failed):
    """Bank entries that are not made yet and did not fail twice. plans = the content JSONs of all quick reels."""
    done = {p.get("topic") for p in plans if p.get("voice")}
    return [e for e in bank() if e["topic"] not in done and failed.get(e["topic"], 0) < 2]


def words_of(e):
    return [s["say"].split() for s in e["say"]]


def at(words, times, ref):
    """Time of "word" or "word#2" inside one sentence."""
    w, _, k = ref.partition("#")
    hits = [t for t, x in zip(times, words) if norm(x) == norm(w)]
    if len(hits) < int(k or 1):
        raise ValueError(f'the word "{ref}" is not in "{" ".join(words)}"')
    return hits[int(k or 1) - 1]


def caption(e):
    hook = e["say"][0]["say"]
    return "\n".join([f"{e['topic']} | SQL Interview Question", f"{hook} {e['emoji']}", "", f"✅ Sawaal: {e['ask']}", f"🧠 {e['trick']}", "",
                      f"💬 Comment karo: {e['comment']}", "📌 Save karo · Follow karo @the30secdev", "",
                      "#sql #sqlinterview #dataanalyst #learnsql #dataanalytics"])


def plan_of(e, n):
    return {"qid": f"QUK{n:03d}", "n": n, "topic": e["topic"], "title": e["title"], "sub": "", "ask": e["ask"], "question": e["ask"], "level": "Medium" if e.get("deep") else "Easy",
            "tables": e["tables"], "lines": e["lines"], "notes": ["-"] * len(e["lines"]), "trick": e["trick"], "caption": caption(e),
            "say": [s["say"] for s in e["say"]], "voice": True, "made": today()}


def in_table_order(plan, s):
    """DuckDB gives rows without an ORDER BY in any order: always the order of the table, so the picture and the voice agree."""
    src = [[Q.show(v) for v in r] for r in plan["tables"][s["base"]]["rows"]]
    cur, order_by = [], any(Q.kind(l) == "ORDER BY" for l in plan["lines"])
    for e in s["events"]:
        d = e["do"]
        if d in ("r_init", "r_reshape", "r_collapse"):
            if d == "r_collapse":
                first = {}
                for i, r in enumerate(cur):
                    first.setdefault(e["groups"].get(r["id"]), i)
                key = lambda r: first.get(r["g"], 99)
            elif all(str(r["id"]).startswith("k") for r in e["rows"]):
                key = lambda r: [int(x) if x != "n" else 99 for x in r["id"][1:].split("_")]
            else:
                at = {r["id"]: next((i for i, x in enumerate(src) if r["v"][0] in x), 99 if r["id"] == "total" else None) for r in e["rows"]}
                key = lambda r: 0 if None in at.values() else at[r["id"]]  # a computed first column (full name): leave the order
            e["rows"].sort(key=key)
            cur = list(e["rows"])
        elif d == "r_filter":
            e["marks"] = [r["id"] in e["gone"] for r in cur]
            cur = [r for r in cur if r["id"] not in e["gone"]]
        elif d == "r_cols":
            cur = [{"id": e["remap"][r["id"]], "v": [r["v"][q] for q in e["order"]]} for r in cur]
        elif d == "r_sort":
            cur = [next(r for r in cur if r["id"] == o) for o in e["order"]]
        elif d == "r_limit":
            cur = [r for r in cur if r["id"] in e["keep"]]
        elif d == "chip":
            seen = [r["v"] for r in cur]
            if sorted(seen) != sorted(e["rows"]) or order_by and seen != e["rows"]:
                raise ValueError(f"the RESULT on screen {seen} is not the answer {e['rows']}")
            e["rows"] = seen


def answer_of(plan, sql):
    cols, rows = Q.run(Q.load_db(plan), [sql])
    return cols, [[Q.show(v) for v in r] for r in rows]


def events_of(e, plan):
    """The live engine's spec; UNION and ROLLUP are put together from it here."""
    lines = plan["lines"]
    if any(re.fullmatch(r"UNION( ALL)?", x.strip(), re.I) for x in lines):
        return union_events(plan)
    if not e.get("deep"):
        db = Q.check_plan(plan)
        Q.check_simple(plan)
        return Q.build_events(plan, db, countdown=False)
    old = Q.LINE_MAX, Q.MAX_RES_COLS
    Q.LINE_MAX, Q.MAX_RES_COLS = 110, 4
    try:
        db = Q.check_plan(plan)
        if len(lines) > Q.SIMPLE_LINES or len(plan["tables"]) > Q.SIMPLE_TABLES:
            raise ValueError("too many lines or tables")
        up = [re.sub(r"\bROLLUP\s*\((.+)\)", r"\1", x, flags=re.I) if Q.kind(x) == "GROUP BY" else x for x in lines]
        s = Q.build_events({**plan, "lines": up}, db, countdown=False)
    finally:
        Q.LINE_MAX, Q.MAX_RES_COLS = old
    if up != lines:                     # ROLLUP = the groups, then one more row with the total
        full = answer_of(plan, "\n".join(lines))[1]
        ev = s["events"]
        c = next(x for x in ev if x["do"] == "r_collapse")
        chip = next(x for x in ev if x["do"] == "chip")
        more = [r for r in full if r not in [x["v"] for x in c["rows"]]]
        if len(more) != 1 or len(full) != len(c["rows"]) + 1:
            raise ValueError(f"ROLLUP: {full}")
        ev.append({"do": "r_reshape", "t": round(c["t"] + 1.5 * Q.K, 2), "cols": c["cols"], "rows": [dict(x) for x in c["rows"]] + [{"id": "total", "v": more[0]}]})
        chip["rows"], chip["t"] = full, max(chip["t"], c["t"] + 4)
        ev.sort(key=lambda x: x["t"])
        s["lines"] = lines
        s["d_line"] = [min(2.6, len(x) * Q.CHAR) for x in lines]
    return s


def union_events(plan):
    """SELECT col FROM a / UNION [ALL] / SELECT col FROM b."""
    lines, tabs = plan["lines"], plan["tables"]
    m = [re.fullmatch(r"SELECT (\w+) FROM (\w+)", x) for x in (lines[0], lines[-1])]
    if len(lines) != 3 or not all(m) or [x.group(2) for x in m] != [t["name"] for t in tabs]:
        raise ValueError("UNION: SELECT col FROM a / UNION / SELECT col FROM b, tables in that order")
    cols, final = answer_of(plan, "\n".join(lines))
    sets = [[{"id": f"u{k}_{i}", "v": v} for i, v in enumerate(answer_of(plan, lines[0 if k == 0 else 2])[1])] for k in (0, 1)]
    every, had, gone = sets[0] + sets[1], [], []
    for r in every:
        gone += [r["id"]] if r["v"] in had else []
        had.append(r["v"])
    if lines[1].strip().upper() == "UNION ALL":
        gone = []
    left = [r["v"] for r in every if r["id"] not in gone]
    if sorted(left) != sorted(final) or not 1 <= len(final) <= Q.MAX_RES_ROWS:
        raise ValueError(f"UNION: {left} is not {final}")
    d = [min(2.6, len(x) * Q.CHAR) for x in lines]
    t = [2.1, 2.1 + d[0] + 2, 2.1 + d[0] + d[1] + 3]
    a, b = t[0] + d[0] + .25, t[2] + d[2] + .25
    ev = [{"t": a, "do": "step", "name": "SELECT"}, {"t": a, "do": "focus", "table": 0}, {"t": a + .15, "do": "r_init", "cols": cols, "rows": sets[0]},
          {"t": t[1] + d[1] + .1, "do": "step", "name": "UNION"}, {"t": b, "do": "focus", "table": 1}, {"t": b + .15, "do": "r_reshape", "cols": cols, "rows": every}]
    if gone:
        ev.append({"t": b + 2.4, "do": "r_filter", "gone": gone, "marks": [r["id"] in gone for r in every]})
    ev.append({"t": b + 6, "do": "chip", "text": f"{len(final)} rows", "cols": cols, "rows": left})
    return {"order": [0, 1], "lines": lines, "t_line": t, "d_line": d, "intro": 1.6, "k": Q.K, "steps": ["SELECT", "UNION"], "notes": ["-"] * 3, "base": 0, "level": plan["level"],
            "lc": None, "aliases": {}, "wrap": 40, "dense": 7, "question": plan["ask"], "q0": Q.Q0, "qchar": Q.QCHAR, "events": ev, "dur": b + 10, "loop": Q.LOOP,
            "title": plan["title"], "sub": "", "n": plan["n"], "trick": plan["trick"], "union": True,
            "tables": [{"name": x["name"], "cols": x["columns"], "rows": [[Q.show(v) for v in r] for r in x["rows"]]} for x in tabs]}


def seen(x):
    """Second at which the picture of this change is done and was looked at for a moment (times as in quick.html)."""
    d, k, rows = x["do"], Q.K, len(x.get("rows") or [])
    long = {"r_init": .6 + .12 * rows, "r_reshape": .8 + .12 * rows, "r_collapse": 1.3 + .12 * rows, "r_group": 1.3, "r_sort": .95, "r_limit": 1.8,
            "links": 1.6, "r_cols": 1.2 if x.get("drop") else 0,
            "r_filter": (x["mo"][-1] / k + .7 if x.get("mo") else len(x.get("marks", [])) * .22 + .5) + (len(x.get("gone", [])) * .15 + 1.7 if x.get("gone") else 0)}
    return x["t"] + long[d] * k + (.45 if long[d] else 0) if d in long else 0


def timeline(e, plan, lens, times):
    """The live engine's events, moved to the voice. -> (spec for quick.html, start of every sentence, pauses)."""
    s = events_of(e, plan)
    if not s.get("union"):
        in_table_order(plan, s)
    ev, old, typed, n, says, W = s["events"], s["t_line"], s["d_line"], len(s["lines"]), e["say"], words_of(e)
    chip = next(x for x in ev if x["do"] == "chip")
    blocks = [[] for _ in range(n)]
    for x in ev:
        if x is not chip:
            blocks[max(k for k in range(n) if old[k] <= x["t"] + .01)].append(x)
    start, T = [.15], [0.0] * n
    said = start[0] + lens[0]         # the end of the last sentence
    T[0] = said + .25
    ready = 0.0                       # the picture of the line before has been seen
    for i in range(n):
        mine = [k for k, x in enumerate(says) if x["line"] == i]
        shown = old[i]
        if i == 0:
            t = T[0]
            go = t + .1
        else:
            t = max(ready, said - min(1.5, .6 * typed[i])) if mine else ready     # a long line starts to be typed a little before its sentence
            go = max(ready - .4, said + .25)
            if mine and says[mine[0]].get("type_at"):
                go = max(said + .25, ready - .2)
                t = max(go + at(W[mine[0]], times[mine[0]], says[mine[0]]["type_at"]), ready)
        T[i] = t
        shift = t - shown
        for x in blocks[i]:
            x["t"] += shift
        cue = 0
        # the SELECT step waits for what is before it
        sel = next((v["t"] for v in blocks[i] if v["do"] == "hl_select"), None)
        if sel is None:
            sel = next((v["t"] for v in blocks[i] if v["do"] == "step" and v["name"] == "SELECT" and i == n - 1), None)
        part = [v for v in blocks[i] if sel is not None and v["t"] >= sel - .01]     # chosen before a ✓ / ✗ is moved to its word
        for k in mine:
            start.append(go)
            said = go + lens[k]
            x = says[k]
            if x.get("marks"):        # every ✓ / ✗ on its spoken word
                f = next(v for v in blocks[i] if v["do"] == "r_filter")
                m = [at(W[k], times[k], r) + go for r in x["marks"]]
                m = [v + .18 * x["marks"][:j].count(x["marks"][j]) for j, v in enumerate(m)]   # one word for two rows
                if len(m) != len(f["marks"]):
                    raise ValueError(f"{len(m)} words for {len(f['marks'])} rows")
                f["t"] = max(t + typed[i] + .2, m[0] - .05)
                f["mo"] = [round(max(v, f["t"]) - f["t"], 2) for v in m]
            if "cut" in x:
                f = [v for v in blocks[i] if v["do"] in ("r_filter", "r_reshape", "r_sort")][-1]
                f["t"] = max(f["t"], go + at(W[k], times[k], x["cut"]) - .4)
            if "select" in x:
                cue = go + at(W[k], times[k], x["select"]) - .35
            go = said + .25
        if sel is not None:
            move = max([seen(v) - (.9 if v["do"] == "r_filter" else .3) for v in blocks[i] if not any(v is q for q in part)] + [cue]) - sel
            for v in part:
                v["t"] += move
        ready = max([seen(v) for v in blocks[i]] + [t + typed[i] + .3])
    ans = len(says) - 1
    go = max(said + .3, ready - times[ans][2] + .3)     # the answer card comes on the 3rd word
    start.append(go)
    chip["t"] = go + times[ans][2] - .1
    end = go + lens[ans] + .5 + Q.LOOP
    for x in ev:
        x["t"] = round(x["t"], 2)
    s.update(events=sorted(ev, key=lambda x: x["t"]), t_line=[round(t, 2) for t in T], intro=round(T[0] - .5, 2), dur=round(end, 2))
    s["say"] = [{"from": round(a, 2), "to": round(a + d, 2), "ws": [[round(a + t, 2), w] for t, w in zip(ts, ws)]}
                for a, d, ts, ws in zip(start, lens, times, W)]
    s["stick"] = [[m, round(start[k] + at(W[k], times[k], w), 2)] for m, k, w in e["stick"]]
    s["topic"], s["emoji"], s["level"] = e["topic"], e["emoji"], plan["level"]
    s["efs"], s["lh"], s["segs"] = code_rows(s["lines"])
    s["warp"] = quiet(s["dur"], start, lens)
    return s, start, [round(out(s, b) - out(s, a + d), 1) for a, d, b in zip(start, lens, start[1:])]


def quiet(dur, start, lens):
    """[[from, to, speed]]: the silent pauses that are too long run faster, everything else stays at 1."""
    w, at0 = [], 0.0
    for a, d, b in zip(start, lens, start[1:]):
        a, b = a + d + .1, b - .1          # never touch the voice itself
        k = min(FASTER, (b - a) / (QUIET - .2)) if b - a > QUIET - .2 else 1
        if k > 1.05:
            w += [[round(at0, 3), round(a, 3), 1], [round(a, 3), round(b, 3), round(k, 4)]]
            at0 = round(b, 3)
    return w + [[round(at0, 3), dur, 1]]


def out(s, t):
    """Time in the spec -> time in the finished video."""
    o = 0.0
    for a, b, k in s["warp"]:
        if t <= b:
            return o + (t - a) / k
        o += (b - a) / k
    return o


def code_rows(lines):
    """The code as big as it fits: (font px, line height, rows of every line). A long line breaks before ON / AND / OVER ..., not anywhere."""
    for px, lh, most in ((46, 68, 5), (42, 62, 6), (38, 56, 7), (34, 50, 99)):
        segs = [split(x, int(880 / (px * .6))) for x in lines]
        if sum(map(len, segs)) <= most:
            break
    return px, lh, segs


def split(line, w):
    got, rest = [], line
    while len(rest) + (2 if got else 0) > w:
        room = w - (2 if got else 0)
        ends = [m.start() for m in re.finditer(" ", rest[:room + 1]) if rest[:m.start()].count("'") % 2 == 0 and m.start() > 0]
        if not ends:
            raise ValueError(f"no place to break: {rest}")
        far = [p for p in ends if p >= room * .25]
        depth = lambda p: rest[:p].count("(") - rest[:p].count(")")
        kw = lambda p, words: re.match(rf" \(?({words})\b", rest[p:])
        tiers = ([p for p in far if p >= room * .4 and rest[p - 1] == "," and depth(p) == 0],                      # between two columns
                 [p for p in far if kw(p, "ON|AND|OR|OVER|FROM|WHERE|WHEN|ELSE|ORDER BY|PARTITION BY|GROUP BY|ROWS|IN|NOT|AS|SELECT")],
                 [p for p in far if kw(p, "THEN")],
                 [p for p in far if not re.search(r"([-+/*=<>]|THEN|WHEN|AS|BY)$", rest[:p])], ends)
        p = next(x for x in tiers if x)[-1]
        got.append(rest[:p])
        rest = rest[p + 1:]
    got.append(rest)
    return [("  " if i else "") + x for i, x in enumerate(got)]


def check_entry(e):
    """Everything that can be checked without a voice -> list of problems."""
    er, says = [], e["say"]
    for x in says:
        s = x["say"]
        if re.search(r"\d|[^\x20-\x7e]|[*()_%=]", s):
            er.append("not speakable: " + s)
        if len(s.split()) > 17:
            er.append(f"{len(s.split())} words: {s}")
    order = [x["line"] for x in says[1:-1]]
    if says[0]["line"] is not None or says[-1]["line"] != "ans" or order != sorted(order) or order[0] != 0 or max(order) >= len(e["lines"]):
        er.append("order of the sentences")
    if len(says[-1]["say"].split()) < 6 or len(e["topic"]) > 24:
        er.append("last sentence or topic")
    try:
        s, _, gaps = timeline(e, plan_of(e, 1), *guess(e))
        d = out(s, s["dur"])
        if d > 45 or max(gaps) > 4:
            er.append(f"{d:.1f} s, pauses {gaps}")
    except Exception as x:  # noqa: BLE001
        return er + [f"{type(x).__name__}: {x}"], None, None
    return er, s, gaps


def guess(e):
    lens, times = [], []
    for ws in words_of(e):
        t, o = 0, []
        for x in ws:
            o.append(round(t, 3))
            t += .13 + .045 * len(x) + (.25 if x[-1] in ".?!," else 0)
        lens.append(round(t, 2))
        times.append(o)
    return lens, times


def voice(e, wd):
    """One Gemini recording, every sentence checked (type_reel.py), a repeat = recorded again. -> (lens, word times, voice name)."""
    import type_reel as T
    say = [re.sub(r"\bIT\b", "I.T.", x["say"]) for x in e["say"]]          # else it is read as the word "it"
    spec = {"hook": {"say": say[0]}, "task": {"say": [say[1]]}, "queries": [{"say": [[x]]} for x in say[2:-1]], "recap": {"say": say[-1]}}
    sys.path.append(os.path.join(GEN, "..", "python_series", "make"))
    from make import said_twice
    for _ in range(2):
        got = T.record(spec, wd)
        rep = said_twice(joined(wd, got[0]), say) if got[2] == "gemini" else ""
        if not rep:
            return (*got, spec)
        print(f"  said twice ({rep}): recording again", flush=True)
        os.remove(f"{wd}/voice/full.wav")
    raise RuntimeError("the voice says a piece twice")


def joined(wd, lens):
    out = f"{wd}/voice/joined.wav"
    n = len(lens)
    subprocess.run(["ffmpeg", "-y", "-v", "error", *[a for i in range(n) for a in ("-i", f"{wd}/voice/beat_{i}.mp3")], "-filter_complex",
                    "".join(f"[{i}:a]" for i in range(n)) + f"concat=n={n}:v=0:a=1[a]", "-map", "[a]", "-ar", "44100", "-ac", "1", out], check=True)
    return out


def page(s, wd):
    read = lambda f: open(os.path.join(HERE, f), encoding="utf-8").read()
    h = read("quick.html")
    if "</body></html>" not in h:
        raise RuntimeError("quick.html has no end tag")
    for a, b in (("--head:'Space Grotesk',", "--head:'Bricolage Grotesque',"), ("--mono:'DM Mono',", "--mono:'JetBrains Mono',")):
        if a not in h:
            raise RuntimeError("quick.html: font line changed")
        h = h.replace(a, b)
    h = h.replace("<style>", "<style>" + read("fonts/fonts.css"), 1)
    h = h.replace("</body></html>", read("voice_layer.html") + read("voice_look.html"))
    # the scripts measure the text: they run only when the fonts are there (a font that does not come = the system font, never a stop)
    h = h.replace("<script>", '<script type="x">') + """<script>(async () => {
await Promise.all(['800 50px "Bricolage Grotesque"', '500 30px Inter', '700 30px Inter', '500 30px "JetBrains Mono"', '700 30px "JetBrains Mono"'].map(f => document.fonts.load(f).catch(() => 0)));
document.querySelectorAll('script[type=x]').forEach(o => { const s = document.createElement('script'); s.textContent = o.textContent; document.body.append(s); }); })();</script></body></html>"""
    shutil.copy(os.path.join(GEN, "reel", "gsap.min.js"), wd)
    shutil.copytree(os.path.join(HERE, "fonts"), f"{wd}/fonts", dirs_exist_ok=True)
    h = h.replace("__SPEC__", json.dumps(s, ensure_ascii=False).replace("</", "<\\/"))
    open(f"{wd}/quick.html", "w", encoding="utf-8").write(h)
    return f"{wd}/quick.html"


def make(e, n, out_root):
    """-> (video, plan) like quick_reel.make_quick. Raises when the finished video does not say the script."""
    import type_reel as T
    plan = plan_of(e, n)
    wd = os.path.abspath(os.path.join(out_root, f"quick_{plan['qid']}"))
    os.makedirs(wd, exist_ok=True)
    lens, times, name, spec = voice(e, wd)
    s, start, gaps = timeline(e, plan, lens, times)
    dur = round(out(s, s["dur"]), 2)
    print(f"  {plan['qid']}: {dur} s, voice {name}, pauses {gaps}", flush=True)
    if not 15 <= dur <= 50 or max(gaps) > 6:
        raise RuntimeError(f"timing: {dur} s, pauses {gaps}")
    asyncio.run(Q.capture(page(s, wd), f"{wd}/silent.mp4", dur))
    Q.mix_sfx(sounds(s), dur, f"{wd}/sfx.wav")
    inp, fl, k = [], [], len(start)
    for i, t in enumerate(start):
        inp += ["-i", f"{wd}/voice/beat_{i}.mp3"]
        fl.append(f"[{i + 2}:a]adelay={int(out(s, t) * 1000)}:all=1[v{i}]")
    video = f"{wd}/{plan['qid']}.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"{wd}/silent.mp4", "-i", f"{wd}/sfx.wav", *inp, "-filter_complex", ";".join(fl) + ";" +
                    "".join(f"[v{i}]" for i in range(k)) + f"amix=inputs={k}:normalize=0:duration=longest,loudnorm=I=-15:TP=-1.5,aresample=44100[v];"
                    f"[1:a][v]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95,afade=t=out:st={dur - .4:.2f}:d=0.4[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ac", "2", video], check=True)
    T.check_final(spec, video)
    plan["voice_name"], plan["cover_at"] = name, 1.1
    jpg = f"{wd}/{plan['qid']}.jpg"
    try:
        import cover  # generator/reel, on the path since type_reel
        plan["cover_jpg"] = cover.quick_cover(plan, e["emoji"], jpg)
    except Exception as x:  # noqa: BLE001 - the new cover failed: the old design; that one too: the topic-card frame is used instead
        print(f"  new cover failed ({x})", flush=True)
        try:
            plan["cover_jpg"] = Q.quick_cover(plan, jpg)
        except Exception as x2:  # noqa: BLE001
            print(f"  quick cover failed ({x2})", flush=True)
    return video, plan


def sounds(s):
    chip = next(x["t"] for x in s["events"] if x["do"] == "chip")
    ev = Q.sound_events({**s, "question": ""}) + [(.3, "bubble-1", .45), (s["intro"] + .2, "cartoon-pop-up-appearance", .5), (chip, "party-popper-pop-with-air-rush", .8)]
    return sorted((round(out(s, t), 3), x, g * .55) for t, x, g in ev)


async def shots(html, ts, wd):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg, er = await b.new_page(viewport={"width": 1080, "height": 1920}), []
        pg.on("pageerror", lambda x: er.append(str(x)))
        await pg.goto("file://" + html)
        await pg.evaluate("document.fonts.ready.then(() => true)")
        await pg.wait_for_function("window.ready === true")
        await pg.wait_for_timeout(300)
        for i, t in enumerate(ts):
            await pg.evaluate(f"window.renderFrame({t})")
            await pg.screenshot(path=f"{wd}/s_{i:02d}.jpg", type="jpeg", quality=80)
        await b.close()
    if er:
        raise RuntimeError(er[0])


def draw(e, n=1):
    wd = os.path.join(GEN, "out", "vq_" + re.sub(r"\W+", "_", e["topic"]))
    os.makedirs(wd, exist_ok=True)
    s, _, gaps = timeline(e, plan_of(e, n), *guess(e))
    asyncio.run(shots(page(s, wd), [round(.3 + i * (out(s, s["dur"]) - .4) / 23, 2) for i in range(24)], wd))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", wd + "/s_%02d.jpg", "-vf", "scale=300:-1,tile=8x3", "-frames:v", "1", wd + "/sheet.jpg"], check=True)
    print(e["topic"], round(out(s, s["dur"]), 1), "s, pauses", gaps, wd + "/sheet.jpg")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--check"]:
        bad = 0
        for i, e in enumerate(bank(), 1):
            er, s, gaps = check_entry(e)
            bad += bool(er)
            print(i, e["topic"], *([f"~{out(s, s['dur']):.1f} s", "pauses", gaps] if s else []), "OK" if not er else "\n   " + "\n   ".join(er))
        sys.exit(1 if bad else 0)
    e = next(x for x in bank() if x["topic"].lower() == args[-1 if args[0] == "--draw" else 0].lower())
    if args[0] == "--draw":
        draw(e)
    else:
        from generate import load_env
        load_env()
        print(make(e, int(args[1]) if len(args) > 1 else 0, os.path.join(GEN, "out"))[0])

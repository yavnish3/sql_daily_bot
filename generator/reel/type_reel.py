"""New main-reel types (user 2026-12-25): wrong query first, result first, junior vs senior.
Questions, queries and the voice script are hand-written in generator/type_bank.json; no AI writes anything here.
This file records the voice (Gemini, one request), finds the time of every spoken word (Groq Whisper), puts every
query line and table change on its word, renders, and checks the finished video's voice against the script.

    python type_reel.py --check                 # every entry: words, queries, results (no AI, no internet)
    python type_reel.py --preview TYP004        # contact sheet out/type_TYP004/sheet.jpg with a guessed voice timing (no AI)
    python type_reel.py TYP004                  # the real reel

Cues of a spoken sentence ("word#2" = the 2nd time that word is said):
    "line 0 @word"              line 0 of the query starts typing
    "run FROM @word"            the table change of a clause: FROM JOIN WHERE GROUP SELECT ORDER LIMIT
    "run WHERE @a,b,c"          WHERE (HAVING): one word per row (group), its tick / cross; GROUP: one word per group, in table order
    "note bad @word: text"      a card under the query (bad / ok / gold); "+rows" after the tone also ticks the result rows
    "mark bad 3 @word"          lights row 3 of the first table ("mark bad 0,2 @word" = both rows)
    "flash @word"               lights the first table
    "reveal @a,b,c: CASE ... | header"   an extra column, one value per row
"""
import asyncio
import base64
import copy
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.dirname(HERE)
sys.path[:0] = [HERE, GEN, os.path.join(GEN, "quick")]
import cover  # noqa: E402
import make_reel as M  # noqa: E402
import moving_id  # noqa: E402
import quick_reel as Q  # noqa: E402

BANK = os.path.join(GEN, "type_bank.json")
LEAD = .35      # the live page runs this much ahead of the reel clock
FORMATS = {"wrong_first": "WRONG FIRST", "result_first": "RESULT FIRST", "junior_senior": "JUNIOR SENIOR"}
CSS = (".kl.s3{color:#5CFFB0!important}.kl{font-size:88px!important}.who span{white-space:nowrap;font-size:42px}.who i{white-space:nowrap}"
       ".who b{white-space:nowrap;width:330px;font-size:48px}</style></head>")
M.LIVE_K, Q.CHAR = .95, .055

norm = lambda w: re.sub(r"[^a-z0-9_]", "", str(w).lower())


def bank():
    return json.load(open(BANK, encoding="utf-8"))


# ---------------------------------------------------------------- voice: word times

DEV = {"क": "k", "ख": "k", "ग": "g", "घ": "g", "ङ": "n", "च": "C", "छ": "C", "ज": "j", "झ": "j", "ञ": "n", "ट": "t", "ठ": "t",
       "ड": "d", "ढ": "d", "ण": "n", "त": "t", "थ": "t", "द": "d", "ध": "d", "न": "n", "प": "p", "फ": "p", "ब": "b", "भ": "b",
       "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "s", "ष": "s", "स": "s", "ह": "h", "ं": "n", "ँ": "n", "ॉ": ""}
NUMS = {"0": "zero", "1": "ek", "2": "do", "3": "teen", "4": "chaar", "5": "paanch", "6": "chhe", "7": "saat", "8": "aath",
        "9": "nau", "10": "das", "20": "bees", "30": "tees", "40": "chaalis", "50": "pachaas", "60": "saath", "80": "assi",
        "100": "sau", "200": "dosau", "1000": "hazaar"}


def sound_key(w):
    """Consonant skeleton of a word, the same for Roman Hinglish and Devanagari (query = kvr = क्वेरी)."""
    w = str(w).lower().strip()
    w = NUMS.get(re.sub(r"\D", "", w), w) if re.search(r"\d", w) else w
    if re.search(r"[\u0900-\u097f]", w):
        return "".join(DEV.get(c, "") for c in w) or "a"
    w = re.sub(r"[^a-z]", "", w)
    for a, b in (("chh", "C"), ("ch", "C"), ("ck", "k"), ("sh", "s"), ("ph", "p"), ("th", "t"), ("dh", "d"), ("kh", "k"), ("gh", "g"),
                 ("bh", "b"), ("jh", "j"), ("qu", "kv"), ("ce", "se"), ("ci", "si"), ("cy", "si"), ("x", "ks"), ("c", "k"),
                 ("q", "k"), ("z", "j"), ("w", "v"), ("f", "p")):
        w = w.replace(a, b)
    w = re.sub(r"(.)\1", r"\1", w)
    return re.sub(r"[aeiou]", "", w) or "a"


def alike(a, b):
    if b in COUNT[:11] and re.sub(r"\W", "", str(a).lower()) == "zero one two three four five six seven eight nine ten".split()[COUNT.index(b)]:
        return 1    # the script says "three", Whisper wrote 3
    a, b = sound_key(a), sound_key(b)
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return 1 - d[-1] / max(len(a), len(b))


def align(script, heard):
    """Best in-order match of the script words to the heard words -> {script index: heard index}."""
    n, m = len(script), len(heard)
    S = [[0.0] * (m + 1) for _ in range(n + 1)]
    sim = [[alike(a, h["w"]) for h in heard] for a in script]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            hit = S[i + 1][j + 1] + sim[i][j] * (1 + .15 * len(sound_key(script[i]))) if sim[i][j] >= .5 else 0
            S[i][j] = max(S[i + 1][j], S[i][j + 1], hit)
    out, i, j = {}, 0, 0
    while i < n and j < m:
        if S[i][j] == S[i + 1][j]:
            i += 1
        elif S[i][j] == S[i][j + 1]:
            j += 1
        else:
            out[i] = j
            i, j = i + 1, j + 1
    return out


COUNT = ("zero ek do teen chaar paanch chhe saat aath nau das gyarah barah terah chaudah pandrah solah satrah atharah unnees bees ikkees baais teis "
         "chaubees pachees chhabbees sattais atthais untees tees ikattees battees taintees chauntees paintees chhattees saintees adtees untaalees "
         "chaalis iktaalis bayaalis taintaalis chavaalis paintaalis chhiyaalis saintaalis adtaalis unchaas pachaas ikyaavan baavan tirpan chauvan "
         "pachpan chhappan sattavan atthavan unsath saath iksath baasath tirsath chausath painsath chhiyasath sadsath adsath unhattar sattar ikhattar "
         "bahattar tihattar chauhattar pachhattar chhihattar satahattar athahattar unaasi assi ikyaasi bayaasi tiraasi chauraasi pachaasi chhiyaasi "
         "sataasi athaasi navaasi nabbe ikyaanve baanve tiraanve chauraanve pachaanve chhiyaanve sattaanve atthaanve ninyaanve").split()


def in_words(n):
    """1300 -> terah sau, 70000 -> sattar hazaar, 2025 -> do hazaar pachees (below 1 lakh)."""
    a, n = (n // 1000, n % 1000) if n >= 2000 or n // 100 == 10 else (0, n)
    return ([COUNT[a], "hazaar"] if a else []) + ([COUNT[n // 100], "sau"] if n >= 100 else []) + ([COUNT[n % 100]] if n % 100 or not (a or n) else [])


def spoken(words):
    """Whisper writes numbers in digits (5.5 = paanch point paanch, 1,300 = terah sau): one written word -> the spoken ones, the time shared between them."""
    out = []
    for w in words:
        m = re.fullmatch(r"\W*(\d{1,2},\d{3}|\d{1,5})(?:[.'’](\d+))?\W*", w["w"])
        say = in_words(int(m[1].replace(",", ""))) + (["point", str(int(m[2]))] if m[2] else []) if m else []
        step = (w["e"] - w["t"]) / max(1, len(say))
        out += [{"w": x, "t": round(w["t"] + k * step, 3), "e": round(w["t"] + (k + 1) * step, 3)} for k, x in enumerate(say)] or [w]
    return out


def whisper(wav, model="whisper-large-v3"):
    """Every spoken word with its time. Short overlapping windows: on a long file Whisper sometimes skips 10 s."""
    import requests
    total, win, hop = M.duration(wav), 12.0, 10.0
    starts = [k * hop for k in range(int(max(0, total - 2) // hop) + 1)]

    def one(s, win=win):
        clip = f"{wav}.{s:.2f}.mp3"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(s), "-t", str(win), "-i", wav, "-vn", "-ac", "1",
                        "-ar", "16000", clip], check=True)
        try:
            for mdl in (model, "whisper-large-v3-turbo", model):
                r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=90,
                                  headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
                                  files={"file": ("a.mp3", open(clip, "rb"))},
                                  data={"model": mdl, "language": "hi", "response_format": "verbose_json",
                                        "timestamp_granularities[]": "word"})
                if r.ok:
                    return [{"w": w["word"].strip(), "t": round(s + w["start"], 3), "e": round(s + w["end"], 3)}
                            for w in r.json().get("words") or []]
            raise RuntimeError(f"Whisper did not answer ({r.status_code})")
        finally:
            os.remove(clip)
    with ThreadPoolExecutor(3) as ex:
        parts = list(ex.map(one, starts))
    out = []
    for k, ws in enumerate(parts):  # the middle of an overlap decides which window a word comes from
        lo = 0 if k == 0 else starts[k] + (win - hop) / 2
        hi = 1e9 if k == len(parts) - 1 else starts[k + 1] + (win - hop) / 2
        out += [w for w in ws if lo <= w["t"] < hi]
    out.sort(key=lambda w: w["t"])
    marks = [0.0] + [w["t"] for w in out] + [total]
    for a, b in zip(marks, marks[1:]):  # a hole: Whisper skipped it (music, a cut word) -> listen to that part alone
        for s in ([a + k * 6 for k in range(int((b - a) // 6) + 1)] if b - a > 2.2 and total - a > 1.5 else []):
            lo, hi = max(a + .3, s), min(b - .15, s + 6)
            out += [w for w in one(max(0, s - 1), 8.0) if lo <= w["t"] < hi]
    return spoken(sorted(out, key=lambda w: w["t"]))


def silences(wav, d=.1):
    err = subprocess.run(["ffmpeg", "-i", wav, "-af", f"silencedetect=noise=-38dB:d={d}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    a = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    b = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(a, b + [M.duration(wav)] * (len(a) - len(b))))


def score(words, hit):
    w = [len(sound_key(x)) + 1 for x in words]
    return sum(k for i, k in enumerate(w) if i in hit) / sum(w)


def cut_voice(full, says, wd):
    """full.wav -> one wav per sentence + word times. Returns (lens, times, scores per sentence)."""
    heard, quiet, total = whisper(full), silences(full), M.duration(full)
    flat = [(i, w) for i, s in enumerate(says) for w in s.split()]
    hit = align([w for _, w in flat], heard)
    t = {k: heard[j]["t"] for k, j in hit.items()}
    first = {i: next(k for k, (p, _) in enumerate(flat) if p == i) for i in range(len(says))}
    n = [len(s.split()) for s in says]
    scores = [score(s.split(), {k - first[i] for k in hit if first[i] <= k < first[i] + n[i]}) for i, s in enumerate(says)]
    ends = {k: heard[j]["e"] for k, j in hit.items()}
    # a pause sits before each sentence: Whisper often starts the first word inside that pause -> move it to its end
    bounds, last = [max(0.0, quiet[0][1] - .06) if quiet and quiet[0][0] <= .05 else 0.0], 0.0
    for i in range(1, len(says)):
        f = first[i]
        a = max([t[k] for k in t if first[i - 1] <= k < f] or [last])
        b = min([t[k] for k in t if f + 1 <= k < f + max(2, n[i])] or [total])
        guess = t.get(f, (a + b) / 2)
        near = [(abs(max(s - guess, guess - e, 0)) - .8 * min(e - s, .8), s, e) for s, e in quiet if s > a and e < b + .05]
        if not near:
            return None
        _, s, e = min(near)
        bounds.append(e - .06)
        t[f] = e
        last = e
    lens, times = [], []
    for i, s in enumerate(says):
        a, z = bounds[i], bounds[i + 1] - .02 if i + 1 < len(says) else total
        for s0, e0 in quiet:  # drop the pause at the end of the piece
            if s0 > a + .3 and abs(e0 - .06 - z - .02) < .1 or (i == len(says) - 1 and e0 >= total - .05 and s0 > a + .3):
                z = s0 + .1
        ws, ts = s.split(), {}
        for k in range(n[i]):
            if first[i] + k in t:
                ts[k] = min(max(t[first[i] + k], a), z - .05)
        ts.setdefault(0, a + .06)
        for k in range(1, n[i]):  # after a comma / full stop there is a pause too
            if k in ts and re.search(r"[,.:?!]$", ws[k - 1]):
                q = [e0 for s0, e0 in quiet if s0 - .1 <= ts[k] < e0 and e0 < z]
                if q:
                    ts[k] = q[0]
        keys = sorted(ts)
        for x, y in zip(keys, keys[1:]):
            ts[y] = max(ts[y], ts[x] + .06 * (y - x))
        out = []
        for k in range(n[i]):  # words Whisper did not write: spread between their neighbours
            lo = max(x for x in keys if x <= k)
            nxt = [x for x in keys if x > k]
            hi, te = (nxt[0], ts[nxt[0]]) if nxt else (n[i], z)
            wt = [len(w) + 2 for w in ws[lo:hi]]
            out.append(round(ts[lo] + (te - ts[lo]) * sum(wt[:k - lo]) / sum(wt) - a, 3))
        save_piece(full, a, z, wd, i)
        lens.append(round(z - a, 3))
        times.append(out)
    return lens, times, scores


def save_piece(src, a, z, wd, i):
    d = z - a
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", src, "-ar", "44100", "-af",
                    f"afade=t=in:d=0.02,afade=t=out:st={max(0, d - .05):.3f}:d=0.05", f"{wd}/voice/beat_{i}.mp3"], check=True)


OK_SCORE = .62   # share of a sentence that Whisper must hear


def record(spec, wd):
    """Voice for every sentence -> (lens, word times, voice name). Gemini, checked sentence by sentence; Neerja as backup."""
    says, beats = zip(*[(s, b) for b, s in sentences(spec)])
    os.makedirs(f"{wd}/voice", exist_ok=True)
    os.environ["REEL_VOICE"] = "gemini"
    M.pick_voice()
    full = f"{wd}/voice/full.wav"
    try:
        for tags in (True, False):
            if not (tags and os.path.exists(full)):  # a saved recording is used again
                M.gemini_tts("\n\n".join(M.tagged({"id": b, "say": s}, tags=tags) for b, s in zip(beats, says)), full, trim=False)
            leak = M.leaked_tags(full, " ".join(says)) if tags else []
            got = None if leak else cut_voice(full, says, wd)
            if leak or not got:
                print(f"  voice not usable ({leak or 'could not cut it'}): recording again", flush=True)
                os.remove(full)
                continue
            lens, times, scores = got
            bad = [i for i, x in enumerate(scores) if x < OK_SCORE]
            print("  sentence match: " + " ".join(f"{x:.2f}" for x in scores), flush=True)
            if len(bad) > 3:
                print(f"  {len(bad)} sentences not as written: recording again", flush=True)
                os.remove(full)
                continue
            for i in bad:
                one = f"{wd}/voice/one_{i}.wav"
                print(f"  sentence {i} is not as written, recording it alone: {says[i]}", flush=True)
                M.gemini_tts(says[i], one, trim=False)
                r = cut_voice(one, [says[i]], f"{wd}/voice/one") if os.makedirs(f"{wd}/voice/one/voice", exist_ok=True) is None else None
                if not r or r[2][0] < OK_SCORE:
                    raise RuntimeError(f"sentence {i} is still wrong")
                shutil.copy(f"{wd}/voice/one/voice/beat_0.mp3", f"{wd}/voice/beat_{i}.mp3")
                lens[i], times[i] = r[0][0], r[1][0]
            return lens, times, "gemini"
        raise RuntimeError("no usable Gemini recording")
    except Exception as e:  # noqa: BLE001 - quota, Whisper down, wrong sentence: the backup voice gives exact word times
        print(f"  Gemini voice failed ({type(e).__name__}: {str(e)[:160]}): using the backup voice", flush=True)
    os.environ["REEL_VOICE"] = "neerja_expressive"
    M.pick_voice()
    lens, times = [], []
    for i, s in enumerate(says):
        mp3 = f"{wd}/voice/beat_{i}.mp3"
        ws = asyncio.run(M.tts_beat(s, mp3))
        cap, hit = s.split(), align(s.split(), ws)
        ts, d = {k: ws[j]["t"] for k, j in hit.items()}, ws[-1]["t"] + ws[-1]["d"] + .12
        guess = [w["t"] for w in M.spread_words(s, 0, d)]
        out = [round(ts.get(k, guess[k]), 3) for k in range(len(cap))]
        for k in range(1, len(out)):
            out[k] = max(out[k], out[k - 1])
        lens.append(round(min(d, M.duration(mp3)), 3))
        times.append(out)
    return lens, times, "neerja_expressive"


# ---------------------------------------------------------------- the reel

def sentences(spec):
    """[(beat id, sentence)] in spoken order."""
    out = [("hook", spec["hook"]["say"])] + [("b1", s) for s in spec["task"]["say"]]
    for i, q in enumerate(spec["queries"]):
        out += [(f"b{i + 2}", s[0]) for s in q["say"]]
    return out + [("recap", spec["recap"]["say"])]


def word_at(ws, ref):
    """Time of "word", "word#2" or "word+" (each + is .25 s later)."""
    late = ref.count("+") * .25
    w, _, k = ref.replace("+", "").partition("#")
    hits = [x["t"] for x in ws if norm(x["w"]) == norm(w)]
    if len(hits) < int(k or 1):
        raise ValueError(f'the word "{ref}" is not in the sentence "{" ".join(x["w"] for x in ws)}"')
    return hits[int(k or 1) - 1] + late


def live_visual(spec, q):
    code = " ".join(q["lines"])  # only the tables this query reads
    used = [t for t in spec["tables"] if re.search(rf"\b{t['name']}\b", code)]
    v = {"type": "query", "lines": [{"code": c, "at": "", "explain": ""} for c in q["lines"]], "tables": copy.deepcopy(used)}
    Q.MIN_RES_ROWS = 0 if q.get("wrong") else 1  # a wrong query may find nothing
    try:
        sp = M.live_spec(v, min_lines=2)
    finally:
        Q.MIN_RES_ROWS = 1
    if "phases" in sp:
        raise ValueError("no CTE in these reels")
    if sp["lines"] != q["lines"]:
        raise ValueError(f"the live table splits the lines like this, write them so: {sp['lines']}")
    seen = [[str(x) for x in r if str(x)[:1].isalpha()] for t in used for r in t["rows"]]

    def place(vals):  # the table row a RESULT row comes from ("Aarav Sharma" -> the row of Aarav), None = not clear
        at = [next((i for i, cells in enumerate(seen) if any(str(x) == c or str(x).startswith(c + " ") for c in cells)), None) for x in vals]
        at = [i for i in at if i is not None]
        nums = [float(x) if re.fullmatch(r"-?\d+(\.\d+)?", str(x)) else 0 for x in vals]  # same place: the smaller id first
        return (0 if re.search(r"\b(LEFT|CROSS) JOIN\b", code) else max(at), at, nums) if at else None  # these JOINs: the first table's order

    for e in sp["events"]:
        e["abs"] = True
        rows = e.get("rows") or []  # always in the table's own order (DuckDB's order changes from run to run)
        val = (lambda r: r["v"]) if e["do"] in ("r_collapse", "r_reshape") else (lambda r: r)
        if e["do"] in ("r_collapse", "r_reshape") or e["do"] == "chip" and "ORDER BY" not in code:
            if all(place(val(r)) for r in rows):
                rows.sort(key=lambda r: place(val(r)))
    sp.update(notes=[], steps=[], n0=0, ask=spec["ask"], file=q["file"], brk=q.get("brk") or [], only=q.get("only"),
              wrong=bool(q.get("wrong")))
    v["live"] = {"phases": [sp]}
    return v, sp


def result_of(sp):
    e = next(e for e in sp["events"] if e["do"] == "chip")
    return e["cols"], e["rows"]


def blocks(sp):
    """Clause name -> its table changes (times relative to the clause start)."""
    out, cur = {}, None
    having = any(e["do"] == "step" and e["name"] == "HAVING" for e in sp["events"])  # it checks the groups: they must be built first
    for e in sorted((e for e in sp["events"] if e["do"] != "hl_select"), key=lambda e: e["t"]):
        if e["do"] == "step":
            cur = e["name"]
            out.setdefault(cur, []).insert(0, e)
        elif e["do"] == "chip":
            out["chip"] = [e]
        elif e["do"] == "flash":
            continue
        else:
            name = "SELECT" if e["do"] == "r_collapse" and not having else cur
            out.setdefault(name, []).append(e)
    return out


CUE = re.compile(r"^(line|run|note|mark|flash|reveal)\b\s*([^@:]*?)\s*(?:@([^:]+?))?\s*(?::\s*(.+))?$", re.S)
CLAUSES = {"FROM": "FROM", "JOIN": "JOIN", "WHERE": "WHERE", "GROUP": "GROUP BY", "SELECT": "SELECT", "ORDER": "ORDER BY",
           "LIMIT": "LIMIT", "HAVING": "HAVING"}


class Clock:
    """Puts the sentences one after the other and every cue on its word."""

    def __init__(self, spec, lens, times):
        self.says, self.lens, self.times, self.i = [s for _, s in sentences(spec)], lens, times, 0
        self.pieces, self.log = [], []

    def words(self, at):
        return [{"w": w, "t": round(at + t, 3), "d": .2} for w, t in zip(self.says[self.i].split(), self.times[self.i])]

    def say(self, at):
        ws, end = self.words(at), at + self.lens[self.i]
        if self.pieces:
            p = self.pieces[-1]
            self.log.append(round(at - p["voice_start"] - self.lens[p["i"]], 1))
        self.pieces.append({"i": self.i, "voice_start": round(at, 3)})
        self.i += 1
        return ws, end


def live_beat(spec, q, clock, st):
    v, sp = live_visual(spec, q)
    B, D, K, n = blocks(sp), sp["d_line"], Q.K, len(sp["lines"])
    first = [r["id"] for r in next(e for e in sp["events"] if e["do"] == "r_init")["rows"]]
    T, ready, wall, end, extra, late = [None] * n, st + .3, [], st, [], []
    todo = [k for k in ("FROM", "JOIN", "WHERE", "GROUP BY", "HAVING", "SELECT", "ORDER BY", "LIMIT") if k in B]
    only = q.get("only")
    if only:  # the second query is there at once, only its new part is typed
        T = [st + .3 if i != only[0] else None for i in range(n)]
    cued = {CLAUSES[c.split()[1]] for s in q["say"] for c in s[1:] if c.startswith("run ")}
    put = lambda e, t: e.__setitem__("t", round(t + LEAD, 3))

    def run(name, t, marks=None):
        """Start one clause at t -> when its animation is done."""
        todo.remove(name)
        done, draw = t + 1.0, 0  # (a CROSS JOIN draws no links)
        for e in B[name]:
            d = e["do"]
            put(e, t + (.1 if d == "r_init" else 0))
            if d == "r_init":
                done = t + 1.0 + .12 * len(e["rows"])
            elif d == "links":
                draw = (len(e["pairs"]) * min(.38, 2.2 / max(1, len(e["pairs"]))) + .55 + .25 * len(e["unmatched"])) * K
            elif d == "r_reshape" and name == "JOIN":
                put(e, t + draw)
                done = t + draw + 1.3
            elif d == "r_filter":
                if marks:
                    if len(marks) != len(e["marks"]):
                        raise ValueError(f"{name}: {len(marks)} words for {len(e['marks'])} rows")
                    e["mo"] = [round(max(m, t) - t, 3) for m in marks]
                m = e["mo"][-1] if marks else len(e["marks"]) * .22 * K
                done = t + m + (.7 + .15 * len(e["gone"]) + 1.35 if e["gone"] else .5) * K
            elif d == "r_group":
                g = max(e["groups"].values()) + 1
                if marks:
                    order = []  # groups in table order
                    for r in first:
                        if r in e["groups"] and e["groups"][r] not in order:
                            order.append(e["groups"][r])
                    if len(marks) != g:
                        raise ValueError(f"GROUP: {len(marks)} words for {g} groups")
                    e["go"] = [0] * g
                    for k, m in zip(order, marks):
                        e["go"][k] = round(max(m, t) - t, 3)
                done = t + (max(e["go"]) if marks else .45 * g * K) + .6
            elif d == "r_collapse":
                t1 = done if name == "GROUP BY" else t  # with HAVING: right after the groups got their colours
                put(e, t1)
                done = t1 + 1.6
            elif d == "r_limit":
                done = t + 1.5
            elif d == "r_cols":  # the columns turn red, then leave (1.15 s): the scene waits for it
                done = t + (2 if e["drop"] else .1)
        if todo and todo[0] == "SELECT" and "SELECT" not in cued:  # nobody talks about it: right after the clause before it
            done = run("SELECT", done)
        return done

    if only and "FROM" not in cued:  # the rows are there while the voice explains the fix
        ready = run("FROM", st + .6)
    for s, *cues in q["say"]:
        at = max(end + .1, st)
        parsed = []
        for c in cues:
            m = CUE.match(c)
            if not m:
                raise ValueError(f"cue not understood: {c}")
            parsed.append((m[1], m[2], [x.strip() for x in (m[3] or "").split(",") if x.strip()], m[4] or ""))
        w0 = clock.words(0)
        lead = next(((k, r) for k, a, r, x in parsed if k in ("line", "run", "reveal")), None)
        if lead:  # the sentence waits until its first change can happen on its word
            at = max(at, ready - (word_at(w0, lead[1][0]) if lead[1] else 0))
        ws, end = clock.say(at)
        wall += ws
        for kind, arg, refs, text in parsed:
            when = [word_at(ws, r) for r in refs]
            t = when[0] if when else at
            if kind == "line":
                i = int(arg)
                T[i] = max(ready, t - .15)
                late.append((T[i] - t, f"{s} | line {i}"))
                ready = T[i] + D[i] + .05
            elif kind == "run":
                name = CLAUSES[arg]
                while todo and todo[0] != name:  # a clause without a cue runs on its own, just before
                    ready = run(todo[0], ready)
                t0 = max(ready, t)
                late.append((t0 - t, f"{s} | {arg}"))
                ready = run(name, t0, when if len(when) > 1 else None)
            elif kind == "reveal":
                expr, _, head = text.partition("|")
                while todo and todo[0] in ("FROM", "JOIN"):
                    ready = run(todo[0], ready)
                ri = next(e for e in sp["events"] if e["do"] == "r_init")
                db = Q.load_db(copy.deepcopy({"tables": spec["tables"]}))
                vals = [Q.show(r[0]) for r in db.execute(f"SELECT {expr} FROM {spec['tables'][0]['name']} ORDER BY rowid").fetchall()]
                ri["cols"] = ri["cols"] + [head.strip()]
                for r in ri["rows"]:
                    r["v"] = r["v"] + [vals[int(r["id"][1:])]]
                for c in (e for e in sp["events"] if e["do"] == "r_cols"):  # a helper the query does not select leaves with SELECT
                    c["drop"] = c["drop"] + [len(ri["cols"]) - 1]
                t0 = max(ready, when[0])
                extra.append({"do": "reveal", "abs": True, "col": len(ri["cols"]) - 1, "t": round(t0 + LEAD, 3),
                              "go": [round(max(x, t0) - t0, 3) for x in when]})
                ready = t0 + extra[-1]["go"][-1] + .5
            elif kind == "flash":
                extra.append({"do": "flash", "table": 0, "abs": True, "t": round(t + LEAD, 3)})
            elif kind == "note":
                tone, _, rows = arg.partition("+")
                tone = tone.strip()
                e = {"do": "verdict", "abs": True, "t": round(max(t, st + .5) + LEAD, 3), "ok": tone != "bad", "rows": [], "note": text, "_r": bool(rows)}
                if tone == "gold":
                    e["tone"] = "gold"
                extra.append(e)
            elif kind == "mark":
                tone, r = arg.split()
                extra.append({"do": "verdict", "abs": True, "t": round(t + LEAD, 3), "ok": tone != "bad", "tone": None, "rows": [], "_k": [f"k{x}" for x in r.split(",")],
                              "src": [{"t": 0, "r": int(x), "ok": tone != "bad"} for x in r.split(",")]})
    if None in T:
        raise ValueError(f"line {T.index(None)} of {q['file']} has no cue")
    while todo:
        if todo[0] == "chip":
            break
        ready = run(todo[0], ready)
    # the final rows: what is left on screen after the last change
    ids, src = [], {}
    for e in sorted(sp["events"], key=lambda e: e["t"]):
        if e["do"] in ("r_init", "r_reshape", "r_collapse"):
            old, ids = ids, [r["id"] for r in e["rows"]]
            same = e["do"] == "r_reshape" and len(old) == len(ids) and not re.search(r"\b(JOIN|DISTINCT|GROUP)\b", " ".join(q["lines"]))
            back = dict(zip(old, ids)) if same else {}  # only the columns changed: row 2 is still row 2
            src = {i: i for i in ids} if e["do"] == "r_init" else {k: back[i] for k, i in src.items() if i in back}
        elif e["do"] == "r_filter":
            ids = [i for i in ids if i not in e["gone"]]
        elif e["do"] == "r_cols":
            ids = [e["remap"][i] for i in ids]
            src = {k: e["remap"].get(i) for k, i in src.items()}
        elif e["do"] == "r_limit":
            ids = [i for i in ids if i in e["keep"]]
    for e in extra:
        ks = [src.get(k) for k in e.pop("_k", [])]
        if ks and e["t"] >= ready - .5 + LEAD:  # the same rows in the RESULT
            e["rows"] = [[k, e["ok"]] for k in ks if k in ids]
        if e.pop("_r", False):
            e["rows"] = [[i, True] for i in ids]
            e["t"] = round(max(e["t"], ready - .4 + LEAD), 3)
    end = max(end, ready - .6)
    put(B["chip"][0], end + .1)
    sp["events"] = sorted([e for e in sp["events"] if e["do"] not in ("hl_select", "flash")] + extra, key=lambda e: e["t"])
    sp["t_line"] = [round(x + LEAD, 3) for x in T]
    v["jt"] = sp["t_line"]
    return v, wall, end + .6, [{"ps": 0, "nt": [round(x, 3) for x in T]}], max(late or [(0, "")])


def build(spec, lens, times):
    """-> (timeline, beats, post, extra REEL fields)."""
    clock, beats, B = Clock(spec, lens, times), [], []
    add = lambda b, s, e, ws: beats.append({"id": b, "start": round(s, 3), "end": round(e, 3), "voice_start": round(s, 3), "words": ws})
    h, kind = spec["hook"], spec["type"]
    ws, e = clock.say(0)
    add("hook", 0, e + .15, ws)
    hook = {"id": "hook", "cap": h["say"], "say": h["say"], "cues": []}
    if kind == "wrong_first":
        hook["teaser"] = {"lines": h.get("lines") or show_lines(spec["queries"][0]), "result": h["teaser"], "bad": True, "all": True}
    B.append(hook)
    # the task in plain words, one row per person / thing
    st = beats[-1]["end"]
    at, wall = st + (1.0 if kind == "result_first" else 0), []
    for _ in spec["task"]["say"]:
        ws, e = clock.say(at)
        wall += ws
        at = e + .15
    rows = spec["task"]["rows"]
    who = {"type": "who", "rows": [{k: x for k, x in r.items() if k != "at"} for r in rows],
           "mt": [round(word_at(wall, r["at"]) + LEAD, 3) if r.get("at") else 999 for r in rows]}
    add("b1", st, max(e + .7, max([m for m in who["mt"] if m < 999] or [0]) + .5), wall)
    B.append({"id": "b1", "title": spec["task"]["title"], "visual": who, "cap": "", "cues": []})
    lates = []
    for k, q in enumerate(spec["queries"]):
        st = beats[-1]["end"]
        v, wall, en, nt, late = live_beat(spec, q, clock, st)
        add(f"b{k + 2}", st, en, wall)
        beats[-1]["live_nt"] = nt
        B.append({"id": f"b{k + 2}", "visual": v, "cap": "", "cues": []})
        lates.append(late)
    st = beats[-1]["end"]
    ws, e = clock.say(st)
    add("recap", st, max(e + .5, st + 4.5), ws)
    rc = spec["recap"]
    for l in rc["lines"]:
        word_at(ws, l["at"])
    B.append({"id": "recap", "title": rc["title"], "visual": {"type": "kinetic", "lines": rc["lines"]}, "cap": rc["say"], "cues": []})
    tl = {"fps": 30, "duration": round(beats[-1]["end"] + .6, 3), "beats": beats, "tail": True, "voice": "gemini"}
    n = int(spec["id"][3:])
    tl["sfx"] = M.sfx_times({"beats": [{**b, "visual": b.get("visual") or {}} for b in B]}, tl)
    quiet = copy.deepcopy(B)  # lines that are on screen at once make no key sounds
    for b, q in zip(quiet[2:-1], spec["queries"]):
        if q.get("only"):
            sp = b["visual"]["live"]["phases"][0]
            sp["lines"] = [l if i == q["only"][0] else "" for i, l in enumerate(sp["lines"])]
    pk = Q.PACKS[n % len(Q.PACKS)]
    snd = [x for x in M.live_sfx(tl, quiet, n) if x[1] != pk["win"]]
    for b in B[2:-1]:
        snd += [(round(e["t"] - LEAD, 3), pk["click"] if e.get("tone") else pk["win"] if e["ok"] else pk["err"], .8)
                for e in b["visual"]["live"]["phases"][0]["events"] if e["do"] == "verdict" and e.get("note")]
    tl["live_sfx"] = sorted(snd)
    more = {"theme": "interview", "format": FORMATS[kind], "answer_at": 0}
    if kind == "result_first":
        cols, rows = result_of(B[-2]["visual"]["live"]["phases"][0])
        more["target"] = {"name": "🎯 ye result chahiye", "columns": cols, "rows": rows}
    if kind == "junior_senior":
        more["versus"] = [{"name": nm, "lines": show_lines(q)} for nm, q in zip(("👶 Junior", "😎 Senior"), spec["queries"])]
    print(f"  {tl['duration']:.1f} s | silences {clock.log} | latest cue {max(lates)[0]:.1f} s behind its word" + (f": {max(lates)[1]}" if max(lates)[0] > .4 else ""), flush=True)
    return tl, B, clock.pieces, more, max(lates)


def show_lines(q):
    out = []
    for l in q["lines"]:
        cut = sorted(i for i in (l.find(b) for b in q.get("brk") or []) if i > 0)
        ps = [0, *cut, len(l)]
        out += [("  " if k else "") + l[a:b].strip() for k, (a, b) in enumerate(zip(ps, ps[1:]))]
    return out


def post_of(spec):
    q = spec["queries"][-1]
    return {"id": spec["id"], "part": None, "type": spec["type"], "module": "Interview Prep", "interview": True, "topic": spec["topic"],
            "hook": spec["hook"]["show"], "cover_sticker": spec["sticker"], "caption": caption_of(spec),
            "slides": [{"type": "code", "code": "\n".join(q["lines"])}]}


def cover_of(spec, out_jpg):
    try:
        cover.type_cover(spec, out_jpg)
    except Exception as e:  # noqa: BLE001 - the new cover failed: the old design, never a reel without a cover
        print(f"  new cover failed ({e}), using the old one", flush=True)
        asyncio.run(M.render_thumb(M.thumb_data(post_of(spec)), out_jpg))


def caption_of(spec):
    c = spec["caption"]
    return "\n".join([c["head"], "", f"SQL interview question: {c['ask']}", "", *["✅ " + p for p in c["points"]], "",
                      f"💬 Comment karo: {c['question']}", "", "SQL Interview Series",
                      "Save karo 📌 · Follow karo @the30secdev daily SQL ke liye!", "", c["tags"]])


def fonts():
    """The three fonts as one <style>, inside the page: nothing to download, also in the iframes."""
    d = os.path.join(GEN, "quick", "fonts")
    css = open(os.path.join(d, "fonts.css"), encoding="utf-8").read()
    return "<style>" + re.sub(r"url\(fonts/([\w.]+)\)", lambda m: "url(data:font/woff2;base64,"
                              + base64.b64encode(open(os.path.join(d, m[1]), "rb").read()).decode() + ")", css) + "</style>"


def after_fonts(html):
    """The scripts measure the text: they run only when the fonts are there (a missing font = the system font, never a stop)."""
    return html.replace("<script>", '<script type="x">').replace("</body></html>", """<script>(async () => {
await Promise.all(['800 50px "Bricolage Grotesque"', '500 30px Inter', '700 30px Inter', '500 30px "JetBrains Mono"', '700 30px "JetBrains Mono"'].map(f => document.fonts.load(f).catch(() => 0)));
document.querySelectorAll('script[type=x]').forEach(o => { const s = document.createElement('script'); s.textContent = o.textContent; document.body.append(s); }); })();</script></body></html>""")


def swap(html, a, b):
    if a not in html:
        raise RuntimeError(f"the page changed, not found: {a[:60]}")
    return html.replace(a, b, 1)


def code_layout(q):
    """Query lines -> rows on screen, and the biggest letters that fit (live table, type_live.html)."""
    segs = []
    for l in q["lines"]:
        cut = sorted(i for i in (l.find(b) for b in q.get("brk") or []) if i > 0)
        if not cut and len(l) > 26 and not q.get("only"):  # a long line breaks before ON / AND / OR
            cut = [m.start() + 1 for m in re.finditer(r" (ON|AND|OR) ", l) if "BETWEEN" not in l]
        ps = [0, *cut, len(l)]
        segs.append([("  " if k else "") + l[a:b].rstrip() for k, (a, b) in enumerate(zip(ps, ps[1:]))])
    flat = lambda: [x for s in segs for x in s]
    while not q.get("only") and len(flat()) < 6 and max(map(len, flat())) > 34:  # still long: break the longest row once more
        s = max(segs, key=lambda s: max(map(len, s)))
        j = max(range(len(s)), key=lambda j: len(s[j]))
        at = [m.start() for m in re.finditer(r" (WHEN|THEN|ELSE|AS|FROM|WHERE|AND|OR|ON|OVER) |, ", s[j]) if m.start() > 8]
        at = [i + (s[j][i] == ",") for i in at if s[j][i] != "," or s[j][:i].count("(") == s[j][:i].count(")")]
        at = at or [m.start() + 1 for m in re.finditer(", ", s[j]) if s[j][:m.start()].count("'") % 2 == 0]
        if not at:
            break
        i = min(at, key=lambda i: max(i, len(s[j]) - i + 3))
        s[j:j + 1] = [s[j][:i], ("    " if j else "  ") + s[j][i:].strip()]
    flat = flat()
    fs = min(58, int(960 / (max(map(len, flat)) * .6)))
    lh = min(round(fs * 1.55), 440 // len(flat))
    return {"segs": segs, "efs": min(fs, int(lh / 1.25)), "lh": lh, "dense": 99}


def live_look(html, spec, k, words):
    """The live table page of query k with the Challenge look."""
    q, wrong = spec["queries"][k], bool(spec["queries"][k].get("wrong"))
    fix = spec["type"] == "wrong_first" and not wrong
    jr = spec["type"] == "junior_senior"
    tag = "❌ GALAT QUERY" if wrong else "✅ SAHI QUERY" if fix else ("👶 JUNIOR", "😎 SENIOR")[min(k, 1)] if jr else ""
    more = {"typ": True, **code_layout(q), "bottom": 1605, "tag": tag, "tone": "#FF5C7A" if wrong or jr and not k else "#5CFFB0",
            "last": k == len(spec["queries"]) - 1, "words": [[round(w["t"] + LEAD, 3), w["w"]] for w in words]}
    html = re.sub(r'<link href="https://fonts.googleapis[^>]*>', "", html)
    html = swap(html, "--head:'Space Grotesk',", "--head:'Bricolage Grotesque',")
    html = swap(html, "--mono:'DM Mono',", "--mono:'JetBrains Mono',")
    html = swap(html, "\nconst PAL = ", "\nObject.assign(S, " + json.dumps(more, ensure_ascii=False).replace("</", "<\\/") + ");\nconst PAL = ")
    html = swap(html, "</body></html>", open(os.path.join(HERE, "type_live.html"), encoding="utf-8").read() + "</body></html>")
    return after_fonts(swap(html, "<style>", fonts() + "<style>"))


def write_scene(spec, tl, B, more, wd):
    for f in ("reel_base.css", "gsap.min.js"):
        shutil.copy(os.path.join(HERE, f), wd)
    html = open(os.path.join(HERE, "scene.html"), encoding="utf-8").read().replace("</style></head>", CSS, 1)
    live = {i: [live_look(h, spec, int(i[1:]) - 2, next(b["words"] for b in tl["beats"] if b["id"] == i)) for h in hs]
            for i, hs in M.live_pages(B).items()}
    caps = [[w["w"] for w in b["words"]] for b in tl["beats"]]
    html = (html.replace("__TL__", json.dumps(tl, ensure_ascii=False)).replace("__CAPS__", json.dumps(caps, ensure_ascii=False))
            .replace("__REEL__", json.dumps({"post": {**post_of(spec), "part": int(spec["id"][3:])}, "beats": B, **more}, ensure_ascii=False))
            .replace("__LIVE__", json.dumps(live, ensure_ascii=False).replace("</", "<\\/").replace("<script", "<\\u0073cript")))
    html = re.sub(r'<link [^>]*(fonts.googleapis|fonts.gstatic)[^>]*>', "", html)
    html = swap(html, '<script src="reel_lib.js"></script>', "<script>" + open(os.path.join(HERE, "reel_lib.js"), encoding="utf-8").read() + "</script>")
    html = swap(html, "</body></html>", open(os.path.join(HERE, "type_look.html"), encoding="utf-8").read() + "</body></html>")
    html = after_fonts(swap(html, "<style>", fonts() + "<style>"))
    path = os.path.join(wd, "scene.html")
    open(path, "w", encoding="utf-8").write(html)
    return path


async def open_page(p, scene, errors):
    b = await p.chromium.launch()
    pg = await b.new_page(viewport={"width": 1080, "height": 1920})
    pg.on("pageerror", lambda e: errors.append(str(e)))
    await pg.goto("file://" + os.path.abspath(scene))
    await pg.evaluate("document.fonts.ready.then(() => true)")
    if "window.looked = true" in open(scene, encoding="utf-8").read():  # type_look.html; the Python reels use this function too
        await pg.wait_for_function("window.looked === true", timeout=60000)
    await pg.wait_for_function("[...document.querySelectorAll('iframe.lvf')].every(f => f.contentWindow && f.contentWindow.ready"
                               " && f.contentDocument.fonts.status === 'loaded')", timeout=60000)
    await pg.wait_for_timeout(700)
    return b, pg


async def plain_page(p, scene):
    """For the look at the empty places: no dots, no rays, nothing dimmed. Code box, rows and cards are white here = never empty,
    so the page name does not stand next to a code line or in a table row."""
    b, pg = await open_page(p, scene, [])
    await pg.evaluate("window.PLAIN = true")
    for f in pg.frames:
        await f.add_style_tag(content="#ed,.rr,.t .r,.who,.tz,.kl.key>span{background:#fff!important}")
    return b, pg


async def shots(scene, ts, sheet):
    from playwright.async_api import async_playwright
    errors, fs = [], []
    async with async_playwright() as p:
        b, pg = await open_page(p, scene, errors)
        for x in ts:
            await pg.evaluate(f"window.renderFrame({x})")
            fs.append(f"{sheet}.{x:05.1f}.jpg")
            await pg.screenshot(path=fs[-1], type="jpeg", quality=85)
        await b.close()
    if errors:
        raise RuntimeError(f"page error: {errors[0][:300]}")
    n, c = len(fs), min(5, len(fs))
    lay = "|".join("%s_%s" % ("+".join(["w0"] * (i % c)) or "0", "+".join(["h0"] * (i // c)) or "0") for i in range(n))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *[a for f in fs for a in ("-i", f)], "-filter_complex",
                    f"xstack=inputs={n}:layout={lay}:fill=black,scale={c * 400}:-1", sheet], check=True)
    for f in fs:
        os.remove(f)


async def render(scene, dur, wd):
    """All frames, in a few browsers at once -> silent.mp4."""
    from playwright.async_api import async_playwright
    n, k, errors = round(dur * M.FPS), max(2, min(4, (os.cpu_count() or 2))), []

    async def part(p, j):
        b, pg = await open_page(p, scene, errors)
        await moving_id.put(pg, places)
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(M.FPS), "-c:v", "mjpeg", "-i", "-",
                               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium", "-r", str(M.FPS),
                               f"{wd}/p{j}.mp4"], stdin=subprocess.PIPE)
        for i in range(n * j // k, n * (j + 1) // k):
            for tries in range(3):
                try:
                    await pg.evaluate(f"window.renderFrame({i / M.FPS})")
                    ff.stdin.write(await pg.screenshot(type="jpeg", quality=92, timeout=90000))
                    break
                except Exception:  # noqa: BLE001 - one stuck frame must not kill the reel
                    if tries == 2:
                        raise
                    await pg.wait_for_timeout(2000)
        ff.stdin.close()
        ff.wait()
        await b.close()
    async with async_playwright() as p:
        places = await moving_id.plan(lambda: plain_page(p, scene), dur)
        await asyncio.gather(*[part(p, j) for j in range(k)])
    if errors:  # a broken animation must never be uploaded
        raise RuntimeError(f"page error: {errors[0][:300]}")
    open(f"{wd}/parts.txt", "w").write("".join(f"file 'p{j}.mp4'\n" for j in range(k)))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{wd}/parts.txt", "-c", "copy",
                    f"{wd}/silent.mp4"], check=True)


def guess_voice(spec):
    lens = [len(s.split()) / 2.7 + .3 for _, s in sentences(spec)]
    return lens, [[round(w["t"], 3) for w in M.spread_words(s, 0, d)] for (_, s), d in zip(sentences(spec), lens)]


def check(spec):
    """Everything that can be checked without a voice. Raises ValueError with the reason."""
    if spec["type"] not in FORMATS:
        raise ValueError(f"type must be one of {sorted(FORMATS)}")
    if len(spec["topic"]) > 24:
        raise ValueError("topic longer than 24 characters")
    words = sum(len(s.split()) for _, s in sentences(spec))
    if not 60 <= words <= 150:
        raise ValueError(f"{words} spoken words (60-150)")
    out = build(spec, *guess_voice(spec))
    res = [result_of(b["visual"]["live"]["phases"][0])[1] for b in out[1] if (b.get("visual") or {}).get("type") == "query"]
    if spec["type"] == "junior_senior" and res[0] != res[1]:
        raise ValueError(f"junior and senior give different results: {res}")
    if spec["type"] == "wrong_first" and res[0] == res[1]:
        raise ValueError("the wrong query gives the right result")
    if res != spec["results"]:
        raise ValueError(f"results are {json.dumps(res, ensure_ascii=False)}, the entry says {json.dumps(spec['results'], ensure_ascii=False)}")
    if len(caption_of(spec)) > 2100 or len(spec["yt_title"]) > 100 or len(yt_of(spec)["tags"]) > 480:
        raise ValueError("caption, YouTube title or tags too long")
    return out


def make(spec, out_root):
    """-> (video, cover, saved script). Raises when the finished voice does not match the script."""
    check(spec)
    wd = os.path.join(out_root, f"type_{spec['id']}")
    os.makedirs(wd, exist_ok=True)
    lens, times, voice = record(spec, wd)
    tl, B, pieces, more, late = build(spec, lens, times)
    if not 20 <= tl["duration"] <= 75:
        raise RuntimeError(f"the reel is {tl['duration']:.0f} s")
    scene = write_scene(spec, tl, B, more, wd)
    print("  rendering frames...", flush=True)
    asyncio.run(render(scene, tl["duration"], wd))
    final, jpg = f"{wd}/{spec['id']}.mp4", f"{wd}/{spec['id']}.jpg"
    M.mix(wd, {**tl, "beats": sorted(pieces, key=lambda x: x["i"])}, f"{wd}/silent.mp4", final)
    cover_of(spec, jpg)
    check_final(spec, final)
    sc = {"format": spec["type"], "voice": voice, "caption": caption_of(spec),
          "beats": [{"id": b, "say": s} for b, s in sentences(spec)] + [{"id": "query", "visual": {"type": "query", "full_lines": show_lines(spec["queries"][-1])}}],
          "beat_times": [[b["start"], b["end"]] for b in tl["beats"]]}
    json.dump({"post": {**post_of(spec), "yt": yt_of(spec)}, "script": sc}, open(f"{wd}/saved.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)  # generate.py uploads the reel and saves these two
    return final, jpg, sc


def yt_of(spec):
    c, q = spec["caption"], spec["queries"][-1]
    desc = "\n".join([c["head"], f"SQL interview question: {c['ask']}", "", "Is Short mein seekho:", *["✅ " + p for p in c["points"]], "",
                      "💻 Query:", *show_lines(q), "", f"💬 Comment karo: {c['question']}", "",
                      "🚀 The 30 Sec Dev: roz SQL seekho, simple Hinglish mein.", "🔔 Subscribe karo: @the_30sec_dev",
                      "📸 Instagram: @the30secdev", "", c["tags"] + " #shorts"])
    tags = ("SQL,SQL interview questions,SQL in Hindi,SQL tutorial,learn SQL,SQL for beginners," + spec["yt_tags"]
            + ",data analyst interview,SQL practice,MySQL,PostgreSQL,SQL shorts")
    return {"id": spec["id"], "title": spec["yt_title"], "description": desc, "tags": tags}


def check_final(spec, mp4):
    """Listen to the finished video: every sentence must be there (a sample once had no voice after 10 s)."""
    if not os.environ.get("GROQ_API_KEY"):
        return print("  final voice check skipped (no Groq key)", flush=True)
    try:
        heard = whisper(mp4)
    except Exception as e:  # noqa: BLE001
        return print(f"  final voice check skipped ({e})", flush=True)
    flat = [(i, w) for i, (_, s) in enumerate(sentences(spec)) for w in s.split()]
    hit = align([w for _, w in flat], heard)
    per = []
    for i, (_, s) in enumerate(sentences(spec)):
        f = next(k for k, (p, _) in enumerate(flat) if p == i)
        per.append(score(s.split(), {k - f for k in hit if f <= k < f + len(s.split())}))
    print("  final video, sentence match: " + " ".join(f"{x:.2f}" for x in per), flush=True)
    gone = [i for i, x in enumerate(per) if x < .4]
    if len(gone) > 1 or sum(per) / len(per) < .7:
        raise RuntimeError(f"the finished video's voice does not match the script (sentences {gone})")


def main():
    from generate import load_env
    load_env()
    args, specs, out = sys.argv[1:], bank(), os.path.join(GEN, "out")
    ids = [a for a in args if a.startswith("TYP")]
    todo = [s for s in specs if not ids or s["id"] in ids]
    if "--check" in args:
        bad = 0
        for s in todo:
            try:
                print(s["id"], s["topic"], flush=True)
                check(s)
            except Exception as e:  # noqa: BLE001
                bad += 1
                print(f"  ❌ {type(e).__name__}: {e}")
        sys.exit(1 if bad else print(f"{len(todo)} entries OK"))
    if "--preview" in args:
        for s in todo:
            wd = os.path.join(out, f"type_{s['id']}")
            os.makedirs(wd, exist_ok=True)
            tl, B, _, more, _ = check(s)
            pts = [round(tl["beats"][0]["end"] - 1, 1)]
            for b, x in zip(B[1:], tl["beats"][1:]):
                k = 5 if (b.get("visual") or {}).get("type") == "query" else 1
                pts += [round(x["start"] + (x["end"] - x["start"]) * (j + 1) / k - .4, 1) for j in range(k)]
            asyncio.run(shots(write_scene(s, tl, B, more, wd), pts, f"{wd}/sheet.jpg"))
            cover_of(s, f"{wd}/{s['id']}.jpg")
            print(f"  {wd}/sheet.jpg {pts}")
        return
    for s in todo if ids else []:
        print(make(s, out)[0])


if __name__ == "__main__":
    main()

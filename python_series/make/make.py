"""Makes the next Python reel on GitHub (user 2026-12-27: made on GitHub, never on the Mac). The scripts (scripts/PYTxxx.json) are
hand-written, no AI text: "talk" = who says what + "v" = what the screen shows (words in "v" are the spoken words it waits for).

    python make.py                 the next script that is not in reels.csv: voice, video, cover, checks, upload, queue
    python make.py --check         no AI: every code block is run, every script is laid out with a guessed voice and checked
    python make.py --stills ID     no AI: a sheet of pictures in out/ID/

One Gemini voice request a reel, a wrong line is recorded alone (Laomedeia = narrator + Pinky, Sadachbia = Bunty (since 2026-12-31, each voice in its own request), Puck = Boss + Masterji, Pinky and the boy Golu higher, Boss and Masterji lower).
A reel whose voice or picture is not right is not queued; the next run tries again."""
import array, asyncio, base64, csv, json, os, re, shutil, subprocess, sys, wave
from datetime import datetime, timedelta, timezone
H = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(H, "..", ".."); GEN = os.path.join(ROOT, "generator")
sys.path[:0] = [os.path.join(GEN, "reel"), GEN, os.path.join(GEN, "quick"), os.path.join(GEN, "..", "yt")]
import make_reel as M
import type_reel as T
OUT, QUEUE = os.path.join(H, "out"), os.path.join(H, "..", "reels.csv")
FEMALE, MALE = "Narrator", "Bunty"
PITCH = {"N": 1, "P": 1.05, "B": 1, "X": .86, "M": .83, "K": 1.17}     # N narrator, P Pinky, B Bunty, X Boss, M Masterji, K Golu
TEMPO, HOLD, A_DAY = 1.1, 2.2, 3           # user 2026-12-28: voice 1.1 (1.14 was fast, 1.0 slow), finished code stands still for HOLD s; user 2027-01-02: 3 reels a day, one in each run (2 go up, 1 for the stock)
OWN_OK = 3                                 # for the first reels the user gets a mail (ok = ask, ../ok_mail.py): "nahi" stops one, no answer = it goes up
M.TAG_WORDS = tuple(set(M.TAG_WORDS) | {"angry", "curious", "nervous", "narrator"})
norm = lambda w: re.sub(r"[^a-z]", "", w.lower())
today = lambda: datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()     # the day in India


def scripts():
    return sorted(f[:-5] for f in os.listdir(H + "/scripts") if f.endswith(".json"))


def load(pid):
    r = json.load(open(f"{H}/scripts/{pid}.json", encoding="utf-8"))
    r["n"] = int(pid[3:])
    for a, b in zip(r["talk"], r["talk"][1:]):      # "=" : the same code as the line before
        if b["v"].get("code") == "=":
            b["v"]["code"] = {k: v for k, v in a["v"]["code"].items() if k not in ("go", "hl", "tok")}
            for k in ("bad", "dim", "dead"):
                if k in b["v"]["code"]:
                    b["v"]["code"][k] = [[q[0], None] for q in b["v"]["code"][k]]
            if "at" in b["v"]["code"]:
                b["v"]["code"]["at"] = None
    return r


def run_code(r):
    """Every code block in a fresh Python: the printed text must be exactly what the reel shows."""
    for code, want in zip(r["code"], r["out"]):
        q = subprocess.run([sys.executable, "-I", "-c", code], input=r.get("stdin", ""), capture_output=True, text=True, timeout=20)
        got = (q.stdout + (q.stderr.strip().split("\n")[-1] if q.returncode else "")).rstrip("\n")
        if got != want:
            raise RuntimeError(f"{r['id']}: the code prints {got!r}, the script says {want!r}")
    blocks = dict(zip(r["code"], r["out"]))
    for i, t in enumerate(r["talk"]):               # what the screen shows must be one of the blocks that were run
        c = t["v"].get("code")
        if c and (c.get("out") or c.get("err")):
            shown = "\n".join(c.get("out", []) + ([c["err"]] if c.get("err") else []))
            real = blocks.get("\n".join(c["l"]))
            if real is None or not (shown == real or (c.get("bad") and real.startswith(shown))):
                raise RuntimeError(f"{r['id']} line {i}: the screen shows {shown!r}, not checked ({real!r})")


# ---------------------------------------------------------------- voice

def groq_text(path, models=("whisper-large-v3", "whisper-large-v3-turbo"), words=False):
    """What Whisper hears in Hindi mode, the whole file in one go (words=True: [{"w", "t", "e"}])."""
    import requests
    clip = path + ".hi.mp3"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", clip], check=True)
    try:
        for mdl in models:
            with open(clip, "rb") as f:
                q = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=120,
                                  headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
                                  files={"file": ("voice.mp3", f, "audio/mpeg")}, data={"model": mdl, "language": "hi", **({"response_format": "verbose_json", "timestamp_granularities[]": "word"} if words else {})})
            if q.ok and words:
                return [{"w": w["word"].strip(), "t": w["start"], "e": w["end"]} for w in q.json().get("words") or []]
            if q.ok:
                return q.json()["text"]
        raise RuntimeError(f"Whisper did not answer ({q.status_code})")
    finally:
        os.remove(clip)


HINDI = {"angry": "एंग्री|ऐंग्री|एंगरी|एँग्री", "nervous": "नर्वस", "curious": "क्यूरियस|क्युरियस", "excited": "एक्साइटेड|एक्साइटिड",
         "playful": "प्लेफुल|प्लेफ़ुल", "energetic": "एनर्जेटिक|एनर्जैटिक", "teasing": "टीज़िंग|टीजिंग",
         "confident": "कॉन्फिडेंट|कॉन्फ़िडेंट|कॉनफिडेंट", "laughs": "लाफ्स|लाफ़्स", "narrator": "नैरेटर|नरेटर"}


def leaked(wav, script):
    """Tag words that were really spoken. English mode sometimes TRANSLATES ("Python bhi gussa" -> "Python is also angry"),
    so a word only counts when Hindi mode hears it too."""
    leak = M.leaked_tags(wav, script)
    if not leak:
        return []
    try:
        text = groq_text(wav).lower()
    except Exception as e:  # noqa: BLE001 - no second opinion: stay strict
        print(f"  no second listen ({type(e).__name__})", flush=True)
        return leak
    real = [w for w in leak if re.search(w + "|" + HINDI.get(w, w), text)]
    print(f"  tag words {leak}: Hindi mode hears {real or 'none, it was a translation'}", flush=True)
    return real


def twice(words):
    """Pieces of 2 or more words that come two times right after each other: [(first word, length)]."""
    out, i = [], 0
    while i < len(words):
        for n in range(min(14, (len(words) - i) // 2), 1, -1):
            a, b = words[i:i + n], words[i + n:i + 2 * n]
            m = [T.alike(x, y) for x, y in zip(a, b)]
            if min(m) >= .34 and sum(m) / n >= .75 and sum(len(T.sound_key(x)) for x in a) >= 5:
                out.append((i, n))
                i += 2 * n - 1
                break
        i += 1
    return out


def said_twice(path, says):
    """A piece that is spoken two times (PYT003, 2026-12-28: every word was there, so the other checks were content).
    Returns the repeated words, or "" when all is fine. Whisper itself can write a piece twice, so the second one is cut out and heard alone."""
    try:
        words = groq_text(path, ("whisper-large-v3",), words=True)
    except Exception as e:  # noqa: BLE001
        print(f"  not checked for a repeat ({type(e).__name__})", flush=True)
        return ""
    says = " ".join(says).split()
    meant = [says[i:i + n] for i, n in twice(says)]
    for i, n in twice([w["w"] for w in words]):
        piece = [w["w"] for w in words[i + n:i + 2 * n]]
        if any(len(T.align(m, [{"w": w} for w in piece])) >= .6 * n for m in meant):
            continue                    # the script itself says it twice
        clip = path + ".again.wav"
        a, z = max(0, words[i + n]["t"] - .05), words[i + 2 * n - 1]["e"] + .25
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(a), "-t", str(z - a), "-i", path, "-vn", "-ac", "1", "-ar", "16000", clip], check=True)
        heard = groq_text(clip, ("whisper-large-v3",)).split()
        os.remove(clip)
        real = len(T.align(piece, [{"w": w} for w in heard])) >= .5 * n
        print(f"  heard twice at {a:.1f} s: {' '.join(piece)} -> {'really there' if real else 'only written twice'}", flush=True)
        if real:
            return " ".join(piece)
    return ""


def too_long(path, say):
    """A piece with words of its neighbour in it (the cut between two lines was at the wrong pause)."""
    n = len(groq_text(path).split())
    return n > 1.5 * len(say.split()) + 1


def speak(lines, wav, tags=True):
    """One Gemini request: the whole talk with two voices, or a single line with its own voice."""
    import requests
    from generate import gemini_keys
    who = lambda w: FEMALE if w in "NPK" else MALE
    man = "Sadachbia" if all(t["who"] != "X" and t["who"] != "M" for t in lines) else "Puck"  # Bunty sounds like a boy (user 2026-12-31)
    voice = lambda n: {"prebuiltVoiceConfig": {"voiceName": {FEMALE: "Laomedeia", MALE: man}[n]}}
    used = sorted({who(t["who"]) for t in lines})
    two = len(used) == 2
    text = "\n".join((who(t["who"]) + ": " if two else "") + (f"[{t['mood']}] " if tags else "") + t["say"] for t in lines)
    conf = {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [{"speaker": n, "voiceConfig": voice(n)} for n in (FEMALE, MALE)]}} \
        if two else {"voiceConfig": voice(used[0])}
    body = {"contents": [{"parts": [{"text": text}]}], "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": conf}}
    for model in ("gemini-2.5-flash-preview-tts", "gemini-3.1-flash-tts-preview"):
        for k, key in enumerate(gemini_keys()):
            try:
                q = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  headers={"x-goog-api-key": key}, timeout=180, json=body)
                print(f"  voice: {model} key {k + 1}: {q.status_code}", flush=True)
                pcm = base64.b64decode(q.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
            except (requests.RequestException, KeyError, IndexError, ValueError):
                continue
            with wave.open(wav, "wb") as f:
                f.setnchannels(1), f.setsampwidth(2), f.setframerate(24000), f.writeframes(pcm)
            return
    raise RuntimeError("no Gemini voice now (quota): the next run tries again")


def pcm(path, sr=16000):
    return array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                                           capture_output=True, check=True).stdout)


def pitch(path):
    """Median voice pitch in Hz: Gemini sometimes gives a line to the other speaker."""
    x, out = pcm(path, 8000), []
    for a in range(0, len(x) - 640, 800):
        w = x[a:a + 640]
        if sum(v * v for v in w) < 640 * 900 ** 2:
            continue
        best = max(range(20, 107), key=lambda lag: sum(w[i] * w[i + lag] for i in range(0, 533, 2)))
        out.append(8000 / best)
    return round(sorted(out)[len(out) // 2]) if out else 0


def alone(t, i, wd):
    """One line again with its own voice -> (len, word times) or None."""
    d = wd + "/voice/one"
    os.makedirs(d + "/voice", exist_ok=True)
    wav = f"{d}/line_{i}.wav"
    speak([t], wav)
    if leaked(wav, t["say"]) or said_twice(wav, [t["say"]]):
        return None
    got = T.cut_voice(wav, [t["say"]], d)
    if not got or got[2][0] < T.OK_SCORE:
        return None
    shutil.copy(d + "/voice/beat_0.mp3", f"{wd}/voice/beat_{i}.mp3")
    return got[0][0], got[1][0]


def record(r, wd):
    """-> (lens, word times). Bunty reels: one request for each voice (talking to Pinky in one request, his voice became as deep as before)."""
    talk = r["talk"]
    if not any(t["who"] == "B" for t in talk):
        return record_one(r, wd)
    lens, times = [0] * len(talk), [None] * len(talk)
    for name, who in (("girl", "NPK"), ("bunty", "B"), ("boss", "XM")):
        mine = [i for i, t in enumerate(talk) if t["who"] in who]
        if not mine:
            continue
        d = f"{wd}/voice/{name}"
        os.makedirs(d + "/voice", exist_ok=True)
        print(f"  {name}: {len(mine)} lines", flush=True)
        ls, ts = record_one({"talk": [talk[i] for i in mine]}, d)
        for k, i in enumerate(mine):
            lens[i], times[i] = ls[k], ts[k]
            shutil.copy(f"{d}/voice/beat_{k}.mp3", f"{wd}/voice/beat_{i}.mp3")
    return lens, times


def record_one(r, wd):
    """-> (lens, word times). Every sentence must be heard as written and by the right voice; one or two wrong lines are recorded alone."""
    talk, full, why = r["talk"], wd + "/voice/full.wav", ""
    says = [t["say"] for t in talk]
    for take in range(3):
        speak(talk, full, tags=take < 2)
        leak = leaked(full, " ".join(says))
        again = "" if leak else said_twice(full, says)
        got = None if leak or again else T.cut_voice(full, says, wd)
        if not got:
            why = f"tag words spoken {leak}" if leak else f"said twice: {again}" if again else "could not cut it"
        else:
            lens, times, score = got
            hz = [pitch(f"{wd}/voice/beat_{i}.mp3") for i in range(len(says))]
            print("  match", [round(x, 2) for x in score], "\n  pitch", [(t["who"], h) for t, h in zip(talk, hz)], flush=True)
            low = sorted(h for t, h in zip(talk, hz) if t["who"] in "BXM")
            high = sorted(h for t, h in zip(talk, hz) if t["who"] in "NPK")
            two = bool(low and high)    # one voice alone: nobody can take the other one's line
            low, high = low[len(low) // 2] if low else 0, high[len(high) // 2] if high else 0
            mid = (low * high) ** .5
            bad = [i for i, (t, h) in enumerate(zip(talk, hz))
                   if score[i] < T.OK_SCORE or two and h and (h > mid * 1.12 if t["who"] in "BXM" else h < mid / 1.12)]
            # a line without its words: they may stand in the line before or after it, and would then be heard twice
            for i in [i for i in bad if score[i] < T.OK_SCORE]:
                bad += [k for k in (i - 1, i + 1) if 0 <= k < len(says) and k not in bad and too_long(f"{wd}/voice/beat_{k}.mp3", says[k])]
            bad.sort()
            why = f"lines {bad} not as written or by the wrong speaker, voices {low} / {high} Hz"
            if (not two or high > 1.2 * low) and len(bad) <= 2:
                for i in list(bad):
                    print(f"  line {i} is recorded alone: {says[i]}", flush=True)
                    one = alone(talk[i], i, wd)
                    if not one:
                        break
                    lens[i], times[i] = one
                    bad.remove(i)
                if not bad:
                    return lens, times
        print(f"  take {take + 1} not used: {why}", flush=True)
    raise RuntimeError(f"voice not right after 3 takes ({why})")


def final_voice(r, mp4):
    """Listen to the finished video. In short pieces Whisper sometimes stops after one sentence: then once more, all in one go."""
    says = [t["say"] for t in r["talk"]]
    sentences, T.sentences = T.sentences, lambda _: [("", s) for s in says]
    try:
        return T.check_final(None, mp4)
    except RuntimeError as e:
        first = e
    finally:
        T.sentences = sentences
    try:
        heard = T.spoken([{"w": w, "t": 0, "e": 0} for w in groq_text(mp4).split()])
    except Exception:  # noqa: BLE001 - no second opinion: stay strict
        raise first
    hit, k, per = T.align([w for s in says for w in s.split()], heard), 0, []
    for s in says:
        n = len(s.split())
        per.append(T.score(s.split(), {x - k for x in hit if k <= x < k + n}))
        k += n
    print("  second listen, all in one go: " + " ".join(f"{x:.2f}" for x in per), flush=True)
    if sum(x < .4 for x in per) > 1 or sum(per) / len(per) < .7:
        raise first


def finish(r, wd):
    """Tempo and pitch of each speaker; loudness of every frame for the lips."""
    env = []
    for i, t in enumerate(r["talk"]):
        out, p = f"{wd}/mix/voice/beat_{i}.mp3", PITCH[t["who"]]
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{wd}/voice/beat_{i}.mp3", "-af",
                        f"aresample=44100,asetrate={int(44100 * p)},aresample=44100,atempo={TEMPO / p}", out], check=True)
        x = pcm(out)
        f = [(sum(v * v for v in x[a:a + 533]) / 533) ** .5 for a in range(0, len(x) - 532, 533)]
        top = sorted(f)[int(len(f) * .95)] or 1
        env.append([round(min(1, v / top), 2) for v in f])
    return env


# ---------------------------------------------------------------- timeline

def cast(r):
    """Masterji (very strict) and Golu (a simple boy, scared of him) or Bunty and Pinky: whoever the script lets speak."""
    return "MK" if any(t["who"] in "MK" for t in r["talk"]) else "BP"


def people(b, k, pair="BP"):
    """Who is on the screen. Both when they talk to each other; while something is explained only the speaker (and who reacts);
    nobody when the narrator explains (user 2026-12-27: the code gets the room, they come only when needed)."""
    v, who = b["v"], b["who"]
    if v.get("on") is not None:
        return v["on"]
    if not k or v.get("bub") or not any(v.get(x) for x in ("code", "box", "cards", "map", "scan", "big")):
        return "XP" if who == "X" else pair
    c = v.get("code") or {}
    crowded = len(c.get("l", [])) + len(c.get("out", [])) + 2 * bool(c.get("err")) > 4
    ids = {who} - {"N"} | (set() if crowded else {*(v.get("m") or {}), *(v.get("pr") or {})})
    return "".join(x for x in "XMBPK" if x in ids and not (x == "B" and "X" in ids))


def label(b):
    """The step a line belongs to, shown on the code window ("tag" in the script's v overrides it)."""
    v, c = b["v"], b["v"].get("code") or {}
    if v.get("tag"):
        return v["tag"]
    if c.get("err") or c.get("bad"):
        return "GALTI"
    if "?" in b["say"] and b["who"] != "N" and (v.get("bub") or b["say"].endswith("?")):
        return "SAWAAL"
    return "MATLAB" if re.search(r"\b(matlab|yaani)\b", b["say"], re.I) and not c.get("out") else "CODE"


def next_label(n):
    p = f"{H}/scripts/PYT{n + 1:03d}.json"
    return json.load(open(p, encoding="utf-8"))["label"] if os.path.exists(p) else ""


def same_code(a, b):
    return bool(a and b) and all((a.get(k) or []) == (b.get(k) or []) for k in ("l", "out", "err"))


def still(before, b, s, pid):
    """The second at which nothing changes in the code box any more (typing done, output there, last line marked)."""
    c = resolve(b["v"], s, pid)["code"]
    marks = [q[-1] for k in ("hl", "bad", "tok", "dim", "dead") for q in c.get(k, [])] + [q[-1] for q in b["v"].get("cards") and resolve(b["v"], s, pid)["cards"] or []]
    if same_code(before, c):
        return max([x for x in marks if x > s["t0"] + .05], default=-HOLD)
    kept = bool(before) and before["l"][0] == c["l"][0]
    n = sum(len(l.strip()) for i, l in enumerate(c["l"]) if not (kept and i < len(before["l"]) and before["l"][i] == l))
    out = c.get("at") and (c.get("out") or c.get("err"))
    a, z = c.get("go", s["t0"] + .1), c["at"] - .25 if out else s["end"]
    return max([a + n * min(.06, max(.012, (z - a) / max(1, n))) if n else s["t0"], c["at"] if out else 0] + marks)


def timeline(r, lens, times):
    t, S, need = .05, [], 0
    pair = cast(r)
    for k, (b, d, ws) in enumerate(zip(r["talk"], lens, times)):
        d, ws = d / TEMPO, [w / TEMPO for w in ws]
        words = [{"w": w, "t": round(t + x, 3)} for w, x in zip(b["say"].split(), ws)]
        S.append({"who": b["who"], "t0": round(max(0, t - .08) if k else 0, 3), "start": round(t, 3), "end": round(t + d, 3), "words": words,
                  "on": people(b, k, pair)})
        after = r["talk"][k + 1]["v"].get("code") if k + 1 < len(r["talk"]) else None
        need = max(need, still(r["talk"][k - 1]["v"].get("code") if k else None, b, S[-1], r["id"]) + HOLD) if b["v"].get("code") else 0
        t += d + (.32 if b["say"][-1] in "!?" else .22)
        if need and not same_code(b["v"]["code"], after):   # the code leaves or changes now: not before it could be read
            t = max(t, need)
        if b["v"].get("cards") and not b["v"].get("code"):  # a list with ticks: the last one is seen before it goes
            t = max(t, max(q[-1] for q in resolve(b["v"], S[-1], r["id"])["cards"]) + 1.5)
    for k, (b, s) in enumerate(zip(r["talk"], S)):
        s["v"] = {**resolve(b["v"], s, r["id"]), "tag": label(b)}
    last = S[-1]                                    # the end card: on the narrator's last line, or for 2.2 s after the last joke
    end = last["t0"] if last["who"] == "N" else round(max(last["end"] + .3, need), 3)
    dur = round(last["end"] + 1.8 if last["who"] == "N" else end + 2.9, 2)
    hook = r["hook"]
    return {"id": r["id"], "n": r["n"], "hook": hook, "hookLines": 1 if len(hook) <= 22 else 2, "label": r["label"], "learn": r["learn"], "next": next_label(r["n"]), "pair": pair, "s": S, **results(r), "dur": dur, "endAt": end}


def results(r):
    """For look.html, from any script: the result on the first screen (hk), the outputs that are wrong (red), the right one at the end.
    Wrong = an error; or, in a "Galti" reel, the first output when a later block ends with the same line but prints something else,
    or when the hook shows it with a shocked face. In doubt not wrong: a right result must never be red. hk = None: the old first screen."""
    shown = ["\n".join(t["v"]["code"]["l"]) for t in r["talk"] if (t["v"].get("code") or {}).get("out") or (t["v"].get("code") or {}).get("err")]
    blocks = sorted((b for b in zip(r["code"], r["out"]) if b[0] in shown), key=lambda b: shown.index(b[0]))     # as the viewer sees them
    outs = [o.split("\n")[-1] if "Error" in o else o for _, o in blocks]
    code = [c.split("\n") for c, _ in blocks]
    bad = [o for o in outs if "Error" in o]
    if outs and r["kind"].startswith("Galti") and outs[0] not in bad and outs[0] != outs[-1]:
        same = any(c[-1] == code[0][-1] and o != outs[0] and "Error" not in o for c, o in zip(code[1:], outs[1:]))
        loud = outs[0] in r["hook"].split() and re.search("[😱😵😳🤯]", r["hook"])
        bad += [outs[0]] if same or loud else []
    k = next((k for k, o in enumerate(outs[:2]) if o in bad), 0)
    if isinstance(r.get("cover"), int):              # the script names the block of its hook (the cover shows it too)
        k = next((j for j, c in enumerate(code) if "\n".join(c) == r["code"][r["cover"]]), k)
    silent = any("print" in c and not o for c, o in zip(r["code"], r["out"]))      # the hook may be about the code that prints nothing
    fits = bool(outs) and not silent and outs[k].strip() and len(code[k]) <= 5 and outs[k].count("\n") <= 3
    return {"hk": {"l": code[k], "out": outs[k], "bad": outs[k] in bad} if fits else None, "bad": bad, "good": outs[-1] if outs else ""}


def when(s, ref, pid):
    if ref is None:
        return s["t0"]
    w = [x["t"] for x in s["words"] if norm(x["w"]) == ref]
    if not w:
        raise RuntimeError(f'{pid}: the word "{ref}" is not in "{" ".join(x["w"] for x in s["words"])}"')
    return w[0]


def resolve(v, s, pid):
    f, v = lambda ref: when(s, ref, pid), json.loads(json.dumps(v))
    c = v.get("code")
    if c:
        if "at" in c:
            c["at"] = f(c["at"])
        if "go" in c:
            c["go"] = f(c["go"])
        for k in ("hl", "bad", "tok", "dim", "dead"):
            for q in c.get(k, []):
                q[-1] = f(q[-1])
    if "ba" in v:
        v["ba"] = f(v["ba"])
    for k in ("cards", "em", "map", "scan"):
        for q in ([v[k]] if k == "scan" and v.get(k) else v.get(k) or []):
            if k == "scan" and len(q) < 3:
                q.append(None)
            if k == "cards" and len(q) < 3:
                q.append(None)
            if not (k == "map" and q[-1] is None):
                q[-1] = f(q[-1])
    return v


def sounds(d):
    ev, S = [], d["s"]
    add = lambda t, n, g: ev.append((round(max(0, t), 3), n, g))
    add(.02, "party-popper-pop-with-air-rush", .35)
    for i, s in enumerate(S):
        v, p = s["v"], S[i - 1]["v"] if i else {}
        c, pc, nxt = v.get("code"), p.get("code"), S[i + 1]["t0"] if i + 1 < len(S) else d["dur"]
        if i and ("X" in s["on"]) != ("X" in S[i - 1]["on"]):
            add(s["t0"], "space-swoosh", .5)
        if c:
            same = pc and pc["l"][0] == c["l"][0]
            n = sum(len(l.strip()) for k, l in enumerate(c["l"]) if not (same and k < len(pc["l"]) and pc["l"][k] == l)) if i else 0
            a, z = c.get("go", s["t0"] + .1), (c["at"] - .25 if c.get("at") and (c.get("out") or c.get("err")) else s["end"])
            step = min(.06, max(.012, (z - a) / max(1, n)))
            for k in range(0, n, max(1, round(.075 / step))):
                add(a + k * step, "mechanical-keyboard-keystroke@" + str([.94, 1.0, 1.07, .97, 1.04][k % 5]), .28)
            fresh = not (same and (pc.get("out"), pc.get("err")) == (c.get("out"), c.get("err")))
            if fresh and (c.get("out") or c.get("err")):
                add(c["at"] - .12, "retro-menu-click", .4)
                add(c["at"] + .05, "glitchy-impact" if c.get("err") else "crisp-mouth-pop", .6)
            for k in ("hl", "tok", "bad"):
                for q in c.get(k, []):
                    if q[-1] > s["t0"] + .05:
                        add(q[-1], "clean-mouth-pop", .3)
        for q in v.get("cards", []):
            if q[1] or q[2] > s["t0"] + .05:
                add(q[2], {"ok": "crisp-mouth-pop", "x": "sci-fi-glitch-blip"}.get(q[1], "short-pop"), .5)
        if "ba" in v:
            add(v["ba"], "fast-cloth-swish", .45), add(v["ba"] + .25, "plop-2", .5)
        for n, w in v.get("map", []):
            if w:
                add(w, "quick-air-whoosh", .5), add(w + .4, "crisp-mouth-pop", .5)
        if v.get("scan") and v["scan"][0]:
            add(*((v["scan"][2], "level-complete-stinger", .22) if v["scan"][1] else (s["t0"] + .05, "swipe-ui-transition", .45)))
        for e, kind, w in v.get("em", []):
            add(w, {"burst": "party-popper-pop-with-air-rush", "rain": "cartoon-pop-up-appearance", "one": "cartoon-balloon-pop"}.get(kind, "cute-pop-up-zip"), .42)
        if v.get("bub"):
            add(s["t0"] + .03, "short-pop", .4)
    add(d["endAt"], "uplifting-success-stinger", .5)
    return sorted(ev)


# ---------------------------------------------------------------- picture

def scene(d, wd):
    p = wd + "/scene.html"
    html = open(H + "/scene.html", encoding="utf-8").read().replace("__D__", json.dumps(d, ensure_ascii=False))
    html = re.sub(r'<link [^>]*fonts.googleapis[^>]*>', lambda _: T.fonts(), html, count=1)   # the fonts are inside the page
    open(p, "w", encoding="utf-8").write(html.replace("</body></html>", open(H + "/look.html", encoding="utf-8").read() + "</body></html>"))
    return p


async def look(p, d, wd, sheet=False, cover=None, strict=False):
    """Opens the scene at many moments: nothing may be cut, overlap or fail. Returns the problems; can save a sheet and the cover."""
    from playwright.async_api import async_playwright
    errors, bad, fs = [], [], []
    ts = sorted({round(x, 2) for s, z in zip(d["s"], [*[q["t0"] for q in d["s"][1:]], d["endAt"] if d["endAt"] > d["s"][-1]["t0"] else d["dur"]])
                 for x in (s["t0"] + .45, (s["t0"] + z) / 2, z - .06)} | {0, d["dur"] - .1})
    async with async_playwright() as pw:
        b, pg = await T.open_page(pw, p, errors)
        for x in ts:
            await pg.evaluate(f"renderFrame({x})")
            bad += [f"{x}: {q}" for q in await pg.evaluate("checkFrame()")]
            if sheet:
                fs.append(f"{wd}/still_{len(fs):02}.jpg")
                await pg.screenshot(path=fs[-1], type="jpeg", quality=80)
        err = await pg.evaluate("window.lookErr || ''")
        if err:                                     # look.html went back to the old look by itself: a reel, but --check says it
            print(f"  new look failed, old look used: {err}", flush=True)
            bad += [f"look: {err}"] if strict else []
        if cover:
            try:
                import py_cover
                await py_cover.draw(pg, d["id"], cover)
            except Exception as e:  # noqa: BLE001 - the new cover failed: the old design
                print(f"  new cover failed ({e}), using the old one", flush=True)
                await pg.evaluate("renderCover()")
                await pg.wait_for_timeout(300)
                await pg.screenshot(path=cover, type="jpeg", quality=92)
        await b.close()
    if fs:
        n, c = len(fs), 9
        lay = "|".join(f"{(i % c) * 324}_{(i // c) * 576}" for i in range(n))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *[a for f in fs for a in ("-i", f)], "-filter_complex",
                        "".join(f"[{i}]scale=324:576[s{i}];" for i in range(n)) + "".join(f"[s{i}]" for i in range(n)) + f"xstack=inputs={n}:layout={lay}:fill=black",
                        wd + "/sheet.jpg"], check=True)
        [os.remove(f) for f in fs]
    return [f"page error {e[:200]}" for e in errors] + bad


def guess(r):
    lens = [len(t["say"].split()) / 2.5 + .3 for t in r["talk"]]
    return lens, [[w["t"] for w in M.spread_words(t["say"], 0, d)] for t, d in zip(r["talk"], lens)]


def preview(pid, sheet=True):
    r, wd = load(pid), f"{OUT}/{pid}"
    os.makedirs(wd, exist_ok=True)
    run_code(r)
    d = timeline(r, *guess(r))
    d["env"] = [[.6 if (k // 3) % 2 else .2 for k in range(int((s["end"] - s["start"]) * 30))] for s in d["s"]]
    sounds(d)
    return d["dur"], asyncio.run(look(scene(d, wd), d, wd, sheet, wd + "/cover.jpg", strict=True))


# ---------------------------------------------------------------- the texts

def post_of(r):
    n, code = r["n"], r["code"][-1].split("\n") if r["code"] else ["Basic → List, Dict → NumPy → Pandas → SQL + Excel → Report"]
    if r["code"]:                                   # the block that works, not the one that shows the mistake
        good = [c for c, o in zip(r["code"], r["out"]) if "Error" not in o]
        code = (good or r["code"])[-1].split("\n")
    body = "\n".join("✅ " + p for p in r["pts"])
    tags = "#python #pythonforbeginners #learnpython #pythoninhindi #dataanalyst #pythontips #coding #dataanalytics"
    cap = (f"{r['hook']}\n\nTopic: {r['label']} 🐍\n\n{body}\n\n💡 {'Masterji' if cast(r) == 'MK' else 'Bunty'} ki tip: {r['tip']}\n\nPython for Data · Part {n}\n\n"
           f"💬 Comment karo: {r['ask']}\nSave karo 📌 · Follow karo @the30secdev\n\n{tags}")
    from titles import python_title
    title = python_title(r["id"], r["label"])       # plain titles (user 2026-12-28)
    codetxt = "\n\n💻 Code:\n" + "\n".join(code) if r["code"] else ""
    desc = (f"{r['hook']}\nAaj ka topic: {r['label']}\n\nIs Short mein seekho:\n{body}\n💡 {r['tip']}{codetxt}\n\n💬 Comment karo: {r['ask']}\n\n"
            "🚀 The 30 Sec Dev: Python aur SQL seekho, simple Hinglish mein.\n🔔 Subscribe karo: @the_30sec_dev\n📸 Instagram: @the30secdev\n\n"
            "#python #pythonforbeginners #learnpython #pythoninhindi #dataanalyst #coding #shorts")
    base = "Python,Python in Hindi,Python tutorial,learn Python,Python for beginners,Python basics,Python for data analysis,data analyst,Python shorts,coding in Hindi"
    clean = re.sub(r"[^\w\s().]", "", r["label"]).strip()
    return {"id": r["id"], "module": "Python for Data", "topic": r["topic"], "hook": r["hook"], "caption": cap, "code": code, "has_code": bool(r["code"]),
            "yt": {"id": r["id"], "title": title, "description": desc, "tags": f"{clean},Python {clean},{base}"}}


# ---------------------------------------------------------------- the run

def rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def make(pid):
    from generate import upload
    r, wd = load(pid), f"{OUT}/{pid}"
    for x in ("voice", "mix/voice"):
        os.makedirs(f"{wd}/{x}", exist_ok=True)
    run_code(r)
    lens, times = record(r, wd)
    d = timeline(r, lens, times)
    d["env"] = finish(r, wd)
    p = scene(d, wd)
    bad = asyncio.run(look(p, d, wd, cover=wd + "/cover.jpg"))
    if bad:
        raise RuntimeError("picture not right: " + "; ".join(bad[:5]))
    print(f"  {d['dur']} s, picture checked, rendering", flush=True)
    asyncio.run(T.render(p, d["dur"], wd))
    mp4 = f"{wd}/{pid}.mp4"
    M.mix(wd + "/mix", {"duration": d["dur"], "beats": [{"voice_start": s["start"]} for s in d["s"]], "live_sfx": sounds(d)}, wd + "/silent.mp4", mp4)
    if abs(M.duration(mp4) - d["dur"]) > .5:
        raise RuntimeError(f"the video is {M.duration(mp4)} s, expected {d['dur']}")
    final_voice(r, mp4)
    again = said_twice(mp4, [t["say"] for t in r["talk"]])
    if again:
        raise RuntimeError(f"the finished video says a piece twice: {again}")
    upload(mp4, f"python/reel/{pid}", "python/reel", "video")
    upload(wd + "/cover.jpg", f"python/thumbnails/{pid}", "python/thumbnails", "image")
    json.dump({**post_of(r), "made": today()}, open(f"{H}/../content/{pid}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    made = sum(1 for q in rows(QUEUE) if q["id"] != "PYT001")
    with open(QUEUE, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([pid, r["topic"], "2026-12-29", "ask" if made < OWN_OK else "yes"])
    base = os.environ["MEDIA_BASE_URL"].rstrip("/")
    print(f"Made {pid} ({d['dur']} s){' - the user gets a mail' if made < OWN_OK else ''}\n{base}/video/upload/python/reel/{pid}.mp4\n{base}/image/upload/python/thumbnails/{pid}.jpg")


def made_on(day):
    folder = os.path.join(H, "..", "content")
    return sum(json.load(open(os.path.join(folder, f), encoding="utf-8")).get("made") == day for f in os.listdir(folder) if f.endswith(".json"))


def main():
    if "--stills" in sys.argv:
        print(preview(sys.argv[sys.argv.index("--stills") + 1]))
        return
    if "--check" in sys.argv:
        wrong = 0
        for pid in scripts():
            try:
                dur, bad = preview(pid, sheet="--sheet" in sys.argv)
            except RuntimeError as e:
                dur, bad = 0, [str(e)]
            wrong += bool(bad)
            print(pid, dur, "s", "OK" if not bad else "\n   " + "\n   ".join(sorted(set(bad))[:12]), flush=True)
        sys.exit(1 if wrong else 0)
    done = {q["id"] for q in rows(QUEUE)}
    posted = {q["id"] for q in rows(os.path.join(H, "..", "posted_instagram.csv"))}
    waiting, todo = len(done - posted), [p for p in scripts() if p not in done]
    print(f"Python reels: {waiting} ready, {len(todo)} scripts left", flush=True)
    if made_on(today()) >= A_DAY or not todo:
        return print("Nothing to make now")
    try:
        make(todo[0])
    except RuntimeError as e:
        print(f"{todo[0]} not made: {e}", flush=True)
        if "quota" not in str(e) or waiting < 2:    # a red run = GitHub mails the owner
            sys.exit(1)


if __name__ == "__main__":
    sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scheduler"))
    import clean
    clean.install()     # no links in the public log
    main()

"""Health checks + safe auto-fixes for the posting / generating setup."""

import base64
import csv
import io
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GEN = os.path.join(ROOT, "generator")
REPO = os.environ.get("GITHUB_REPOSITORY", "yavnish3/sql_daily_bot")
YT_REPO = "yavnish3/sql_daily_bot"  # YouTube moved into this repo on 2026-12-22
GH = "https://api.github.com"
IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime.now(timezone.utc)
STATE = os.path.join(HERE, "watchdog_state.json")
REPORT = os.path.join(HERE, "watchdog_report.md")
HEALTH = os.path.join(HERE, "model_health.json")
LOOPS = {}  # no self-restarting loops any more (see check_loops)
TEXT_MODELS = ["gemini-3-flash-preview", "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.1-flash-lite"]
TAG_WORDS = ("excited", "playful", "energetic", "teasing", "confident", "laughs")

problems, fixes, oks = [], [], []


def bad(msg):
    from clean import clean
    msg = clean(msg)    # goes into a public file and a public issue
    problems.append(msg)
    print("PROBLEM:", msg, flush=True)


def fixed(msg):
    fixes.append(msg)
    print("FIXED:", msg, flush=True)


def ok(msg):
    oks.append(msg)
    print("ok:", msg, flush=True)


def gh_headers():
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    return {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"} if tok else {}


def gh_get(path, repo=REPO, **params):
    r = requests.get(f"{GH}/repos/{repo}/{path}", headers=gh_headers(), params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def read_csv(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def media():
    base = os.environ.get("MEDIA_BASE_URL", "").rstrip("/")
    return base, base.rsplit("/", 1)[-1] if base else ""


def cld_auth():
    k, s = os.environ.get("CLOUDINARY_API_KEY"), os.environ.get("CLOUDINARY_API_SECRET")
    return (k, s) if k and s else None


def gemini_keys():
    names = ["GEMINI_API_KEY"] + [f"GEMINI_API_KEY_{i}" for i in range(2, 10)]
    keys = [os.environ.get(n, "").strip() for n in names]
    keys += [k.strip() for k in os.environ.get("GEMINI_API_KEYS", "").split(",")]
    return list(dict.fromkeys(k for k in keys if k))


# ---------------------------------------------------------------- 1. loops alive (+ restart)

def check_loops():
    """Since 2026-12-21 (test_in_up was blocked by GitHub for its self-restarting loops) nothing runs as a loop:
    cron-job.org starts each short run at its time. The watchdog must never start workflows itself."""
    ok("no loops to check: runs are started by cron-job.org (posting freshness is checked below)")


# ---------------------------------------------------------------- 2. recent workflow failures

FIXED_UNTIL = "2026-11-29T02:00"  # failures before this were the fix_queue.json Save bug (fixed): not reported


def check_failures():
    try:
        runs = gh_get("actions/runs", per_page=30)["workflow_runs"]
    except requests.RequestException as e:
        bad(f"could not read workflow runs ({e})")
        return
    day = [r for r in runs if NOW - datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) < timedelta(hours=24)]
    failed = [r for r in day if r["conclusion"] in ("failure", "timed_out", "startup_failure")
              and r["created_at"] > FIXED_UNTIL]
    if failed:
        names = sorted({r["name"] for r in failed})  # stable text: names + counts (the counts are ignored for mails)
        bad("failed runs in the last 24 h: " + ", ".join(f"{n} x{sum(r['name'] == n for r in failed)}" for n in names)
            + f" (latest {max(r['created_at'] for r in failed)[:16]})")
    else:
        ok("no failed runs in the last 24 h")


# ---------------------------------------------------------------- 3. posting freshness

def last_time(rows, col="posted_at"):
    ts = [datetime.fromisoformat(r[col]) for r in rows if r.get(col)]
    ts = [t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in ts]
    return max(ts) if ts else None


def after_pause(t):
    """The user can stop all posting for a day on Telegram ("aaj band"): the time counts from the end of that."""
    from tg import load as telegram, paused
    end = telegram().get("paused_until")
    if t and paused():
        return NOW
    return max(t, min(NOW, datetime.fromisoformat(end))) if t and end else t


def check_posting():
    # since 2026-12-24 quick reels at 07:00 + 21:00, full reels + carousels at 09:00 + 23:00 (longest gap 12 h):
    # any reel (full or quick) <= 17 h apart, carousels <= 23 h apart
    for name, paths, limit in (("Reel", ("posted.csv", "posted_quick.csv"), 17.0), ("Carousel", ("posted_posts.csv",), 23.0)):
        rows, dup = [], []
        for path in paths:
            part = read_csv(os.path.join(HERE, path)) if os.path.exists(os.path.join(HERE, path)) else []
            ids = [r["id"] for r in part]
            dup += sorted({i for i in ids if ids.count(i) > 1})
            rows += part
        t = after_pause(last_time(rows))
        if dup:
            bad(f"{name}s posted more than once: {dup}")
        if name == "Carousel":  # user 2026-12-22: no new carousels from SQL200; when SQL163-199 are all up, that is normal
            car = json.load(open(os.path.join(HERE, "carousels.json"), encoding="utf-8"))
            if not [p for p in car if p not in {r["id"] for r in rows}]:
                ok("all carousels posted (no new carousels since SQL200, by design)")
                continue
        if not t:
            bad(f"no {name.lower()} posted yet")
        elif NOW - t > timedelta(hours=limit):
            bad(f"last {name.lower()} was posted {(NOW - t).total_seconds() / 3600:.1f} h ago (expected every <= {limit - 1} h)")
        else:
            ok(f"last {name.lower()} {(NOW - t).total_seconds() / 3600:.1f} h ago ({len(rows)} posted)")
    try:
        txt = requests.get(f"https://raw.githubusercontent.com/{YT_REPO}/main/yt/yt_posted.csv",
                           params={"t": int(time.time())}, timeout=30).text
        rows = list(csv.DictReader(io.StringIO(txt)))
        t = after_pause(last_time(rows))
        if t and NOW - t > timedelta(hours=10):      # none between 21:00 and 06:00 IST
            bad(f"last YouTube Short was {(NOW - t).total_seconds() / 3600:.1f} h ago (expected every 5 h, 9 h at night)")
        elif t:
            ok(f"last YouTube Short {(NOW - t).total_seconds() / 3600:.1f} h ago ({len(rows)} uploaded)")
        log = requests.get(f"https://raw.githubusercontent.com/{YT_REPO}/main/yt/last_run.log",
                           params={"t": int(time.time())}, timeout=30).text
        m = re.search(r"exit code: (\d+)", log)
        if m and m.group(1) not in ("0", "3"):
            bad(f"last YouTube run failed (exit {m.group(1)}): {log.strip().splitlines()[-1][:150]}")
        if "missing secrets: none" not in log and "missing secrets" in log:
            bad("YouTube loop reports missing secrets: " + re.search(r"missing secrets: (.*)", log).group(1)[:120])
    except (requests.RequestException, AttributeError) as e:
        bad(f"could not read YouTube status ({e})")


# ---------------------------------------------------------------- 4. queues + media on Cloudinary

def head(url):
    try:
        return requests.head(url, timeout=30, allow_redirects=True).ok
    except requests.RequestException:
        return False


def check_queues():
    base, _ = media()
    if not base:
        bad("MEDIA_BASE_URL not set: media checks skipped")
        return
    reels = read_csv(os.path.join(HERE, "sql_reel_posts.csv"))
    posted = {r["id"] for r in read_csv(os.path.join(HERE, "posted.csv"))}
    todo = [r["id"] for r in reels if r["id"] not in posted]
    from post_next import classic_order  # 23:00 follows classic_order.txt, 09:00 the TYP reels
    place = classic_order()
    todo.sort(key=lambda p: (not p.startswith("TYP"), place.get(p, len(place)), p))
    todo_next = [p for p in todo if p.startswith("TYP")][:2] + [p for p in todo if not p.startswith("TYP")][:4]
    missing = [p for p in todo_next if not head(f"{base}/video/upload/insta/reel/{p}.mp4")]
    if missing:
        bad(f"next reels have no video on Cloudinary: {missing}")
    else:
        ok(f"next reels have videos ({len(todo)} queued)")
    if len(todo) < 3:
        bad(f"only {len(todo)} reels left in the queue")
    car = json.load(open(os.path.join(HERE, "carousels.json"), encoding="utf-8"))
    cposted = {r["id"] for r in read_csv(os.path.join(HERE, "posted_posts.csv"))}
    ctodo = [p for p in sorted(car) if p not in cposted]
    cmiss = [p for p in ctodo[:3]
             if not head(f"{base}/image/upload/insta/post/{p}/{car[p]['slides'][0]}")]
    if cmiss:
        bad(f"next carousels have no slides on Cloudinary: {cmiss}")
    else:
        ok(f"next carousels have slides ({len(ctodo)} queued)")
    # no "few carousels left" alarm: since 2026-12-22 the carousel queue is meant to run out (no new ones from SQL200)
    qpath = os.path.join(HERE, "quick_posts.csv")  # quick reels (10-15 s): next ones need their video
    if os.path.exists(qpath):
        qposted = {r["id"] for r in read_csv(os.path.join(HERE, "posted_quick.csv"))}
        qtodo = [r["id"] for r in read_csv(qpath) if r["id"] not in qposted]
        qmiss = [p for p in qtodo[:3] if not head(f"{base}/video/upload/insta/quick/{p}.mp4")]
        if qmiss:
            bad(f"next quick reels have no video on Cloudinary: {qmiss}")
        else:
            ok(f"next quick reels have videos ({len(qtodo)} queued)")


# ---------------------------------------------------------------- 5. AI model health -> model order for the generator

def check_models():
    # Gemini is not pinged (it would spend the generator's free quota); the generator already moves on to the next
    # model / Groq / GitHub Models when one is busy. Only the Groq backup is checked.
    ok("Gemini not pinged by the watchdog (saves quota)")
    gk = os.environ.get("GROQ_API_KEY")
    if gk:
        try:
            r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {gk}"},
                              timeout=40, json={"model": "openai/gpt-oss-120b", "max_completion_tokens": 50,
                                                "reasoning_effort": "low", "messages": [{"role": "user", "content": "ok"}]})
            (ok if r.ok else bad)(f"Groq backup {'answers' if r.ok else 'fails: ' + str(r.status_code)}")
        except requests.RequestException as e:
            bad(f"Groq backup unreachable ({e})")


# ---------------------------------------------------------------- 6. Instagram token, Cloudinary usage

def check_accounts():
    uid, tok = os.environ.get("IG_USER_ID"), os.environ.get("IG_ACCESS_TOKEN")
    if uid and tok:
        try:
            r = requests.get(f"https://graph.facebook.com/v23.0/{uid}", params={"fields": "username", "access_token": tok},
                             timeout=30)
            if r.ok:
                ok(f"Instagram token works (@{r.json().get('username')})")
            else:
                bad(f"Instagram token problem: {r.text[:160]}")
        except requests.RequestException as e:
            bad(f"Instagram API unreachable ({e})")
    auth = cld_auth()
    _, cloud = media()
    if auth and cloud:
        try:
            u = requests.get(f"https://api.cloudinary.com/v1_1/{cloud}/usage", auth=auth, timeout=30).json()
            used, lim = u.get("credits", {}).get("usage", 0), u.get("credits", {}).get("limit", 25) or 25
            (bad if used / lim > 0.8 else ok)(f"Cloudinary credits {used}/{lim}")
        except (requests.RequestException, ValueError) as e:
            bad(f"Cloudinary usage unreadable ({e})")


# ---------------------------------------------------------------- 7. QA of new AI posts (+ regenerate bad reels)

def voice_problem(heard, script_words):
    """Whisper may translate Hinglish or switch script, so only two robust checks: a spoken audio-tag word
    (not said by the script itself) and an (almost) silent voice."""
    hw = words(heard)
    leak = [t for t in TAG_WORDS if t in hw and t not in script_words]
    if leak:
        return f"voice reads audio tags aloud ({leak})"
    if len((heard or "").split()) < 40:
        return f"voice too short / silent ({len((heard or '').split())} words heard)"
    return None


class _Audio:
    def __init__(self, content):
        self.content = content


def transcribe(mp3, skip=0):
    """mp3 = the audio bytes (made locally from the reel); a URL still works."""
    if isinstance(mp3, (bytes, bytearray)):
        audio = _Audio(bytes(mp3))
    else:
        try:
            audio = requests.get(mp3, timeout=120)
            audio.raise_for_status()
        except requests.RequestException:
            return None
    if os.environ.get("GROQ_API_KEY"):  # Groq Whisper first (no Gemini quota); 2nd look = a different Whisper
        try:
            r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=120,
                              headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
                              files={"file": ("voice.mp3", audio.content, "audio/mpeg")},
                              data={"model": "whisper-large-v3", "temperature": "0.2" if skip else "0"})  # no prompt:
            # a prompt once made Whisper return a few made-up words (would look like a silent voice)
            if r.ok and r.json().get("text", "").strip():
                return r.json()["text"]
        except requests.RequestException:
            pass
    return None  # Groq only: no transcript means no voice verdict (never a false 'silent')


FIXQ = os.path.join(HERE, "fix_queue.json")


def queue_fix(kind, pid):
    try:
        q = json.load(open(FIXQ, encoding="utf-8"))
    except (OSError, ValueError):
        q = {"carousels": [], "reels": []}
    if pid not in q.setdefault(kind, []):
        q[kind].append(pid)
    json.dump(q, open(FIXQ, "w", encoding="utf-8"), indent=1)


def vision_bad(images, what, skip=0):
    """Groq vision (no Gemini quota): returns {index: reason} for images with broken layout, None if no answer.
    skip > 0 = the confirming second look (different temperature)."""
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None
    ask = (f"These are {what}. Check ONLY layout defects: text overlapping other text or a sticker/box, "
           "text cut off at an edge or inside its box, or text going outside the frame. Ignore style, colours, "
           'emojis and intentional decorations. Answer ONLY JSON: {"bad": [{"image": <number>, "why": "<short>"}]} '
           "(empty list if all fine). Image numbers start at the given first number.")
    out = {}
    for start in range(0, len(images), 5):  # Groq takes up to 5 images per request
        chunk = images[start:start + 5]
        content = [{"type": "text", "text": ask + f" First image number: {start + 1}."}]
        for data in chunk:
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data).decode()}})
        ans = None
        for attempt in range(4):
            try:
                r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=120,
                                  headers={"Authorization": "Bearer " + key},
                                  json={"model": "qwen/qwen3.8-27b", "temperature": 0.2 if skip else 0,
                                        "response_format": {"type": "json_object"},
                                        "messages": [{"role": "user", "content": content}]})
                if r.ok:
                    ans = json.loads(r.json()["choices"][0]["message"]["content"])
                    break
                time.sleep(min(30, float(r.headers.get("retry-after", 0) or 0) + 5 * (attempt + 1)))
            except (requests.RequestException, KeyError, IndexError, ValueError):
                pass
        if ans is None:
            return None
        for x in ans.get("bad", []):
            n = int(x["image"]) if str(x.get("image", "")).isdigit() else 0
            if start < n <= start + len(chunk):
                out[n] = x.get("why", "")
    return out


def fetch(url):
    try:
        r = requests.get(url, timeout=60)
        return r.content if r.ok else None
    except requests.RequestException:
        return None


# Cloudinary bills every derived file (w_540 copies, so_ video frames, .mp3 audio per second) as transformations.
# Since 2026-12-13 the watchdog downloads the ORIGINAL files once and makes frames / audio / small copies itself
# with ffmpeg (only plain bandwidth on Cloudinary).
_VIDEOS = {}


def ffmpeg_ok():
    import shutil
    return bool(shutil.which("ffmpeg"))


def ff(args, data=None):
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], input=data, capture_output=True, timeout=180)
        return r.stdout if r.returncode == 0 and r.stdout else None
    except (OSError, subprocess.SubprocessError):
        return None


def reel_file(base, pid):
    """The reel's original mp4 on disk (downloaded once per run), or None."""
    if pid not in _VIDEOS:
        _VIDEOS[pid] = None
        data = fetch(f"{base}/video/upload/insta/reel/{pid}.mp4")
        if data:
            path = os.path.join("/tmp", f"wd_{pid}.mp4")
            open(path, "wb").write(data)
            _VIDEOS[pid] = path
    return _VIDEOS[pid]


def reel_audio(base, pid):
    path = reel_file(base, pid) if ffmpeg_ok() else None
    return ff(["-i", path, "-vn", "-ac", "1", "-b:a", "64k", "-f", "mp3", "pipe:1"]) if path else None


def reel_frame(base, pid, t):
    path = reel_file(base, pid) if ffmpeg_ok() else None
    return ff(["-ss", str(t), "-i", path, "-frames:v", "1", "-vf", "scale=540:-2", "-f", "mjpeg", "pipe:1"]) if path else None


def small_jpg(data):
    """A 540 px jpg of an original slide (for the vision model)."""
    if not data or not ffmpeg_ok():
        return data
    return ff(["-i", "pipe:0", "-vf", "scale=540:-2", "-f", "mjpeg", "pipe:1"], data) or data


def settled_times(pid):
    """65% into each beat: the visual is fully on screen and no swipe transition is running."""
    try:
        sc = json.load(open(os.path.join(GEN, "content", "reels", f"{pid}.json"), encoding="utf-8"))
        return [round(a + 0.65 * (z - a), 2) for a, z in sc.get("beat_times", []) if z - a > 1.5]
    except (OSError, ValueError):
        return []


def check_visuals(base, pid, n_slides, reel_len, carousel_posted, reel_posted):
    """Carousel slides + reel frames: layout defects confirmed by two looks -> queue a re-render / rebuild."""
    slides = [small_jpg(fetch(f"{base}/image/upload/insta/post/{pid}/{k:02d}.jpg")) for k in range(1, n_slides + 1)]
    slides = [s for s in slides if s]
    if n_slides and len(slides) == n_slides:
        first = vision_bad(slides, "the 10 slides of an Instagram carousel post")
        if first:
            idx = sorted(first)
            again = vision_bad([slides[i - 1] for i in idx if 0 < i <= len(slides)], "Instagram carousel slides", skip=2)
            if again:
                why = "; ".join(f"slide {i}: {first[i]}" for i in idx)
                if carousel_posted:
                    bad(f"{pid}: carousel layout problem ({why}) - already posted")
                else:
                    queue_fix("carousels", pid)
                    fixed(f"{pid}: carousel layout problem ({why}) -> queued for re-render in the next Generate run")
                    return False
            else:
                print(f"{pid}: carousel layout doubt not confirmed - ignored ({first})", flush=True)
    if reel_len and not reel_posted:
        times = settled_times(pid)
        frames = [reel_frame(base, pid, t) for t in times]
        frames = [f for f in frames if f]
        if times and len(frames) >= len(times) - 1:
            first = vision_bad(frames, "frames of a vertical Instagram reel (captions at the bottom are expected)")
            if first:
                idx = sorted(first)
                again = vision_bad([frames[i - 1] for i in idx if 0 < i <= len(frames)], "reel frames", skip=2)
                if again:
                    drop_reel_from_queue(pid, "reel frames have overlapping / cut-off text (" +
                                         "; ".join(f"{times[i - 1]}s: {first[i]}" for i in idx if 0 < i <= len(times)) + ")")
                    return False
                print(f"{pid}: reel layout doubt not confirmed - ignored ({first})", flush=True)
    return True


def words(t):
    return re.findall(r"[a-z0-9]+", (t or "").lower())


KEEP = os.path.join(HERE, "keep_reels.txt")  # reels the user checked by eye: never dropped, only reported
DROPPED = os.path.join(HERE, "dropped_reels.json")


def restore_kept():
    """A reel the watchdog dropped but the user listed in keep_reels.txt goes back into the queue."""
    try:
        keep = set(re.findall(r"SQL\d{3}", open(KEEP, encoding="utf-8").read().upper()))
        dropped = json.load(open(DROPPED, encoding="utf-8"))
    except (OSError, ValueError):
        return
    path = os.path.join(HERE, "sql_reel_posts.csv")
    rows = read_csv(path)
    have = {r["id"] for r in rows}
    with open(path, encoding="utf-8-sig") as f:
        fields = next(csv.reader(f))
    back = [pid for pid in sorted(keep & set(dropped)) if pid not in have and dropped[pid]]
    if not back:
        return
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=fields).writerows(dropped[pid] for pid in back)
    for pid in back:
        dropped.pop(pid)
        fixed(f"{pid}: back in the reel queue (listed in keep_reels.txt)")
    json.dump(dropped, open(DROPPED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def drop_reel_from_queue(pid, why):
    """Remove an unposted reel from the queue so the next Generate run rebuilds it (max 3 tries)."""
    try:
        keep = set(re.findall(r"SQL\d{3}", open(KEEP, encoding="utf-8").read().upper()))
    except OSError:
        keep = set()
    if pid in keep:
        return bad(f"{pid}: {why} - kept (listed in keep_reels.txt)")
    path = os.path.join(GEN, "content", f"{pid}.json")
    try:
        c = json.load(open(path, encoding="utf-8"))
    except OSError:
        return bad(f"{pid}: {why} (no content file, cannot rebuild)")
    tries = c.get("reel_tries", 1)
    if tries >= 3:
        return bad(f"{pid}: {why} - already rebuilt {tries} times, leaving it")
    rows = read_csv(os.path.join(HERE, "sql_reel_posts.csv"))
    with open(os.path.join(HERE, "sql_reel_posts.csv"), encoding="utf-8-sig") as f:
        fields = next(csv.reader(f))
    with open(os.path.join(HERE, "sql_reel_posts.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(r for r in rows if r["id"] != pid)
    dropped = {}
    try:
        dropped = json.load(open(DROPPED, encoding="utf-8"))
    except (OSError, ValueError):
        pass
    dropped[pid] = next((r for r in rows if r["id"] == pid), None)  # kept so keep_reels.txt can bring it back
    json.dump(dropped, open(DROPPED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    c["reel_tries"] = tries + 1
    json.dump(c, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    fixed(f"{pid}: {why} -> removed from the reel queue; the next Generate run rebuilds it (try {tries + 1}/3)")


def reel_sig(content, pid):
    """Fingerprint of a reel version: a rebuilt reel has a new script, so it counts as a new reel."""
    import hashlib
    path = os.path.join(content, "reels", f"{pid}.json")
    try:
        return pid + ":" + hashlib.sha1(open(path, "rb").read()).hexdigest()[:12]
    except OSError:
        return pid + ":none"


def qa_posts(state):
    base, cloud = media()
    auth = cld_auth()
    if not (base and auth):
        return bad("Cloudinary not configured: post QA skipped")
    content = os.path.join(GEN, "content")
    ids = sorted(f[:-5] for f in os.listdir(content) if re.fullmatch(r"SQL\d{3}\.json", f) and int(f[3:6]) >= 82)
    posted = {r["id"] for r in read_csv(os.path.join(HERE, "posted.csv"))}
    queued = {r["id"] for r in read_csv(os.path.join(HERE, "sql_reel_posts.csv"))}
    # each reel version is checked ONCE, right after it is made (pass or fail); reels that existed before this
    # rule are taken as seen without a check
    if "qa_seen" not in state:
        state["qa_seen"] = sorted(reel_sig(content, p) for p in ids if p in queued)
        return ok("post QA: existing reels marked as seen; only newly made reels get checked from now on")
    seen = set(state["qa_seen"])
    for pid in [p for p in ids if p in queued and reel_sig(content, p) not in seen][-3:]:
        seen.add(reel_sig(content, pid))  # pass or fail: this version is not checked again
        c = json.load(open(os.path.join(content, f"{pid}.json"), encoding="utf-8"))
        issues = []
        cap = c.get("caption", "")
        if re.search(r"Part\s*\d+\s*/\s*81", cap) and int(pid[3:]) > 81:
            issues.append("caption says /81")
        if len(re.findall(r"#\w+", cap)) > 30:
            issues.append("more than 30 hashtags")
        if c.get("next") and c["next"].strip().lower() == c.get("topic", "").strip().lower():
            issues.append("next topic equals this topic")
        slides_ok = int(pid[3:]) >= 200 or (head(f"{base}/image/upload/insta/post/{pid}/01.jpg") and
                                            head(f"{base}/image/upload/insta/post/{pid}/10.jpg"))
        if not slides_ok:
            issues.append("carousel slides missing on Cloudinary")
        if pid not in queued:
            issues.append("reel not in the queue yet (Generate will retry)")
            print(f"{pid}: " + "; ".join(issues), flush=True)
            if [i for i in issues if not i.startswith("reel not in")]:
                bad(f"{pid}: " + "; ".join(issues))
            continue
        try:
            info = requests.get(f"https://api.cloudinary.com/v1_1/{cloud}/resources/video/upload/insta/reel/{pid}",
                                params={"media_metadata": "true"}, auth=auth, timeout=30).json()
        except (requests.RequestException, ValueError):
            info = {}
        dur = info.get("duration") or 0
        reel_bad = None
        if not info.get("public_id"):
            if not head(f"{base}/video/upload/insta/reel/{pid}.mp4"):
                reel_bad = "reel video missing on Cloudinary"
            else:
                issues.append("could not read reel info from Cloudinary")
        elif not dur:
            issues.append("Cloudinary did not report the reel length")
        elif not 20 <= dur <= 95:
            reel_bad = f"reel length {dur:.0f}s"
        elif (info.get("width"), info.get("height")) != (1080, 1920):
            issues.append(f"reel size {info.get('width')}x{info.get('height')}")
        if not reel_bad:
            script_path = os.path.join(content, "reels", f"{pid}.json")
            sw = set()
            if os.path.exists(script_path):
                sc = json.load(open(script_path, encoding="utf-8"))
                if sc.get("voice", "gemini") != "gemini" and pid not in posted:
                    issues.append(f"reel uses the backup voice ({sc['voice']}), not Gemini Laomedeia")
                sw = set(words(" ".join(b.get("say", "") for b in sc.get("beats", []))))
            url = reel_audio(base, pid)  # made locally with ffmpeg (no Cloudinary audio transformation)
            heard = transcribe(url) if url else None
            if heard:
                first = voice_problem(heard, sw)
                if first:  # transcription can hallucinate: act only if a second, different transcription agrees
                    again = transcribe(url, skip=3)
                    second = voice_problem(again, sw) if again else None
                    if second:
                        reel_bad = first
                    else:
                        print(f"{pid}: '{first}' not confirmed by a second transcription - ignored", flush=True)
            if not cover_ok(base, pid):
                issues.append("reel cover missing")
        cposted = pid in {r["id"] for r in read_csv(os.path.join(HERE, "posted_posts.csv"))}
        if not reel_bad and slides_ok:
            if not check_visuals(base, pid, 10 if int(pid[3:]) < 200 else 0, dur if pid in queued else 0, cposted, pid in posted):
                issues.append("layout problem queued for a fix")
        if reel_bad:
            if pid in posted:
                bad(f"{pid}: {reel_bad} (already posted, cannot fix)")
            else:
                drop_reel_from_queue(pid, reel_bad)
        if issues:
            bad(f"{pid}: " + "; ".join(issues))
        if not reel_bad and not issues:
            ok(f"{pid} QA passed ({c.get('topic')}, reel {dur:.0f}s)")
    state["qa_seen"] = sorted(seen)


def cover_ok(base, pid):
    return head(f"{base}/image/upload/insta/thumbnails/{pid}.jpg")


# ---------------------------------------------------------------- 8. topic repeats

def check_stock():
    """user 2026-12-24: mail when the main reels run low - reels made but not posted yet, and new questions left in
    generator/interview_bank.json (main reels are made only from that list)."""
    gen = os.path.join(HERE, "..", "generator")
    posted = {r["id"] for r in read_csv(os.path.join(HERE, "posted.csv"))}
    left = [r["id"] for r in read_csv(os.path.join(HERE, "sql_reel_posts.csv")) if r["id"] not in posted]
    if not left:
        bad("Main reel stock is EMPTY: the 09:00 / 23:00 slots upload nothing until new main reels are made "
            "(add questions to generator/interview_bank.json)")
    elif len(left) <= 4:
        bad(f"Main reel stock is low: only {len(left)} reels left to upload (~{max(1, len(left) // 2)} days) - "
            "add questions to generator/interview_bank.json")
    else:
        ok(f"main reel stock: {len(left)} reels to upload (~{len(left) // 2} days)")
    try:  # the new-type reels of the 09:00 slot (user 2026-12-25)
        types = json.load(open(os.path.join(gen, "type_bank.json"), encoding="utf-8"))
        t_open = [t["id"] for t in types if t["id"] not in posted]
        (bad if len(t_open) <= 2 else ok)(f"new-type reels (09:00): {len(t_open)} questions not posted yet"
                                          + (" - add more to generator/type_bank.json" if len(t_open) <= 2 else ""))
    except (OSError, ValueError, KeyError):
        pass
    try:  # the quick reels with a Hinglish voice (user 2026-12-29), 2 a day
        qdir = os.path.join(gen, "content", "quick")
        made = [json.load(open(os.path.join(qdir, x), encoding="utf-8")) for x in os.listdir(qdir) if x.startswith("QUK")]
        made = {x.get("topic") for x in made if x.get("voice")}
        q_open = [t for t in json.load(open(os.path.join(gen, "quick", "voice_bank.json"), encoding="utf-8")) if t["topic"] not in made]
        (bad if len(q_open) <= 4 else ok)(f"quick reels with a voice: {len(q_open)} questions left to make"
                                          + (" - add more to generator/quick/voice_bank.json" if len(q_open) <= 4 else ""))
    except (OSError, ValueError, KeyError):
        pass
    try:
        bank = json.load(open(os.path.join(gen, "interview_bank.json"), encoding="utf-8"))
    except (OSError, ValueError):
        bank = []
    done = {r.get("topic", "").strip().lower() for r in read_csv(os.path.join(gen, "topics.csv"))}
    new = [q["topic"] for q in bank if q.get("topic", "").strip().lower() not in done]
    if not new:
        bad("interview_bank.json has NO new question left: no new main reels are being made - add questions")
    elif len(new) <= 3:
        bad(f"interview_bank.json: only {len(new)} new questions left ({', '.join(new)}) - add more questions")
    else:
        ok(f"interview bank: {len(new)} new questions left")


def check_topics():
    rows = read_csv(os.path.join(GEN, "topics.csv"))
    names = [r["topic"].strip().lower() for r in rows]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        bad(f"topics repeated: {dup}")
    else:
        ok(f"{len(rows)} topics, no exact repeats")


# ---------------------------------------------------------------- report

def report(state):
    stamp = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    lines = [f"# Watchdog report - {stamp}", "",
             f"**{len(problems)} problem(s), {len(fixes)} auto-fix(es), {len(oks)} ok**", ""]
    if fixes:
        lines += ["## Auto-fixed"] + [f"- {x}" for x in fixes] + [""]
    if problems:
        lines += ["## Needs attention"] + [f"- {x}" for x in problems] + [""]
    lines += ["## OK"] + [f"- {x}" for x in oks] + [""]
    open(REPORT, "w", encoding="utf-8").write("\n".join(lines))
    state["last_run"] = stamp
    json.dump(state, open(STATE, "w", encoding="utf-8"), indent=1)
    # e-mail only for something NEW: GitHub mails every issue comment, so the same old problem is not re-posted
    norm = lambda x: re.sub(r"[\d:.\-T]+", "#", x)
    # auto-fixes need nothing from the user: they go in the report only; mail = a NEW problem the watchdog can't fix
    new = [x for x in problems if norm(x) not in set(state.get("notified", []))]
    state["notified"] = sorted({norm(x) for x in problems})
    json.dump(state, open(STATE, "w", encoding="utf-8"), indent=1)
    if not gh_headers():
        return
    try:
        issues = requests.get(f"{GH}/repos/{REPO}/issues", headers=gh_headers(),
                              params={"state": "open", "labels": "watchdog"}, timeout=30).json()
        issue = issues[0]["number"] if isinstance(issues, list) and issues else None
        if new:
            body = "\n".join(lines) + ("\n\n_Video theek lagi? `scheduler/keep_reels.txt` mein uska ID (jaise SQL098) "
                                       "likh do - watchdog use phir kabhi nahi hatayega._")
            if issue:
                requests.post(f"{GH}/repos/{REPO}/issues/{issue}/comments", headers=gh_headers(),
                              json={"body": body}, timeout=30)
            else:
                requests.post(f"{GH}/repos/{REPO}/issues", headers=gh_headers(), timeout=30,
                              json={"title": "🚨 Watchdog: needs attention", "body": body, "labels": ["watchdog"]})
        elif not problems and issue:  # everything fine again: one last comment, then close
            requests.post(f"{GH}/repos/{REPO}/issues/{issue}/comments", headers=gh_headers(),
                          json={"body": f"✅ All fine again ({stamp}). Closing."}, timeout=30)
            requests.patch(f"{GH}/repos/{REPO}/issues/{issue}", headers=gh_headers(),
                           json={"state": "closed"}, timeout=30)
    except (requests.RequestException, ValueError, KeyError) as e:
        print("could not update the issue:", e)


def save():
    files = ["scheduler/watchdog_report.md", "scheduler/watchdog_state.json", "scheduler/model_health.json",
             "scheduler/fix_queue.json", "scheduler/dropped_reels.json",
             "scheduler/sql_reel_posts.csv", "generator/content"]
    files = [f for f in files if os.path.exists(os.path.join(ROOT, f))]  # one missing path makes git add fail
    subprocess.run(["git", "add", *files], cwd=ROOT)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return
    subprocess.run(["git", "commit", "-q", "-m", "Watchdog report"], cwd=ROOT)
    for _ in range(5):
        if subprocess.run(["git", "pull", "-q", "--rebase"], cwd=ROOT).returncode == 0 and \
                subprocess.run(["git", "push", "-q"], cwd=ROOT).returncode == 0:
            return
        time.sleep(10)
    print("could not push the watchdog report")


def main():
    state = load_state()
    for check in (restore_kept, check_loops, check_failures, check_posting, check_queues, check_models, check_accounts,
                  lambda: qa_posts(state), check_topics, check_stock):
        try:
            check()
        except Exception as e:  # noqa: BLE001 - one broken check must not stop the others
            bad(f"check {getattr(check, '__name__', 'qa')} crashed: {type(e).__name__}: {e}")
    report(state)
    print(f"\n{len(problems)} problems, {len(fixes)} fixes, {len(oks)} ok", flush=True)
    if "--no-save" not in sys.argv:
        save()


if __name__ == "__main__":
    import clean
    clean.install()     # no links in the public log
    main()

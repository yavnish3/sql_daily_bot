"""Private Telegram bot of the user (2026-12-31): every new reel as a video with OK / Nahi buttons, links after a post, problems, a daily summary.

    python tg.py          one short pass, run by telegram.yml after another workflow has finished; then exit
    stopped()             ids that the user stopped; asked by post_next.py, post_slot.py, python_series/post.py, yt/upload_next.py, generate.py

Buttons: a small Cloudflare worker (not in this repo) answers a press at once, asks "sach mein?" before a stop and remembers it. The runs ask it
just before they post. It also answers "status", stops the whole day ("aaj band"), keeps ideas, and every 30 minutes looks for new Instagram comments and
posts the user's answers to them.
If it does not answer, the stops saved by the last pass count. No answer from the user = the reel goes up in its turn.
A problem with Telegram never stops a post. The repo is public: no chat id, token or video link in the state file or in the log
(the address of every Telegram call holds the token, so errors are printed by name only)."""
import csv
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE = os.path.join(HERE, "telegram_state.json")   # written only by telegram.yml: known, sent, stopped, pause, posted, runs, alerts, hits, week, summary
IST = timezone(timedelta(hours=5, minutes=30))
SLOTS = {7: "QUK", 9: "TYP", 13: "PYT", 21: "QUK", 22: "PYT", 23: "SQL"}     # IST hours of the uploads (post_slot.py, python_reel.yml)
RUNS = ("Generate", "Post slot", "Post reel", "YouTube upload", "Python reel", "Python make")     # the same list as in telegram.yml
KIND = {"QUK": "⚡ Quick", "TYP": "🎯 Challenge", "SQL": "📚 Classic", "SPL": "⭐ Special", "PYT": "🐍 Python"}
FOLDER = {"QUK": "insta/quick", "PYT": "python/reel"}
HOLD = 8 * 3600     # YouTube takes a new reel this long after the user got it, or right after the OK (user 2026-12-31)
LEVELS = (1000, 5000, 10000, 50000, 100000)
MAX_NEW = 5         # videos in one pass; the rest comes with the next one
ID = r"(?:QUK|TYP|SQL|SPL|PYT)\d{3,4}"


# ---------------------------------------------------------------- Telegram

def keys():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def call(method, timeout=60, files=None, **data):
    """The result, or None when it did not work. Never raises, never prints the address."""
    import requests
    token, _ = keys()
    data = {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in data.items() if v is not None}
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", data=data, files=files, timeout=timeout)
        j = r.json()
    except Exception as e:  # noqa: BLE001
        print(f"Telegram {method}: {type(e).__name__}", flush=True)
        return None
    if j.get("ok"):
        return j["result"]
    print(f"Telegram {method}: {j.get('error_code')} {str(j.get('description'))[:120]}", flush=True)
    return None


def say(text, quiet=False, buttons=None):
    return call("sendMessage", chat_id=keys()[1], text=text[:4000], disable_notification=quiet, link_preview_options={"is_disabled": True},
                reply_markup={"inline_keyboard": buttons} if buttons else None)


def worker(path="stops", method="GET", tries=3, body=None):
    """What the user said, id -> "ok" | "no", and pause = the end of a stopped day; None when the worker does not answer."""
    import requests
    url, key = os.environ.get("TELEGRAM_HOOK_URL", "").strip().rstrip("/"), os.environ.get("TELEGRAM_HOOK_KEY", "").strip()
    if not (url and key):
        return None
    for n in range(tries):
        try:
            r = requests.request(method, f"{url}/{path}", headers={"Authorization": f"Bearer {key}"}, timeout=15, json=body)
            if r.ok:
                return r.json() if method == "GET" else {}
            print(f"Telegram buttons: {r.status_code}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"Telegram buttons: {type(e).__name__}", flush=True)
        time.sleep(2)
    return None


# ---------------------------------------------------------------- for the posting runs

def load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def stopped():
    """Ids that must not go up. The worker does not answer = the ones saved by the last pass."""
    said = worker()
    ids = set(load().get("stopped", [])) if said is None else {p for p, w in said.items() if w == "no"}
    if ids:
        print(f"Stopped by the user: {', '.join(sorted(ids))}", flush=True)
    return ids


def paused():
    """True while the user has stopped all posting ("aaj band")."""
    said = worker()
    end = (load() if said is None else said).get("pause")
    on = bool(end) and datetime.fromisoformat(end) > datetime.now(timezone.utc)
    if on:
        print("The user has stopped all posting for today", flush=True)
    return on


def held():
    """New reels that YouTube must not take yet: the user got them less than HOLD ago and has not said OK."""
    now, said = datetime.now(timezone.utc).timestamp(), worker() or {}
    s = load()
    ids = {p for p, t in s.get("sent", {}).items() if now - t < HOLD}
    if "known" in s:        # made, but not on Telegram yet
        ids |= set(queues()) - set(s["known"])
    ids = {p for p in ids if said.get(p) != "ok"}
    if ids:
        print(f"Not on YouTube yet, the user has just got them: {', '.join(sorted(ids))}", flush=True)
    return ids


# ---------------------------------------------------------------- what the repo knows

def rows(*path):
    try:
        with open(os.path.join(ROOT, *path), encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def queues():
    """id -> topic of every reel that was made."""
    out = {r["id"].strip(): r.get("topic") or "" for r in rows("scheduler", "sql_reel_posts.csv") + rows("scheduler", "quick_posts.csv")
           + rows("python_series", "reels.csv") if r.get("id")}
    return {i: t for i, t in out.items() if re.fullmatch(ID, i)}


def instagram():
    """id -> (media id, time) of the posted reels."""
    return {r["id"]: (r["media_id"], r["posted_at"]) for r in rows("scheduler", "posted.csv") + rows("scheduler", "posted_quick.csv")
            + rows("python_series", "posted_instagram.csv") if r.get("posted_at")}


def carousels():
    return {r["id"]: (r["media_id"], r["posted_at"]) for r in rows("scheduler", "posted_posts.csv") if r.get("posted_at")}


def youtube():
    out = {}
    for r in rows("yt", "yt_posted.csv") + rows("python_series", "posted_youtube.csv"):
        out[r["id"].removesuffix("-quick")] = next((v for k, v in r.items() if k not in ("id", "posted_at")), "")
    return out


def plan(stop, now, pause="", more=()):
    """[(time, id)] of the reels that wait, in the order in which the posting runs will take them. more = ids that are not made yet."""
    sys.path.insert(0, HERE)
    from post_next import classic_order
    done, place, todo = instagram(), classic_order(), {}
    for pid in [*queues(), *more]:
        if pid not in done and pid not in stop:
            todo.setdefault("SQL" if pid[:3] == "SPL" else pid[:3], []).append(pid)
    if "PYT" in todo:       # the Python order is fixed: nothing jumps over a stopped reel
        block = {r["id"] for r in rows("python_series", "reels.csv") if r.get("ok") == "no"} | set(stop)
        first = min((p for p in block if p[:3] == "PYT" and p not in done), default=None)
        todo["PYT"] = [p for p in todo["PYT"] if first is None or p < first]
    todo = {k: sorted(ids, key=lambda p: (place.get(p, len(place)), p) if p[:3] in ("SQL", "SPL") else (0, p)) for k, ids in todo.items()}
    up = {"PYT" if p[:3] == "PYT" else "main": [] for p in done}
    for p, (_, t) in done.items():
        up["PYT" if p[:3] == "PYT" else "main"].append(datetime.fromisoformat(t).astimezone(IST))
    day, out = now.astimezone(IST).replace(minute=0, second=0, microsecond=0), []
    for n in range(400):
        for h, kind in SLOTS.items():
            at = (day + timedelta(days=n)).replace(hour=h)
            if at <= now - timedelta(minutes=30) or (pause and at < datetime.fromisoformat(pause)) or any(abs((u - at).total_seconds()) < 5400 for u in up.get("PYT" if kind == "PYT" else "main", [])):
                continue        # over, or its reel is up already
            # as in post_slot.py / post_next.pick: no quick reel -> a Classic; no Challenge -> a Classic, and the other way round
            order = {"QUK": ("QUK", "SQL", "TYP"), "TYP": ("TYP", "SQL"), "SQL": ("SQL", "TYP"), "PYT": ("PYT",)}[kind]
            k = next((k for k in order if todo.get(k)), None)
            if k:
                out.append((at, todo[k].pop(0)))
        if not any(todo.values()):
            break
    return out


def when(at, now):
    d = (at.date() - now.astimezone(IST).date()).days
    word = "aaj" if d == 0 else "kal" if d == 1 else f"{at.day} {at:%b}"
    h = at.hour % 12 or 12
    return f"{word} {'subah' if at.hour < 12 else 'dopahar' if at.hour < 16 else 'raat'} {h} baje"


# ---------------------------------------------------------------- one pass

def board(pid):
    return {"inline_keyboard": [[{"text": "✅ OK", "callback_data": f"ok:{pid}"}, {"text": "❌ Nahi, roko", "callback_data": f"no:{pid}"}]]}


def caption(pid, topic, at, now):
    kind = KIND[pid[:3]]
    turn = f"Kuch nahi dabaya to {when(at, now)} Instagram par khud jayegi." if at else "Abhi iski baari tay nahi hai."
    if pid[:3] in ("QUK", "TYP", "SQL"):
        turn += "\n⚠️ YouTube par 8 ghante baad se ja sakti hai, OK dabaya to pehle bhi."
    return f"{kind} · {pid}\n{topic}\n\n{turn}"


def read_buttons(s):
    """Keeps a copy of the stops. A reel that was thrown away is new when it is made again: its old answer is forgotten."""
    said, made, up = worker(), queues(), instagram()
    for pid in set(s["known"]) - set(made):
        if worker(f"forget?id={pid}", "POST") is not None:
            s["known"].remove(pid)
            (said or {}).pop(pid, None)
    if said is not None:
        s["pause"] = said.pop("pause", "")
        if s["pause"]:      # for the watchdog: a stop that the user wanted is no fault
            s["paused_until"] = s["pause"]
        elif s.get("paused_until") and datetime.fromisoformat(s["paused_until"]) > datetime.now(timezone.utc):
            s["paused_until"] = datetime.now(timezone.utc).isoformat()
        s["stopped"] = sorted(p for p, w in said.items() if w == "no" and p in made and p not in up)
        s["known"] = sorted(set(s["known"]) | (set(said) & set(made)))      # an answer shows that the reel was seen


def thumbnail(pid, media, video):
    """The cover under its video (user 2027-01-01). Only an extra: without it the reel still counts as sent."""
    folder = "python/thumbnails" if pid.startswith("PYT") else "insta/thumbnails"
    return call("sendPhoto", chat_id=keys()[1], photo=f"{media}/image/upload/{folder}/{pid}.jpg", caption=f"🖼 {pid} ka thumbnail",
                disable_notification=True, reply_parameters={"message_id": video["message_id"], "allow_sending_without_reply": True})


def new_reels(s, now):
    made, up = queues(), instagram()
    known = set(s["known"])
    fresh = [p for p in made if p not in known]
    turns, media = {p: at for at, p in plan(s["stopped"], now, s.get("pause"))}, os.environ.get("MEDIA_BASE_URL", "").rstrip("/")
    for pid in fresh[:MAX_NEW]:
        if pid not in up:
            url = f"{media}/video/upload/{FOLDER.get(pid[:3], 'insta/reel')}/{pid}.mp4"
            text = caption(pid, made[pid], turns.get(pid), now)
            sent = media and call("sendVideo", timeout=90, chat_id=keys()[1], video=url, caption=text, supports_streaming=True,
                                  width=1080, height=1920, reply_markup=board(pid))
            if not sent:        # Telegram takes a video by its address only up to 20 MB: then the link
                sent = call("sendMessage", chat_id=keys()[1], text=f"{text}\n\n{url if media else ''}", reply_markup=board(pid))
            if not sent:
                continue        # not known yet: again with the next pass
            if media:
                thumbnail(pid, media, sent)
            s.setdefault("sent", {})[pid] = int(now.timestamp())
            print(f"{pid}: sent", flush=True)
        known.add(pid)
    s["known"] = sorted(known)
    s["sent"] = {p: t for p, t in s.get("sent", {}).items() if now.timestamp() - t < 3 * 86400}


def graph(path, **params):
    import requests
    token = os.environ.get("IG_ACCESS_TOKEN", "")
    host = "graph.instagram.com" if token.startswith("IG") else "graph.facebook.com"
    try:
        r = requests.get(f"https://{host}/v23.0/{path}", params={**params, "access_token": token}, timeout=30)
        return r.json() if r.ok else {}
    except Exception as e:  # noqa: BLE001
        print(f"Instagram: {type(e).__name__}", flush=True)
        return {}


FEED = {}


def feed():
    """The last 100 posts in two calls: views per media id, followers. Empty when Instagram does not answer."""
    if FEED:
        return FEED
    user = os.environ.get("IG_USER_ID", "")
    me = graph(user, fields="username,followers_count")
    ask = dict(fields="id,insights.metric(views)", limit=50)
    pages = [graph(f"{user}/media", **ask)] if me.get("username") else []
    after = ((pages[0].get("paging") or {}).get("cursors") or {}).get("after") if pages else None
    pages += [graph(f"{user}/media", after=after, **ask)] if after else []
    FEED.update(ok=bool(pages and all(p.get("data") for p in pages)), followers=me.get("followers_count"), views={})
    for m in (m for p in pages for m in p.get("data") or []):
        got = (m.get("insights") or {}).get("data") or []
        if got and got[0].get("values"):
            FEED["views"][m["id"]] = got[0]["values"][0]["value"]
    return FEED


def hits(s):
    """A reel has passed 1,000 / 5,000 / ... views."""
    views, made, new = feed()["views"], queues(), {}
    first, old = "hits" not in s, s.get("hits", {})
    for pid, (media, _) in instagram().items():
        level = max((x for x in LEVELS if views.get(media, 0) >= x), default=0)
        if level > old.get(pid, 0):
            new[pid] = level
    if not feed()["ok"]:
        return
    if not new or first or say("🔥 Reel chal rahi hai!\n\n" + "\n".join(f"{p} {made.get(p, '')}: {views[instagram()[p][0]]:,} views" for p in new)):
        s["hits"] = {**old, **new}


def week(s, now):
    """With the summary of a Sunday: the best and the weakest reels of the last 7 days."""
    made, views, f = queues(), feed()["views"], feed()["followers"]
    got = sorted(((views[m], p) for p, (m, t) in instagram().items() if m in views and timedelta(days=1) <= now - datetime.fromisoformat(t) <= timedelta(days=8)), reverse=True)
    if not got:
        return
    line = lambda x: f"{x[1]} {made.get(x[1], '')}: {x[0]:,}"
    n, old = min(3, len(got) // 2 or 1), s.get("week")
    text = ["📊 Hafte ka hisaab", "", f"{len(got)} reels, kul {sum(v for v, _ in got):,} views", "", "Sabse achhi:", *map(line, got[:n]), "", "Sabse kamzor:", *map(line, got[::-1][:n])]
    if f:
        text += ["", f"👥 Followers: {f:,}" + (f" ({f - old:+,} is hafte)" if old else "")]
    if say("\n".join(text)) and f:
        s["week"] = f


def status(s, now):
    """The text for "status": the worker shows it at once, every pass writes a new one (nothing changes between two runs)."""
    up, made, today = instagram(), queues(), now.astimezone(IST).date()
    at = lambda p: datetime.fromisoformat(up[p][1]).astimezone(IST)
    done = sorted((p for p in up if at(p).date() == today), key=at)
    turns = plan(s["stopped"], now, s.get("pause"))
    left = {k: sum(p[:3] in ks for _, p in turns) for k, ks in {"⚡ Quick": ("QUK",), "🎯 Challenge": ("TYP",), "📚 Classic": ("SQL", "SPL"), "🐍 Python": ("PYT",)}.items()}
    text = ["Aaj gayi:", *([f"{at(p):%H:%M}  {p} {made.get(p, '')}" for p in done] or ["abhi koi nahi"]), "", "Aage jayengi:",
            *([f"{when(a, now)}: {p} {made.get(p, '')}" for a, p in turns[:6]] or ["koi reel taiyaar nahi"]), "",
            "Taiyaar reels: " + ", ".join(f"{k} {n}" for k, n in left.items()), "", f"(hisaab {now.astimezone(IST):%d %b %H:%M} tak ka)"]
    end = datetime.fromisoformat(s["pause"]) if s.get("pause") else now
    slots = [now.astimezone(IST).replace(hour=h, minute=0, second=0, microsecond=0) + timedelta(days=d) for d in (0, 1) for h in SLOTS]
    empty = [f"{KIND[SLOTS[a.hour]]} {when(a, now)}" for a in slots if now < a <= now + timedelta(days=1) and a >= end and a not in {x for x, _ in turns}]
    worker("put", "POST", body={"note:empty": empty, "note:status": "\n".join(text), "note:next": [[p, made.get(p, ""), when(a, now)] for a, p in turns[:20]]})


def to_make():
    """kind -> [(id, topic)] of the questions that wait in the banks, in the order in which they are made (a new Quick / Classic gets its id then: here the next free ones)."""
    def bank(*path):
        with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
            return json.load(f)
    low, made = lambda x: str(x).strip().lower(), queues()
    folder, scripts = os.path.join(ROOT, "generator", "content", "quick"), os.path.join(ROOT, "python_series", "make", "scripts")
    quick = [bank(folder, f) for f in os.listdir(folder) if re.fullmatch(r"QUK\d+\.json", f)]
    voiced, done = {q.get("topic") for q in quick if q.get("voice")}, {low(r["topic"]) for r in rows("generator", "topics.csv")}
    free = lambda kind: max((int(p[3:]) for p in made if p[:3] == kind), default=0) + 1
    new = lambda kind, topics: [(f"{kind}{n:03d}", x) for n, x in enumerate(topics, free(kind))]
    return {"QUK": new("QUK", [q["topic"] for q in bank("generator", "quick", "voice_bank.json") if q["topic"] not in voiced]),
            "TYP": [(q["id"], q["topic"]) for q in bank("generator", "type_bank.json") if q["id"] not in made],
            "SQL": new("SQL", [q["topic"] for q in bank("generator", "interview_bank.json") if low(q["topic"]) not in done]),
            "PYT": [(p, bank(scripts, p + ".json")["topic"]) for p in sorted(f[:-5] for f in os.listdir(scripts) if f.endswith(".json")) if p not in made]}


def stock(s, now):
    """The texts for "stock" (reels that are ready, questions that are left, until when they last) and "topics" (the next 7 days)."""
    made, up, todo = queues(), instagram(), to_make()
    text, warn = ["📦 Stock"], []
    for kind, left in todo.items():
        ready = sum(p[:3] == kind or (kind == "SQL" and p[:3] == "SPL") for p in made if p not in up and p not in s["stopped"])
        end = now.astimezone(IST) + timedelta(days=(ready + len(left)) // (2 if kind in ("QUK", "PYT") else 1))
        text += ["", KIND[kind], f"{ready} reels taiyaar, {len(left)} sawaal bache", f"Kareeb {end.day} {end:%b} tak chalega"]
        if (end - now.astimezone(IST)).days < 14:
            warn.append(KIND[kind])
    text += ["", f"⚠️ Naye sawaal chahiye: {', '.join(warn)}. Claude ko bolo." if warn else "Sab mein 2 hafte se zyada ka maal hai ✅"]
    more = {p: x for ids in todo.values() for p, x in ids}
    turns, days = [(a, p) for a, p in plan(s["stopped"], now, s.get("pause"), more) if a <= now + timedelta(days=7)], "Som Mangal Budh Guru Shukra Shani Ravi".split()
    week = ["🗓 Agle 7 din ke topics", "(✅ ban chuki, 🕐 abhi banegi)"]
    for kind in todo:
        week += ["", KIND[kind]] + [f"{a.day} {a:%b} {days[a.weekday()]}, {a.hour % 12 or 12} {'AM' if a.hour < 12 else 'PM'}: {'✅' if p in made else '🕐'} {({**more, **made})[p]}"
                                    for a, p in turns if p[:3] == kind or (kind == "SQL" and p[:3] == "SPL")]
    worker("put", "POST", body={"note:stock": "\n".join(text), "note:week": "\n".join(week), "note:topics": made})


def tube(s, now):
    """The text for "youtube": views of the Shorts, what went up today and what comes next. Two small calls; the daily limit of the API is nearly used up by the uploads."""
    import requests
    if not os.environ.get("YT_REFRESH_TOKEN"):
        return
    sys.path.insert(0, os.path.join(ROOT, "yt"))
    from upload_next import access_token
    made, up = queues(), {}
    for r in rows("yt", "yt_posted.csv") + rows("python_series", "posted_youtube.csv"):
        if r.get("posted_at"):
            up[r["id"].removesuffix("-quick")] = (r["video_id"], datetime.fromisoformat(r["posted_at"]).astimezone(IST))
    new = sorted((p for p in up if now - up[p][1] < timedelta(days=7)), key=lambda p: up[p][1])[-50:]
    head = {"Authorization": f"Bearer {access_token()}"}
    get = lambda what, **q: requests.get(f"https://www.googleapis.com/youtube/v3/{what}", params={"part": "statistics", **q}, headers=head, timeout=30).json()["items"]
    me = get("channels", mine="true")[0]["statistics"]
    got = {v["id"]: int(v["statistics"].get("viewCount", 0)) for v in get("videos", id=",".join(up[p][0] for p in new))} if new else {}
    views = {p: got[up[p][0]] for p in new if up[p][0] in got}
    # what comes next, as in upload_next.py: Quick and full reels take turns, Challenge before Classic; a new one waits HOLD or for the OK
    said, ig = worker() or {}, instagram()
    # the reels of the coming Generate runs count too (Quick at 00 and 10, a Challenge at 05 while fewer than 4 wait), from HOLD after they are made
    bank, runs = to_make(), [(now.astimezone(IST) + timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0) for d in (0, 1) for h in (0, 5, 10)]
    runs = [a for a in runs if a > now]
    soon = dict(zip([p for p, _ in bank["QUK"]], [a for a in runs if a.hour in (0, 10)]))
    if sum(p[:3] == "TYP" and p not in ig and p not in s["stopped"] for p in made) < 4:
        soon |= dict(zip([p for p, _ in bank["TYP"][:1]], [a for a in runs if a.hour == 5]))
    name = {**{p: x for ids in bank.values() for p, x in ids}, **made}
    free = lambda p, at: at >= soon[p] + timedelta(seconds=HOLD, minutes=30) if p in soon else p in s.get("known", []) and (said.get(p) == "ok" or at.timestamp() - s.get("sent", {}).get(p, 0) >= HOLD) and (p[:3] != "SPL" or p in ig)
    todo = sorted((p for p in [*made, *soon] if p not in up and p not in s["stopped"] and p[:3] != "PYT"), key=lambda p: (p[:3] not in ("TYP", "SPL"), p))
    pause = datetime.fromisoformat(s["pause"]) if s.get("pause") else now
    # Python: at 23:00 the first reel that is on Instagram and not here (two a day go up there, one here)
    python = [(datetime.fromisoformat(ig[p][1]), p) for p in sorted(ig) if p[:3] == "PYT" and p not in up] + [x for x in plan(s["stopped"], now, s.get("pause")) if x[1][:3] == "PYT"]
    quick, nxt = max(rows("yt", "yt_posted.csv"), key=lambda r: r["posted_at"])["id"].endswith("-quick"), []
    for a in ((now.astimezone(IST) + timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0) for d in (0, 1) for h in (1, 6, 11, 16, 21, 23)):
        if a <= now or a < pause:
            continue
        if a.hour == 23:
            p = python.pop(0)[1] if python and python[0][0] < a else None
        else:
            can = [p for p in todo if free(p, a)]
            p = next((p for p in can if (p[:3] == "QUK") != quick), next(iter(can), None))
            if p:
                todo.remove(p)
                quick = p[:3] == "QUK"
        if p:
            nxt.append((a, p))
    line = lambda p: f"{p} {made.get(p, '')}: {views.get(p, '?')}"
    today = [p for p in new if up[p][1].date() == now.astimezone(IST).date()]
    clock = lambda a: f"{'aaj' if a.date() == now.astimezone(IST).date() else 'kal' if (a.date() - now.astimezone(IST).date()).days == 1 else f'{a.day} {a:%b}'} {a:%H:%M}"
    text = ["▶️ YouTube", "", "Aaj gayi (views):", *([f"{up[p][1]:%H:%M}  {line(p)}" for p in today] or ["abhi koi nahi"]), "",
            f"Pichhle 7 din: {len(new)} Shorts, kul {sum(views.values()):,} views"]
    text += ["", "Sabse achhi 5:", *[f"{n}. {line(p)}" for n, p in enumerate(sorted(views, key=views.get, reverse=True)[:5], 1)]] if views else []
    text += ["", "Agli:", *[f"{clock(a)}  {p} {name.get(p, '')}" for a, p in nxt[:6]]] if nxt else []
    text += ["", f"👥 Subscribers: {int(me.get('subscriberCount', 0)):,}", f"Channel ke kul views: {int(me.get('viewCount', 0)):,}", "", f"(hisaab {now.astimezone(IST):%d %b %H:%M} tak ka)"]
    worker("put", "POST", body={"note:youtube": "\n".join(text)})


def new_posts(s):
    made, lines = queues(), []
    now_up = {f"ig:{p}": m for p, (m, _) in instagram().items()} | {f"ca:{p}": m for p, (m, _) in carousels().items()} \
        | {f"yt:{p}": v for p, v in youtube().items()}
    fresh = [k for k in now_up if k not in set(s["posted"])]
    for k in fresh:
        where, pid = k.split(":")
        link = f"https://youtube.com/shorts/{now_up[k]}" if where == "yt" else graph(now_up[k], fields="permalink").get("permalink", "")
        name = {"ig": "📸 Instagram", "ca": "🖼 Carousel", "yt": "▶️ YouTube"}[where]
        lines.append(f"{name}: {pid} {made.get(pid, '')}\n{link}".strip())
    if not lines or say("Post ho gayi ✅\n\n" + "\n\n".join(lines), quiet=all(k[:2] != "ig" for k in fresh)):
        s["posted"] = sorted(now_up)


def problems(s):
    """A run that failed, and what the watchdog found new."""
    import requests
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GH_TOKEN", "")
    try:        # not from the event of this pass: GitHub throws a waiting pass away when a newer one comes
        got = requests.get(f"https://api.github.com/repos/{repo}/actions/runs", params={"per_page": 50, "status": "completed", "event": "workflow_dispatch"},
                           headers={"Authorization": f"Bearer {token}"}, timeout=30).json()["workflow_runs"] if token else []
    except Exception as e:  # noqa: BLE001
        print(f"GitHub runs: {type(e).__name__}", flush=True)
        got = []
    last = {}
    for r in sorted((r for r in got if r["name"] in RUNS), key=lambda r: r["created_at"]):
        last[r["name"]] = {"at": r["created_at"], "ok": r["conclusion"] == "success"}
    if last:        # for "jaanch": the worker sees there when a run did not come at all
        worker("put", "POST", body={"note:runs": last})
    seen = set(s.get("runs", []))
    failed = [r for r in got if r["name"] in RUNS and r["conclusion"] in ("failure", "timed_out", "startup_failure")]
    new = [r for r in failed if r["id"] not in seen]
    if "runs" not in s:         # the first pass: old failures are not news
        s["runs"] = [r["id"] for r in failed]
    elif new and say("⚠️ Ye run fail hua:\n\n" + "\n".join(f"• {r['name']}\n{r['html_url']}" for r in new[:5]) + "\n\nClaude ko \"status\" likho, wo dekh lega."):
        s["runs"] = (s["runs"] + [r["id"] for r in new])[-60:]
    try:
        with open(os.path.join(HERE, "watchdog_report.md"), encoding="utf-8") as f:
            part = re.search(r"## Needs attention\n(.*?)(?:\n\n|\Z)", f.read(), re.S)
    except OSError:
        part = None
    found = [l[2:] for l in part[1].splitlines() if l.startswith("- ")] if part else []
    norm = lambda x: re.sub(r"[\d:.\-T]+", "#", x)      # the same problem with another number is not new (as in watchdog.py)
    new = [x for x in found if norm(x) not in s["alerts"]]
    if not new or say("⚠️ Jaanch mein ye mila:\n\n" + "\n".join(f"• {x}" for x in new[:10])):
        s["alerts"] = sorted({norm(x) for x in found})


def summary(s, now):
    """Once a day, after the last post (23:00 + its carousel); a missed one comes until 05:00."""
    t = now.astimezone(IST)
    if 5 <= t.hour < 23:
        return
    day = (t - timedelta(hours=5)).date()
    if s.get("summary") == str(day):
        return
    up, made = instagram(), queues()
    at = lambda p: datetime.fromisoformat(up[p][1]).astimezone(IST)
    today = sorted((p for p in up if (at(p) - timedelta(hours=5)).date() == day), key=at)
    if t.hour == 23 and not any(at(p).hour == 23 for p in today):
        return      # the 23:00 reel is not up yet
    old = sorted((p for p in up if (at(p) - timedelta(hours=5)).date() == day - timedelta(days=1)), key=at)
    views = {p: feed()["views"].get(up[p][0], "?") for p in today + old}
    line = lambda p: f"{at(p):%H:%M}  {p} {made.get(p, '')}: {views[p]}"
    turns = [(a, p) for a, p in plan(s["stopped"], now, s.get("pause")) if (a - timedelta(hours=5)).date() == day + timedelta(days=1)]
    text = [f"🌙 {day.day} {day:%b} ka hisaab", "", "Aaj ki reels (views abhi tak):", *([line(p) for p in today] or ["kuch nahi gaya"])]
    text += ["", "Kal wali reels ke views:", *[line(p) for p in old]] if old else []
    text += ["", "Kal ye jayengi:", *[f"{a:%H:%M}  {p} {made.get(p, '')}" for a, p in turns]] if turns else []
    text += ["", f"🛑 Roki hui: {', '.join(s['stopped'])}"] if s["stopped"] else []
    if say("\n".join(text)):
        s["summary"] = str(day)
        if day.weekday() == 6:
            week(s, now)


def main():
    if not all(keys()):
        return print("Telegram is not set up (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID): nothing to do")
    s, now = load(), datetime.now(timezone.utc)
    if "known" not in s:        # the first pass: what is there already is not news
        if not say("Bot chalu ho gaya ✅\n\nAb har nayi reel yahan aayegi, OK / Nahi button ke saath. Post hone par link, gadbad par alert, "
                   "naye comment, aur raat ko din ka hisaab.\n\nKya kya likh sakte ho: madad"):
            return sys.exit("The first message did not go out: check the two secrets")
        s = {"known": sorted(queues()), "stopped": [], "summary": "", "alerts": [],
             "posted": sorted([f"ig:{p}" for p in instagram()] + [f"ca:{p}" for p in carousels()] + [f"yt:{p}" for p in youtube()])}
    s.setdefault("stopped", [])
    for step in (lambda: read_buttons(s), lambda: new_reels(s, now), lambda: new_posts(s), lambda: problems(s), lambda: hits(s),
                 lambda: summary(s, now), lambda: status(s, now), lambda: stock(s, now), lambda: tube(s, now)):
        try:
            step()
        except (Exception, SystemExit) as e:  # noqa: BLE001 - one broken step must not stop the others
            print(f"step failed: {type(e).__name__} in line {e.__traceback__.tb_next.tb_lineno if e.__traceback__.tb_next else '?'}", flush=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)


if __name__ == "__main__":
    import clean
    clean.install()     # no links in the public log
    main()

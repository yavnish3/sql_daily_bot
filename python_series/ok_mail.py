"""The user's word on a new Python reel from the phone (2026-12-28). The column ok in reels.csv: ask = the user got a mail, the reel goes up in its
turn if nothing is said; yes = OK; no = stopped by the user, it and the reels after it wait. For every "ask" one GitHub issue is opened = one mail
with links that open "OK PYTxxx" / "NAHI PYTxxx" already written; sending one, or answering the mail with "ha" / "nahi", sets the column.
Issues are public: no video link in them.

    ok_mail.py ask     after Python make: one issue for every reel with ok = ask that has none yet
    ok_mail.py mark    in python_ok.yml: sets the column, only for the owner of the repo; writes what happened to $GITHUB_OUTPUT
    ok_mail.py tell    after the push: answers and closes the issues
The owner can open an issue "MAIL PYTxxx" to get the mail of a reel (again)."""
import csv, json, os, re, sys
from datetime import datetime, timedelta, timezone
import requests
HERE = os.path.dirname(os.path.abspath(__file__)); QUEUE = os.path.join(HERE, "reels.csv")
REPO = os.environ.get("GITHUB_REPOSITORY", "yavnish3/sql_daily_bot"); OWNER = REPO.split("/")[0]
YES = {"ha", "haa", "han", "haan", "ok", "okay", "yes", "👍", "✅"}
NO = {"nahi", "nhi", "nahin", "nai", "na", "nah", "no", "roko", "ruko", "rok", "stop", "mat", "👎", "❌"}
IST = timezone(timedelta(hours=5, minutes=30))


def api(method, path, **data):
    r = requests.request(method, f"https://api.github.com/repos/{REPO}/{path}", timeout=30, json=data or None,
                         headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
    r.raise_for_status()
    return r.json()


def rows(path=QUEUE):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def posted():
    return {r["id"]: r["posted_at"] for r in rows(os.path.join(HERE, "posted_instagram.csv"))}


def turn(pid, now=None):
    """The day the reel goes up if all goes well (two a day, 13:00 and 22:00 IST), e.g. "30 Dec"."""
    now, up = now or datetime.now(IST), posted()
    last = max((datetime.fromisoformat(t).astimezone(IST) for t in up.values()), default=now - timedelta(days=2))
    slots = [d for d in (now.replace(hour=h, minute=0, second=0, microsecond=0) + timedelta(days=n) for n in range(400) for h in (13, 22))
             if d > now - timedelta(minutes=30) and abs(d - last) > timedelta(minutes=90)]
    for r in rows():
        if r["id"] in up:
            continue
        while f"{slots[0]:%Y-%m-%d}" < r["not_before"]:
            slots.pop(0)
        if r["id"] == pid:
            break
        slots.pop(0)
    return f"{slots[0].day} {slots[0]:%b}"


def asked(state):
    """The issues of this file (made by the bot), id -> number."""
    out = {}
    for i in api("GET", f"issues?state={state}&per_page=100"):
        m = re.match(r"🐍 (PYT\d{3}) ", i["title"])
        if m and i["user"]["login"] == "github-actions[bot]":
            out[m[1]] = i["number"]
    return out


def ask(only=None):
    todo = [r for r in rows() if (r["id"] == only if only else r["ok"] == "ask")]
    done = asked("all") if todo and not only else {}
    base = os.environ.get("MEDIA_BASE_URL", "").rstrip("/")     # issues are public: the video link is only there when the workflow passes this
    for r in todo:
        p = r["id"]
        if p in done:
            continue
        link = lambda w: f"https://github.com/{REPO}/issues/new?title={w}%20{p}&body={'ha' if w == 'OK' else 'nahi'}"
        first = "nayi Python reel taiyaar hai." if r["ok"] == "ask" else f"ye {p} ka mail dobara hai."
        api("POST", "issues", title=f"🐍 {p} ban gayi: {r['topic']}", body=(
            f"@{OWNER} {first}\n\n## ✅ [Sahi hai, OK karo]({link('OK')})\n\n## ❌ [Pasand nahi, rok do]({link('NAHI')})\n\n"
            f"Dono mein sab pehle se likha hai, bas hara button (**Create**) dabao. Ya is mail ke reply mein sirf **ha** ya **nahi** likh kar bhej do.\n\n"
            f"Kuch nahi kiya to ye **{turn(p)} raat 10 baje** Instagram par khud chali jayegi."))
        print("asked for", p)


def wanted(ev):
    """(reel, "yes" | "no" | "mail") that the owner asks for, or (None, None)."""
    if ev["sender"]["login"] != OWNER:
        return None, None
    title = ev["issue"]["title"]
    if "comment" in ev:
        m = re.match(r"🐍 (PYT\d{3}) ", title)
        first = (ev["comment"]["body"].strip().split() or [""])[0].lower().strip(".,!*_ ")
        word = "yes" if first in YES else "no" if first in NO else None
        return (m[1], word) if m and word else (None, None)
    m = re.fullmatch(r"\s*(ok|nahi|mail)\s+(PYT\d{3})\s*", title, re.I)
    return (m[2].upper(), {"ok": "yes", "nahi": "no", "mail": "mail"}[m[1].lower()]) if m else (None, None)


def mark():
    (p, word), state = wanted(json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))), "none"
    if p:
        now = {r["id"]: r["ok"] for r in rows()}.get(p)
        state = "missing" if now is None else "mail" if word == "mail" else "posted" if p in posted() else "already" if now == word else "changed"
        if state == "changed":
            b = open(QUEUE, "rb").read()
            new, n = re.subn(rb"(?m)^(%s,.*,)(?:ask|yes|no)(\r?)$" % p.encode(), rb"\g<1>%s\2" % word.encode(), b)
            assert n == 1, "row not found"
            open(QUEUE, "wb").write(new)
    print(p, word, state)
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write(f"reel={p or ''}\nword={word or ''}\nstate={state}\n")


def tell():
    p, word, state = os.environ["REEL"], os.environ["WORD"], os.environ["STATE"]
    n = json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))["issue"]["number"]
    if state == "mail":
        ask(p)
        return api("PATCH", f"issues/{n}", state="closed")
    if state == "missing":
        text = f"⚠️ {p} abhi bani hi nahi hai. Banne par mail aayega."
    elif state == "posted":
        text = f"ℹ️ {p} Instagram par ja chuki hai, ab yahan se kuch nahi badlega."
    elif word == "yes":
        text = f"✅ {p} {'pehle se OK hai' if state == 'already' else 'OK ho gayi'}. {turn(p)} raat 10 baje Instagram par jayegi, 11 baje YouTube par."
    else:
        text = (f"🛑 {p} {'pehle se ruki hui hai' if state == 'already' else 'rok di'}. Ye post nahi hogi, aur iske baad wali Python reels bhi iska wait karengi. "
                f"Claude ko batao kya theek karna hai. Mann badle to reply mein **ha** likho.")
    api("POST", f"issues/{n}/comments", body=text)
    for k in {n} | ({asked("open").get(p, n)} if state != "missing" else set()):
        api("PATCH", f"issues/{k}", state="closed")


if __name__ == "__main__":
    {"ask": ask, "mark": mark, "tell": tell}[sys.argv[1]]()

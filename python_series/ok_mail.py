"""The user's OK from the phone (2026-12-28). A new reel that waits (ok = no in reels.csv) opens one GitHub issue = one mail with a
link that opens "OK PYTxxx" already written; sending it, or answering the mail with "ha", sets ok = yes.

    ok_mail.py ask     after Python make: one issue for every reel that waits and was not asked yet
    ok_mail.py mark    in python_ok.yml: ok = yes in reels.csv, only for the owner of the repo; prints what happened to $GITHUB_OUTPUT
    ok_mail.py tell    after the push: answers and closes the issues
The owner can open an issue "MAIL PYTxxx" to get the mail of a reel (again)."""
import csv, json, os, re, sys
import requests
HERE = os.path.dirname(os.path.abspath(__file__)); QUEUE = os.path.join(HERE, "reels.csv")
REPO = os.environ.get("GITHUB_REPOSITORY", "yavnish3/sql_daily_bot"); OWNER = REPO.split("/")[0]
YES = {"ha", "haa", "han", "haan", "ok", "okay", "yes", "👍", "✅"}


def api(method, path, **data):
    r = requests.request(method, f"https://api.github.com/repos/{REPO}/{path}", timeout=30, json=data or None,
                         headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
    r.raise_for_status()
    return r.json()


def rows():
    with open(QUEUE, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def asked(state):
    """The issues of this file (made by the bot), id -> number."""
    out = {}
    for i in api("GET", f"issues?state={state}&per_page=100"):
        m = re.match(r"🐍 (PYT\d{3}) ", i["title"])
        if m and i["user"]["login"] == "github-actions[bot]":
            out[m[1]] = i["number"]
    return out


def ask(only=None):
    todo = [r for r in rows() if (r["id"] == only if only else r["ok"] == "no")]
    done = asked("all") if todo and not only else {}
    base = os.environ.get("MEDIA_BASE_URL", "").rstrip("/")     # issues are public: the video link is only there when the workflow passes this
    for r in todo:
        p = r["id"]
        if p in done:
            continue
        link = f"https://github.com/{REPO}/issues/new?title=OK%20{p}&body=ha"
        api("POST", "issues", title=f"🐍 {p} ban gayi: {r['topic']}", body=(
            f"@{OWNER} " + ("nayi Python reel taiyaar hai." if r["ok"] == "no" else f"ye test mail hai ({p} pehle se OK hai, dabane se kuch nahi badlega).") + "\n\n" + (f"## ▶️ [Video dekho]({base}/video/upload/python/reel/{p}.mp4)\n\n" if base else "") +
            f"## ✅ [Sahi hai, OK karo]({link})\n\nOK wale link mein sab pehle se likha hai, bas neeche ka hara button (**Create**) dabao. "
            f"Ya is mail ke reply mein sirf **ha** likh kar bhej do.\n\nPasand nahi aayi to kuch mat karo: OK ke bina ye post nahi hogi."))
        print("asked for", p)


def wanted(ev):
    """The reel the owner says yes to, or None."""
    if ev["sender"]["login"] != OWNER:
        return None
    title = ev["issue"]["title"]
    if "comment" in ev:
        m = re.match(r"🐍 (PYT\d{3}) ", title)
        first = (ev["comment"]["body"].strip().split() or [""])[0].lower().strip(".,!*_ ")
        return m[1] if m and first in YES else None
    m = re.fullmatch(r"\s*(?:ok|mail)\s+(PYT\d{3})\s*", title, re.I)
    return m[1].upper() if m else None


def mark():
    ev = json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))
    p, state = wanted(ev), "none"
    if p and "comment" not in ev and ev["issue"]["title"].strip().lower().startswith("mail"):
        state = "mail" if p in {r["id"] for r in rows()} else "missing"
    elif p:
        b = open(QUEUE, "rb").read()
        new, n = re.subn(rb"(?m)^(%s,.*,)no(\r?)$" % p.encode(), rb"\1yes\2", b)
        state = "changed" if n else "already" if p in {r["id"] for r in rows()} else "missing"
        if n:
            open(QUEUE, "wb").write(new)
    print(p, state)
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
        f.write(f"reel={p or ''}\nstate={state}\n")


def tell():
    p, state, n = os.environ["REEL"], os.environ["STATE"], json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))["issue"]["number"]
    if state == "mail":
        ask(p)
        return api("PATCH", f"issues/{n}", state="closed")
    text = {"changed": f"✅ {p} OK ho gayi. Apni baari par raat 10 baje Instagram par aur 11 baje YouTube par jayegi.",
            "already": f"✅ {p} pehle se OK hai, kuch karne ki zarurat nahi.",
            "missing": f"⚠️ {p} abhi bani hi nahi hai. Banne par mail aayega."}[state]
    api("POST", f"issues/{n}/comments", body=text)
    for k in {n} | ({asked("open").get(p, n)} if state != "missing" else set()):
        api("PATCH", f"issues/{k}", state="closed")


if __name__ == "__main__":
    {"ask": ask, "mark": mark, "tell": tell}[sys.argv[1]]()

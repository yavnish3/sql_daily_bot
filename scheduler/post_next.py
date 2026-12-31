"""Post the next reel, quick reel or carousel."""

import csv
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import requests

from tg import stopped
from upload import check, create_container, graph_host, load_env, publish, wait_until_ready

HERE = os.path.dirname(os.path.abspath(__file__))
POSTED = {"reel": "posted.csv", "carousel": "posted_posts.csv", "quick": "posted_quick.csv"}


MAX_TAGS = 30
TAG_POOL = """#sql #learnsql #sqlinhindi #sqltutorial #sqlforbeginners #sqlqueries #sqlserver
#mysql #postgresql #database #databases #dbms #rdbms #dataanalyst #dataanalytics
#dataanalysis #datascience #dataengineering #dataengineer #bigdata #analytics #coding
#programming #codinglife #coder #developer #softwaredeveloper #techhindi #codinginhindi
#learncoding #programminglife #interviewprep #sqlinterview #placement #techjobs
#careerintech #businessintelligence #powerbi #excel #python""".split()


FEW_TAGS_FROM, FEW_TAGS = 166, 5  # user 2026-12-13: new posts use 4-5 focused hashtags, not 30


def trim_hashtags(caption, limit=MAX_TAGS):
    """Instagram rejects captions with more than 30 hashtags: drop the extra ones from the end."""
    tags = re.findall(r"#\w+", caption)
    for tag in reversed(tags[limit:]):
        i = caption.rfind(tag)
        caption = caption[:i].rstrip(" ") + caption[i + len(tag):]
    return caption.rstrip()


def fill_hashtags(caption, post_id=""):
    caption = re.sub(r"\[\[|\]\]|\*\*", "", caption)  # slide highlight markup must not reach the caption (SQL151)
    if post_id.startswith((NEW_TYPE, SPECIAL)) or (post_id[3:].isdigit() and int(post_id[3:]) >= FEW_TAGS_FROM):
        return trim_hashtags(caption)  # user 2026-12-13: keep the AI's own hashtags as they are (no top-up, max 30)
    caption = trim_hashtags(caption)
    have = re.findall(r"#\w+", caption)
    seen = {t.lower() for t in have}
    extra = []
    for tag in TAG_POOL:
        if len(have) + len(extra) >= MAX_TAGS:
            break
        if tag.lower() not in seen:
            extra.append(tag)
            seen.add(tag.lower())
    if not extra:
        return caption
    out = caption.rstrip() + " " + " ".join(extra)
    return out if len(out) <= 2200 else caption


NEW_TYPE = "TYP"  # TYP001, TYP002, ... = the new main-reel types (wrong query first / result first / junior vs senior)
SPECIAL = "SPL"  # SPL001, ... = hand-made special reels (roadmap); 23:00, at their place in classic_order.txt, no carousel


def classic_order():
    """scheduler/classic_order.txt: the Classic Reels the user wants first (2026-12-31); id -> place."""
    path = os.path.join(HERE, "classic_order.txt")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        ids = [l.strip() for l in f if l.strip() and not l.startswith("#")]
    return {pid: n for n, pid in enumerate(ids)}


def next_carousel(todo):
    """The waiting carousel whose own reel went up first (reels no longer go by number); None = its reel must go up first."""
    path = os.path.join(HERE, POSTED["reel"])
    with open(path, encoding="utf-8") as f:
        reels = [r["id"] for r in csv.DictReader(f)]  # the file is in posting order
    return next((pid for pid in reels if pid in set(todo)), None)


def pick(todo, morning=False):
    """user 2026-12-25: 09:00 posts a new-type reel, 23:00 the SQLxxx stock; when one kind runs out the other fills in."""
    new = sorted(p for p in todo if p.startswith(NEW_TYPE))
    place = classic_order()
    stock = sorted((p for p in todo if not p.startswith(NEW_TYPE)), key=lambda p: (place.get(p, len(place)), p))
    order = new + stock if morning else stock + new
    return order[0] if order else None


def load_posted(kind):
    path = os.path.join(HERE, POSTED[kind])
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        return {row["id"] for row in csv.DictReader(f)}


def mark_posted(kind, post_id, media_id):
    path = os.path.join(HERE, POSTED[kind])
    new_file = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["id", "media_id", "posted_at"])
        w.writerow([post_id, media_id, datetime.now(timezone.utc).isoformat(timespec="seconds")])


def reachable(url):
    try:
        return requests.head(url, timeout=20).status_code == 200
    except requests.RequestException:
        return False


def reel_queue():
    with open(os.path.join(HERE, "sql_reel_posts.csv"), encoding="utf-8-sig") as f:
        rows = {r["id"].strip(): r for r in csv.DictReader(f)}
    return {pid: f"{r['caption'].strip()}\n\n{(r.get('hashtags') or '').strip()}".strip() for pid, r in rows.items()}


def quick_queue():
    """Quick SQL series QUK001, QUK002, ... (10-30 s, no voice, one famous interview question each)."""
    path = os.path.join(HERE, "quick_posts.csv")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return {r["id"].strip(): r for r in csv.DictReader(f) if r["id"].strip()}


def post_quick(base, user_id, token, media, post_id, item):
    video_url = f"{media}/video/upload/insta/quick/{post_id}.mp4"
    if not reachable(video_url):
        raise SystemExit(f"Quick reel not found on Cloudinary: {video_url}")
    cover_url = f"{media}/image/upload/insta/thumbnails/{post_id}.jpg"  # designed cover, like the full reels
    if not reachable(cover_url):
        cover_url = None
        print(f"Warning: no cover at insta/thumbnails/{post_id}.jpg, using the topic-card frame")
    cover = float(item.get("cover") or 2.5)
    container_id = create_container(base, user_id, token, item["caption"], video_url=video_url,
                                    cover_url=cover_url, thumb_offset=cover * 1000)
    wait_until_ready(base, container_id, token)
    return publish(base, user_id, token, container_id)


def carousel_queue():
    with open(os.path.join(HERE, "carousels.json"), encoding="utf-8") as f:
        return json.load(f)


def post_reel(base, user_id, token, media, post_id, caption):
    video_url = f"{media}/video/upload/insta/reel/{post_id}.mp4"
    cover_url = f"{media}/image/upload/insta/thumbnails/{post_id}.jpg"
    if not reachable(video_url):
        raise SystemExit(f"Video not found on Cloudinary: {video_url}")
    if not reachable(cover_url):
        print(f"Warning: no cover at {cover_url}, posting without a custom cover")
        cover_url = None
    container_id = create_container(base, user_id, token, caption,
                                    video_url=video_url, cover_url=cover_url)
    wait_until_ready(base, container_id, token)
    return publish(base, user_id, token, container_id)


def post_carousel(base, user_id, token, media, post_id, item):
    urls = [f"{media}/image/upload/insta/post/{post_id}/{s}" for s in item["slides"]]
    missing = [u for u in urls if not reachable(u)]
    if missing:
        raise SystemExit(f"Slides not found on Cloudinary: {missing[:2]}")
    children = []
    for url in urls:
        data = check(requests.post(f"{base}/{user_id}/media", data={
            "image_url": url, "is_carousel_item": "true", "access_token": token}, timeout=60))
        children.append(data["id"])
    print(f"Created {len(children)} slide containers")
    data = check(requests.post(f"{base}/{user_id}/media", data={
        "media_type": "CAROUSEL", "children": ",".join(children),
        "caption": item["caption"], "access_token": token}, timeout=60))
    wait_until_ready(base, data["id"], token)
    return publish(base, user_id, token, data["id"])


def first_comment(kind, post_id, base, token, media_id):
    """user 2026-12-24: right after a reel goes up, our own first comment = the full query + a question
    (comments help reach). Never breaks the post: any problem is only printed."""
    content = os.path.join(HERE, "..", "generator", "content")
    try:
        if kind == "quick":
            c = json.load(open(os.path.join(content, "quick", f"{post_id}.json"), encoding="utf-8"))
            lines, head, ask = c.get("lines") or [], "🧠 The full query 👇", "How would you write it? Drop your answer 👇"
            if c.get("voice"):  # Hinglish reel (user 2026-12-29)
                head, ask = "🧠 Poori query 👇", "Tum kaise likhte? Comment mein batao 👇"
        else:
            sc = json.load(open(os.path.join(content, "reels", f"{post_id}.json"), encoding="utf-8"))
            q = next((b["visual"] for b in sc.get("beats", []) if (b.get("visual") or {}).get("type") == "query"), {})
            lines = q.get("full_lines") or [str(l.get("code", "")) for l in q.get("lines", []) if l.get("code")]
            c = json.load(open(os.path.join(content, f"{post_id}.json"), encoding="utf-8"))
            head, ask = "🧠 Poori query 👇", "Tum kaise likhte? Comment mein batao 👇"
        q_line = next((l for l in c.get("caption", "").splitlines() if l.strip().startswith("💬")), "")
        q_line = re.sub(r"^💬\s*(Comment karo|Comment)\s*:\s*", "", q_line.strip()).strip()
        if not lines:
            print(f"{post_id}: no query for the first comment, skipped")
            return
        msg = f"{head}\n\n" + "\n".join(lines) + f"\n\n💬 {q_line or ask}"
        r = requests.post(f"{base}/{media_id}/comments", data={"message": msg[:2000], "access_token": token}, timeout=60)
        print(f"{post_id}: first comment {'posted' if r.ok else 'failed: ' + r.text[:200]}")
    except Exception as e:  # noqa: BLE001
        print(f"{post_id}: first comment skipped ({type(e).__name__}: {e})")


def main():
    load_env(os.path.join(HERE, ".env"))
    args = sys.argv[1:]
    kind = next((a for a in args if a in POSTED), None)
    if not kind:
        sys.exit("Usage: python post_next.py reel|quick|carousel [--morning] [--dry-run]")
    dry_run = "--dry-run" in args

    queue = reel_queue() if kind == "reel" else quick_queue() if kind == "quick" else carousel_queue()
    posted = load_posted(kind)
    stop = stopped() if kind != "carousel" else set()  # "Nahi" on Telegram
    todo = sorted(pid for pid in queue if pid not in posted and pid not in stop)
    if not todo:
        print(f"Nothing to post: every {kind} is already posted.")
        return
    post_id = pick(todo, "--morning" in args) if kind == "reel" else next_carousel(todo) if kind == "carousel" else todo[0]
    if not post_id:
        print("No carousel to post: each one waits for its own reel.")
        return
    item = queue[post_id]
    original = item
    if kind == "reel":
        item = fill_hashtags(item, post_id)
    elif kind == "quick":  # the AI's own few hashtags, never topped up
        item = {**item, "caption": trim_hashtags(re.sub(r"\[\[|\]\]|\*\*", "", item["caption"]))}
    else:
        item = {**item, "caption": fill_hashtags(item["caption"], post_id)}
    print(f"=== {kind} {post_id} ({len(todo)} left) ===")
    print(item if kind == "reel" else item["caption"])
    if dry_run:
        return

    user_id = os.environ["IG_USER_ID"]
    token = os.environ["IG_ACCESS_TOKEN"]
    media = os.environ["MEDIA_BASE_URL"].rstrip("/")
    base = graph_host(token)

    for attempt in range(1, 4):
        try:
            if kind == "reel":
                media_id = post_reel(base, user_id, token, media, post_id, item)
            elif kind == "quick":
                media_id = post_quick(base, user_id, token, media, post_id, item)
            else:
                media_id = post_carousel(base, user_id, token, media, post_id, item)
            break
        except RuntimeError as e:
            if attempt == 3:
                raise
            if "hashtag" in str(e).lower() or "caption" in str(e).lower():
                print("Instagram rejected the caption: using the original hashtags")
                item = original
            limited = "request limit" in str(e).lower() or "'code': 4," in str(e)
            wait = 900 if limited else 120
            print(f"{post_id} failed ({e}). Retrying in {wait}s (attempt {attempt + 1}/3)...")
            time.sleep(wait)
    mark_posted(kind, post_id, media_id)
    print(f"Posted {kind} {post_id}")
    if kind in ("reel", "quick"):
        first_comment(kind, post_id, base, token, media_id)
    delete_from_cloudinary(kind, post_id, item, media)


YT_POSTED_URL = "https://raw.githubusercontent.com/yavnish3/sql_daily_bot/main/yt/yt_posted.csv"


def posted_on_both(kind="reel"):
    """Ids posted on Instagram AND YouTube (YouTube names quick reels "SQLxxx-quick")."""
    import io
    try:
        resp = requests.get(YT_POSTED_URL, params={"t": int(time.time())}, timeout=30)
        resp.raise_for_status()
        yt = {r["id"] for r in csv.DictReader(io.StringIO(resp.text))}
    except Exception as e:
        print(f"Could not read YouTube's posted list ({e}): keeping the video")
        return []
    if kind == "quick":
        yt = {i[:-6] for i in yt if i.endswith("-quick")}
    return sorted(load_posted(kind) & yt)[-100:]


def delete_from_cloudinary(kind, post_id, item, media):
    key = os.environ.get("CLOUDINARY_API_KEY")
    secret = os.environ.get("CLOUDINARY_API_SECRET")
    if not key or not secret:
        print("Cloudinary keys not set: keeping the files")
        return
    cloud = media.rstrip("/").rsplit("/", 1)[-1]
    if kind == "quick":  # shared with the YouTube loop: delete only what is on both
        both = posted_on_both("quick")
        groups = {"video": [f"insta/quick/{i}" for i in both], "image": [f"insta/thumbnails/{i}" for i in both]} if both else {}
    elif kind == "reel":
        both = posted_on_both()
        groups = {"video": [f"insta/reel/{i}" for i in both], "image": [f"insta/thumbnails/{i}" for i in both]}
        groups = {k: v for k, v in groups.items() if v}
    else:
        stems = [os.path.splitext(s)[0] for s in item["slides"]]
        groups = {"image": [f"insta/post/{post_id}/{s}" for s in stems],
                  "raw": [f"insta/post/{post_id}/caption.txt"]}
    for rtype, ids in groups.items():
        try:
            resp = requests.delete(
                f"https://api.cloudinary.com/v1_1/{cloud}/resources/{rtype}/upload",
                params=[("public_ids[]", i) for i in ids], auth=(key, secret), timeout=60)
            resp.raise_for_status()
            gone = [i for i, v in resp.json().get("deleted", {}).items() if v == "deleted"]
            print(f"Deleted from Cloudinary ({rtype}): {len(gone)}/{len(ids)}")
        except requests.RequestException as e:
            print(f"Warning: could not delete {rtype} files from Cloudinary: {e}")
    if kind == "carousel":
        try:
            time.sleep(5)
            resp = requests.delete(f"https://api.cloudinary.com/v1_1/{cloud}/folders/insta/post/{post_id}",
                                   auth=(key, secret), timeout=60)
            print(f"Deleted folder insta/post/{post_id}: {resp.status_code} {resp.text[:100]}")
        except requests.RequestException as e:
            print(f"Warning: could not delete folder insta/post/{post_id}: {e}")


if __name__ == "__main__":
    import clean
    clean.install()     # no links in the public log
    main()

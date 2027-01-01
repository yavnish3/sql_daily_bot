"""Python series (PYT001, ...): its own queue, records, Cloudinary folder (python/), workflow and cron job, apart from the SQL reels
(user 2026-12-27). One short run, one job, then exit (started by cron-job.org at 13:00, 14:00, 22:00 and 23:00 IST; no sleeping, no self-restart):
the next reel goes to Instagram at 13:00 and at 22:00 (two a day, user 2027-01-02), one in each slot; the 14:00 and 23:00 runs upload a reel that is
already on Instagram to YouTube (two a day; with the 4 SQL ones that is its API limit of 6), or make up for the Instagram post before them that failed.

    python post.py [--dry-run]

reels.csv = the queue (not_before = first day it may go up; ok = no: stopped by the user, see ok_mail.py; ask / yes: goes up in its turn), content/PYTxxx.json = caption, code, YouTube text.
"""
import csv
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
IST = timezone(timedelta(hours=5, minutes=30))
SLOTS = ((12 * 60 + 45, 17 * 60), (21 * 60 + 45, 24 * 60))      # minutes of the IST day: one Instagram reel in each
YT_GAP = timedelta(hours=3, minutes=30)                         # a second start never uploads twice (the API limit)
IG, YT = os.path.join(HERE, "posted_instagram.csv"), os.path.join(HERE, "posted_youtube.csv")


def rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def day(at):
    return f"{at.astimezone(IST):%Y-%m-%d}"


def minute(at):
    return at.astimezone(IST).hour * 60 + at.astimezone(IST).minute


def slot(at):
    return next((s for s in SLOTS if s[0] <= minute(at) < s[1]), None)


def posted_in(s, at):
    """Did a reel go up today since this slot began? (a second start of the same slot posts nothing)"""
    times = [datetime.fromisoformat(r["posted_at"]) for r in rows(IG)]
    return any(day(t) == day(at) and minute(t) >= s[0] for t in times)


def waiting(at):
    from tg import stopped              # "Nahi" on Telegram
    done, stop = {r["id"] for r in rows(IG)}, stopped()
    out = []
    for r in rows(os.path.join(HERE, "reels.csv")):
        if r["id"] in done:
            continue
        if r["not_before"] > day(at) or r.get("ok") == "no" or r["id"] in stop:
            break                       # the order is fixed (user): a reel that the user stopped is never jumped over
        out.append(r["id"])
    return out


def job(now):
    """("instagram" | "youtube", id) or (None, None)."""
    todo, s = waiting(now), slot(now)
    if todo and s and not posted_in(s, now):
        return "instagram", todo[0]
    on_yt, last = {r["id"] for r in rows(YT)}, max((datetime.fromisoformat(r["posted_at"]) for r in rows(YT)), default=None)
    if last and now - last < YT_GAP:
        return None, None
    left = [r["id"] for r in rows(IG) if r["id"] not in on_yt]
    return ("youtube", left[0]) if left else (None, None)


def mark(path, *values):
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([*values, datetime.now(timezone.utc).isoformat(timespec="seconds")])


def media_urls(pid):
    base = os.environ["MEDIA_BASE_URL"].rstrip("/")
    return base, f"{base}/video/upload/python/reel/{pid}.mp4", f"{base}/image/upload/python/thumbnails/{pid}.jpg"


def instagram(pid, post):
    import requests
    import post_next as N
    _, video, cover = media_urls(pid)
    if not N.reachable(video):
        raise SystemExit(f"Video not found on Cloudinary: {video}")
    user, token = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
    base = N.graph_host(token)
    for attempt in range(1, 4):
        try:
            box = N.create_container(base, user, token, post["caption"], video_url=video, cover_url=cover if N.reachable(cover) else None)
            N.wait_until_ready(base, box, token)
            media_id = N.publish(base, user, token, box)
            break
        except RuntimeError as e:
            if attempt == 3:
                raise
            print(f"{pid} failed ({e}). Retrying in 120s (attempt {attempt + 1}/3)...", flush=True)
            time.sleep(120)
    mark(IG, pid, media_id)
    print(f"Posted {pid} on Instagram")
    ask = next((l for l in post["caption"].splitlines() if l.startswith("💬")), "")
    ask = re.sub(r"^💬\s*Comment karo\s*:\s*", "", ask) or "Tum kaise likhte? Comment mein batao 👇"
    try:  # our own first comment = the full code + the question; a problem here never breaks the post
        r = requests.post(f"{base}/{media_id}/comments", timeout=60, data={
            "message": ("🐍 Poora code 👇" if post.get("has_code", True) else "🗺️ Poora raasta 👇") + "\n\n" + "\n".join(post["code"]) + f"\n\n💬 {ask}", "access_token": token})
        print("First comment", "posted" if r.ok else f"failed: {r.text[:200]}")
    except requests.RequestException as e:
        print(f"First comment skipped ({type(e).__name__})")


def youtube(pid, post):
    import upload_next as Y
    media, video, _ = media_urls(pid)
    yt, clean = post["yt"], lambda t: t.replace("<", "‹").replace(">", "›")
    meta = {"snippet": {"title": clean(yt["title"])[:100], "description": clean(yt["description"])[:4900],
                        "tags": [t.strip() for t in yt["tags"].split(",") if t.strip()], "categoryId": "27",
                        "defaultLanguage": "hi", "defaultAudioLanguage": "hi"},
            "status": {"privacyStatus": os.environ.get("YT_PRIVACY") or "public", "selfDeclaredMadeForKids": False, "embeddable": True}}
    token = Y.access_token()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, f"{pid}.mp4")
        Y.download(video, path)
        Y.add_cover(path, media, pid, folder="python/thumbnails")
        vid = Y.upload(token, path, meta)["id"]
    mark(YT, pid, vid)
    print(f"Uploaded {pid}")
    Y.set_thumbnail(token, vid, media, pid, folder="python/thumbnails")
    delete_media(pid, media)


def delete_media(pid, media):
    """On Instagram and YouTube now: free the Cloudinary space."""
    import requests
    auth = (os.environ.get("CLOUDINARY_API_KEY"), os.environ.get("CLOUDINARY_API_SECRET"))
    for kind, folder in (("video", "python/reel"), ("image", "python/thumbnails")):
        try:
            r = requests.delete(f"https://api.cloudinary.com/v1_1/{media.rsplit('/', 1)[-1]}/resources/{kind}/upload",
                                params=[("public_ids[]", f"{folder}/{pid}")], auth=auth, timeout=60)
            print(f"Cloudinary {folder}/{pid}: {r.json().get('deleted')}")
        except (requests.RequestException, ValueError) as e:
            print(f"Warning: {folder}/{pid} not deleted ({type(e).__name__})")


def main():
    for d in ("scheduler", "yt"):
        sys.path.insert(0, os.path.join(HERE, "..", d))
    from tg import paused
    if paused():                        # "aaj band" on Telegram
        return
    what, pid = job(datetime.now(timezone.utc))
    print(f"Python series: {what or 'nothing to do now'} {pid or ''}".rstrip(), flush=True)
    if not what:
        return
    with open(os.path.join(HERE, "content", f"{pid}.json"), encoding="utf-8") as f:
        post = json.load(f)
    if "--dry-run" in sys.argv:
        print(post["caption"] if what == "instagram" else post["yt"]["title"])
        return
    (instagram if what == "instagram" else youtube)(pid, post)


if __name__ == "__main__":
    sys.path.append(os.path.join(HERE, "..", "scheduler"))
    import clean
    clean.install()     # no links in the public log
    main()

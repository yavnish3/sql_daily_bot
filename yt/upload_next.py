"""Upload the next Short."""

import csv
import io
import json
import os
import subprocess
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
POSTED = os.path.join(HERE, "yt_posted.csv")
QUEUE_URL = "https://raw.githubusercontent.com/yavnish3/sql_daily_bot/main/scheduler/sql_reel_posts.csv"
# quick reels (10-30 s, no voice) from test_in_up, user 2026-12-20: uploaded as Shorts too, taking turns with
# the full reels (6 uploads a day is the YouTube API limit). Their id here is "QUKxxx-quick" (Quick SQL series).
QUICK_URL = "https://raw.githubusercontent.com/yavnish3/sql_daily_bot/main/scheduler/quick_posts.csv"
IG_QUICK_POSTED_URL = "https://raw.githubusercontent.com/yavnish3/sql_daily_bot/main/scheduler/posted_quick.csv"
QTAGS = ("SQL,SQL interview questions,SQL query,SQL tutorial,learn SQL,SQL for beginners,SQL interview,"
         "LeetCode SQL,database,MySQL,PostgreSQL,data analyst,data analyst interview,SQL practice,"
         "SQL shorts,coding interview,data engineer interview,DBMS,tech interview,SQL in 30 seconds")


def load_posted():
    with open(POSTED, encoding="utf-8") as f:
        return {r["id"] for r in csv.DictReader(f)}


def mark_posted(pid, video_id):
    with open(POSTED, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([pid, video_id, datetime.now(timezone.utc).isoformat(timespec="seconds")])


def queue():
    resp = requests.get(QUEUE_URL, timeout=30)
    resp.raise_for_status()
    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))
    # special reels (SPLxxx, user 2026-12-31) go up on Instagram first, YouTube follows
    with open(os.path.join(HERE, "..", "scheduler", "posted.csv"), encoding="utf-8") as f:
        ig = {r["id"] for r in csv.DictReader(f)}
    rows = [r for r in rows if not r["id"].startswith("SPL") or r["id"] in ig]
    # the new-type reels (TYPxxx, user 2026-12-25) go before the older SQLxxx stock
    return sorted(rows, key=lambda r: (not r["id"].startswith(("TYP", "SPL")), r["id"]))


VIDEOS = os.path.join(HERE, "yt_videos.csv")


def type_row(pid):
    """New-type reels (TYPxxx): title / description / tags are hand-written with the question."""
    try:
        with open(os.path.join(HERE, "..", "generator", "content", f"{pid}.json"), encoding="utf-8") as f:
            return json.load(f).get("yt") if pid.startswith(("TYP", "SPL")) else None
    except (OSError, ValueError):
        return None


def video_row(pid, item):
    from titles import qtype_of, sql_title
    from yt_meta import FIELDS, build
    rows = {}
    if os.path.exists(VIDEOS):
        with open(VIDEOS, encoding="utf-8") as f:
            rows = {r["id"]: r for r in csv.DictReader(f)}
    if pid in rows:
        return rows[pid]
    row = type_row(pid)
    if not row:                         # plain title (user 2026-12-28); the AI only writes the description and the tags
        row = {**build(pid, item), "title": sql_title(pid, item.get("topic") or pid, qtype_of(pid))}
    new_file = not os.path.exists(VIDEOS)
    with open(VIDEOS, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        w.writerow(row)
    print(f"{pid}: added to yt_videos.csv")
    return row


def metadata(pid, item):
    row = quick_meta(pid, item) if pid.endswith("-quick") else video_row(pid, item)
    lang = "en" if pid.endswith("-quick") and not has_voice(pid) else "hi"
    clean = lambda t: t.replace("<", "‹").replace(">", "›")
    return {
        "snippet": {"title": clean(row["title"])[:100], "description": clean(row["description"])[:4900],
                    "tags": [t.strip() for t in row["tags"].split(",") if t.strip()],
                    "categoryId": "27", "defaultLanguage": lang,
                    "defaultAudioLanguage": lang},
        "status": {"privacyStatus": os.environ.get("YT_PRIVACY", "public"),
                   "selfDeclaredMadeForKids": False, "embeddable": True},
    }


def client():
    raw = os.environ.get("YT_CLIENT_JSON", "").strip()
    if raw:
        data = json.loads(raw)
        data = data.get("installed") or data.get("web") or data
        return data["client_id"], data["client_secret"]
    return os.environ["YT_CLIENT_ID"], os.environ["YT_CLIENT_SECRET"]


def access_token():
    cid, secret = client()
    resp = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": cid,
        "client_secret": secret,
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token"}, timeout=30)
    if not resp.ok:
        sys.exit(f"Could not refresh the YouTube token ({resp.status_code}): {resp.text[:200]}\n"
                 "If it says invalid_grant: run get_token.py again and update YT_REFRESH_TOKEN.")
    return resp.json()["access_token"]


def video_url(media, pid):
    if pid.endswith("-quick"):
        return f"{media}/video/upload/insta/quick/{pid[:-6]}.mp4"
    return f"{media}/video/upload/insta/reel/{pid}.mp4"


def quick_queue():
    try:
        resp = requests.get(QUICK_URL, params={"t": int(time.time())}, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"Could not read the quick reel queue ({e})")
        return []
    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))
    return sorted(({**r, "id": r["id"] + "-quick"} for r in rows), key=lambda r: r["id"])


def has_voice(pid):
    """A quick reel with a Hinglish voice (user 2026-12-29; the older ones are English without a voice)."""
    try:
        with open(os.path.join(HERE, "..", "generator", "content", "quick", f"{pid[:-6]}.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("voice"))
    except (OSError, ValueError):
        return False


def quick_meta(pid, item):
    """Title / description / tags for a quick reel (template: no AI quota needed)."""
    import re
    rows = {}
    if os.path.exists(VIDEOS):
        with open(VIDEOS, encoding="utf-8") as f:
            rows = {r["id"]: r for r in csv.DictReader(f)}
    if pid not in rows:
        cap = re.sub(r"\[\[|\]\]|\*\*", "", item.get("caption", ""))
        lines = [l.strip() for l in cap.splitlines() if l.strip()]
        hook = lines[0] if lines else item.get("topic", "SQL")
        tags = re.findall(r"#\w+", cap)[:5]
        body = [l for l in lines[1:] if not l.startswith("#")]
        from titles import quick_title
        title = quick_title(item.get("topic") or "SQL")
        if has_voice(pid):  # the Hinglish caption: search line, hook, question, trick
            desc = "\n".join([hook, "", *[l for l in body if not l.startswith("📌")], "", "Query line by line chalti hai, table saath saath badalta hai 👀", "",
                              "Roz ek SQL interview question, Hinglish mein. Subscribe karo!", "", " ".join(dict.fromkeys(tags + ["#shorts", "#sql"]))])
        else:
            desc = "\n".join([hook, "", f"SQL interview question: {item.get('topic', '')}",
                              "Run the query line by line and watch the table change 👀", *body, "",
                              "One famous SQL interview question every day. Subscribe for daily SQL!",
                              "", " ".join(dict.fromkeys(tags + ["#shorts", "#sql"]))])
        row = {"id": pid, "title": title, "description": desc, "tags": QTAGS}
        new_file = not os.path.exists(VIDEOS)
        with open(VIDEOS, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(row))
            if new_file:
                w.writeheader()
            w.writerow(row)
        rows[pid] = row
    return rows[pid]


def reachable(url):
    try:
        return requests.head(url, timeout=30, allow_redirects=True).ok
    except requests.RequestException:
        return False


def download(url, path):
    with requests.get(url, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)


def upload(token, path, meta):
    size = os.path.getsize(path)
    init = requests.post(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
        data=json.dumps(meta), timeout=60)
    if not init.ok:
        if "quotaExceeded" in init.text or "uploadLimitExceeded" in init.text:
            print("YouTube daily limit reached; will try again at the next slot")
            sys.exit(3)
        sys.exit(f"YouTube upload start failed ({init.status_code}): {init.text[:400]}")
    location = init.headers["Location"]
    auth = {"Authorization": f"Bearer {token}"}
    for attempt in range(4):
        try:
            with open(path, "rb") as f:
                resp = requests.put(location, data=f, timeout=900,
                                    headers={**auth, "Content-Type": "video/mp4", "Content-Length": str(size)})
            if resp.ok:
                return resp.json()
            print(f"  upload attempt {attempt + 1} failed ({resp.status_code}): {resp.text[:200]}", flush=True)
        except requests.RequestException as e:
            print(f"  upload attempt {attempt + 1} broke ({type(e).__name__})", flush=True)
        time.sleep(20)
        try:
            st = requests.put(location, headers={**auth, "Content-Range": f"bytes */{size}", "Content-Length": "0"},
                              timeout=60)
            if st.status_code in (200, 201):
                return st.json()
        except requests.RequestException:
            pass
    sys.exit("YouTube upload failed")


def set_thumbnail(token, vid, media, pid, folder="insta/thumbnails"):
    try:
        img = requests.get(f"{media}/image/upload/{folder}/{pid}.jpg", timeout=60)
        if not img.ok:
            print(f"No thumbnail on Cloudinary for {pid} ({img.status_code}): YouTube picks a frame")
            return
        r = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                          params={"videoId": vid, "uploadType": "media"}, data=img.content, timeout=120,
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"})
        print(f"Thumbnail: {'set' if r.ok else f'failed ({r.status_code}) {r.text[:200]}'}")
    except requests.RequestException as e:
        print(f"Thumbnail failed: {e}")


IG_POSTED_URL = "https://raw.githubusercontent.com/yavnish3/sql_daily_bot/main/scheduler/posted.csv"


def posted_on_both():
    try:
        resp = requests.get(IG_POSTED_URL, params={"t": int(time.time())}, timeout=30)
        resp.raise_for_status()
        ig = {r["id"] for r in csv.DictReader(io.StringIO(resp.text))}
    except Exception as e:
        print(f"Could not read Instagram's posted list ({e}): keeping the video")
        return []
    return sorted(load_posted() & ig)[-100:]


def delete_quick_from_cloudinary(media):
    """A quick reel video is shared with Instagram: delete it only once it is on both."""
    key, secret = os.environ.get("CLOUDINARY_API_KEY"), os.environ.get("CLOUDINARY_API_SECRET")
    try:
        resp = requests.get(IG_QUICK_POSTED_URL, params={"t": int(time.time())}, timeout=30)
        resp.raise_for_status()
        ig = {r["id"] for r in csv.DictReader(io.StringIO(resp.text))}
    except Exception as e:
        print(f"Could not read Instagram's quick posted list ({e}): keeping the video")
        return
    ids = sorted(ig & {p[:-6] for p in load_posted() if p.endswith("-quick")})[-100:]
    if not (key and secret and ids):
        return print("No quick reel to delete yet (not posted on Instagram yet, or keys missing)")
    cloud = media.rstrip("/").rsplit("/", 1)[-1]
    try:
        for rtype, folder in (("video", "insta/quick"), ("image", "insta/thumbnails")):
            resp = requests.delete(f"https://api.cloudinary.com/v1_1/{cloud}/resources/{rtype}/upload",
                                   params=[("public_ids[]", f"{folder}/{i}") for i in ids], auth=(key, secret), timeout=60)
            gone = [i for i, v in resp.json().get("deleted", {}).items() if v == "deleted"]
            print(f"Deleted quick reel files from Cloudinary ({folder}, posted on both): {gone}")
    except Exception as e:
        print(f"Warning: could not delete quick reels from Cloudinary: {e}")


def delete_from_cloudinary(media):
    key, secret = os.environ.get("CLOUDINARY_API_KEY"), os.environ.get("CLOUDINARY_API_SECRET")
    ids = posted_on_both()
    if not (key and secret and ids):
        print("Nothing to delete from Cloudinary (not posted on Instagram yet, or keys missing)")
        return
    cloud = media.rstrip("/").rsplit("/", 1)[-1]
    for rtype, folder in (("video", "insta/reel"), ("image", "insta/thumbnails")):
        try:
            resp = requests.delete(f"https://api.cloudinary.com/v1_1/{cloud}/resources/{rtype}/upload",
                                   params=[("public_ids[]", f"{folder}/{i}") for i in ids],
                                   auth=(key, secret), timeout=60)
            gone = [i for i, v in resp.json().get("deleted", {}).items() if v == "deleted"]
            print(f"Deleted from Cloudinary (posted on both): {gone}")
        except Exception as e:
            print(f"Warning: could not delete from Cloudinary ({folder}): {e}")


def add_cover(path, media, pid, secs=1.0, folder="insta/thumbnails"):
    """YouTube copy only: hold the cover for the first second, so the Shorts tab is more likely to show it."""
    try:
        img = requests.get(f"{media}/image/upload/{folder}/{pid}.jpg", timeout=60)
        if not img.ok or not shutil.which("ffmpeg"):
            return print("Cover intro skipped (no cover or no ffmpeg)")
        cover, out = path + ".cover.jpg", path + ".yt.mp4"
        open(cover, "wb").write(img.content)
        fit = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-t", str(secs), "-i", cover, "-i", path,
                        "-f", "lavfi", "-t", str(secs), "-i", "anullsrc=r=44100:cl=stereo", "-filter_complex",
                        f"[0:v]{fit}[c];[1:v]{fit}[v];[1:a]aresample=44100,aformat=channel_layouts=stereo[a];"
                        "[c][2:a][v][a]concat=n=2:v=1:a=1[vo][ao]", "-map", "[vo]", "-map", "[ao]",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k",
                        "-movflags", "+faststart", out], check=True, timeout=600)
        os.replace(out, path)
        print(f"Cover intro added ({secs:.0f}s)")
    except Exception as e:  # never block the upload
        print(f"Cover intro failed, uploading the plain video: {e}")


def main():
    dry = "--dry-run" in sys.argv
    media = os.environ["MEDIA_BASE_URL"].rstrip("/")
    posted = load_posted()
    with open(POSTED, encoding="utf-8") as f:
        last = ([r["id"] for r in csv.DictReader(f)] or [""])[-1]
    sys.path.append(os.path.join(HERE, "..", "scheduler"))
    from tg import held, paused, stopped  # "Nahi" on Telegram
    if paused() and "--force" not in sys.argv:
        return
    stop = stopped() | held()
    reels = [r for r in queue() if r["id"] not in posted and r["id"] not in stop]
    quicks = [r for r in quick_queue() if r["id"] not in posted and r["id"].removesuffix("-quick") not in stop]
    turns = [quicks, reels] if not last.endswith("-quick") else [reels, quicks]  # take turns
    item = None
    for todo in turns:
        for r in todo[:15]:
            if reachable(video_url(media, r["id"])):
                item = r
                break
            print(f"{r['id']}: no video on Cloudinary yet, skipping for now")
        if item:
            break
    if not item:
        print(f"Nothing ready to upload ({len(reels)} reels, {len(quicks)} quick reels not uploaded yet)")
        sys.exit(3)
    pid = item["id"]
    meta = metadata(pid, item)
    print(f"Next: {pid}\n{json.dumps(meta, ensure_ascii=False, indent=1)}")
    if dry:
        return
    token = access_token()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, f"{pid}.mp4")
        download(video_url(media, pid), path)
        add_cover(path, media, pid.removesuffix("-quick"))
        print(f"Downloaded {os.path.getsize(path) / 1e6:.1f} MB, uploading to YouTube…", flush=True)
        video = upload(token, path, meta)
    vid = video["id"]
    mark_posted(pid, vid)
    set_thumbnail(token, vid, media, pid.removesuffix("-quick"))
    print(f"Uploaded {pid}  "
          f"(privacy: {video.get('status', {}).get('privacyStatus')}, "
          f"upload: {video.get('status', {}).get('uploadStatus')})")
    if pid.endswith("-quick"):
        delete_quick_from_cloudinary(media)
    else:
        delete_from_cloudinary(media)


if __name__ == "__main__":
    sys.path.append(os.path.join(HERE, "..", "scheduler"))
    import clean
    clean.install()     # no links in the public log
    main()

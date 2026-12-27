"""Upload one YouTube Short, then exit (started by cron-job.org; no waiting, no self-restart).

Two Shorts a day on the channel (user 2026-12-28), the Python reel of 23:00 IST counted: one SQL Short at 11:00 (16:00 is the
spare run), and one more at 21:00 only when no Python reel goes up that evening. The other runs do nothing.

YouTube moved here from yavnish3/test_y_30sec on 2026-12-22 (its self-restarting loop was the same pattern that got
test_in_up blocked). A run within 3.5 h of the last upload does nothing, so double triggers never upload twice.
Writes yt/last_run.log (read by the watchdog; no secrets in it).
"""

import csv
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_GAP = timedelta(hours=3, minutes=30)
A_DAY = 2
IST = timezone(timedelta(hours=5, minutes=30))
PYTHON = os.path.join(HERE, "..", "python_series")


def last_upload():
    with open(os.path.join(HERE, "yt_posted.csv"), encoding="utf-8") as f:
        times = [datetime.fromisoformat(r["posted_at"]) for r in csv.DictReader(f) if r.get("posted_at")]
    times = [t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in times]
    return max(times) if times else None


def uploaded_on(now):
    """Shorts of this IST day, SQL and Python."""
    n = 0
    for path in (os.path.join(HERE, "yt_posted.csv"), os.path.join(PYTHON, "posted_youtube.csv")):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                times = [datetime.fromisoformat(r["posted_at"]) for r in csv.DictReader(f) if r.get("posted_at")]
            n += sum((t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(IST).date() == now.astimezone(IST).date() for t in times)
    return n


def python_tonight(now):
    """True when the Python series still has a reel for YouTube this evening."""
    sys.path.insert(0, PYTHON)
    try:
        import post
        done = {r["id"] for r in post.rows(post.YT)}
        return bool(post.waiting(now)) or any(r["id"] not in done for r in post.rows(post.IG))
    except Exception as e:  # never stop the SQL upload because of the other series
        print(f"Could not read the Python queue ({e})")
        return False


def wanted(now):
    """How many Shorts the day should have after this run."""
    hour = now.astimezone(IST).hour
    if hour < 10:
        return 0
    return 1 if hour < 20 or python_tonight(now) else A_DAY


def main():
    now = datetime.now(timezone.utc)
    if "--force" not in sys.argv and uploaded_on(now) >= wanted(now):
        print(f"{uploaded_on(now)} Short(s) today, {wanted(now)} wanted by {now.astimezone(IST):%H:%M} IST: nothing to do now")
        return 0
    last = last_upload()
    if last and now - last < MIN_GAP and "--force" not in sys.argv:
        print(f"Last Short went up at {last:%H:%M} UTC (< 3.5 h ago): nothing to do now")
        return 0
    need = ["YT_REFRESH_TOKEN", "MEDIA_BASE_URL", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"]
    missing = [n for n in need if not os.environ.get(n, "").strip()]
    if not (os.environ.get("YT_CLIENT_JSON", "").strip() or os.environ.get("YT_CLIENT_ID", "").strip()):
        missing.append("YT_CLIENT_JSON")
    ai = [n for n in ("GROQ_API_KEY", "GEMINI_API_KEY", "GEMINI_API_KEY_2") if os.environ.get(n, "").strip()]
    head = f"run at {now:%Y-%m-%d %H:%M} UTC\nmissing secrets: {missing or 'none'} | AI keys set: {ai}\n"
    proc = subprocess.run([sys.executable, "-u", "upload_next.py"], cwd=HERE, capture_output=True, text=True)
    out = (proc.stdout or "") + (proc.stderr or "")
    print(out, flush=True)
    tail = "\n".join(l for l in out.splitlines() if not l.startswith((' "description"', '  "description"')))[-3000:]
    with open(os.path.join(HERE, "last_run.log"), "w", encoding="utf-8") as f:
        f.write(head + f"exit code: {proc.returncode}\n\n" + tail + "\n")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())

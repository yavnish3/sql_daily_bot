"""Posting loop."""

import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)

# user 2026-12-04: a reel every 5 h exactly; the carousel goes up right after each reel
# (one carousel per reel, never ahead of the reels)
# user 2026-12-13: 4 fixed peak times a day (IST 09:00, 13:00, 18:00, 21:00), reel + its carousel together.
# A run waits at most BUDGET, then hands over to the next run (2-3 runs between slots); posting happens only at a slot.
TIMES = {"reel": [(2, 30), (7, 30), (12, 30), (16, 0)]}  # IST 08:00, 13:00, 18:00, 21:30 (best hours in our data)
# user 2026-12-20: 2 Quick SQL reels + 2 full reels a day, taking turns: 08:00 quick, 13:00 full (+ carousel),
# 18:00 quick, 21:30 full (+ carousel). A quick slot with no quick reel ready posts a full reel instead.
SLOT_KIND = {(2, 30): "quick", (7, 30): "reel", (12, 30): "quick", (16, 0): "reel"}
MIN_SLOT_GAP = timedelta(hours=2, minutes=30)
EVERY = {}
POLL = 300
CSV = {"reel": "posted.csv", "carousel": "posted_posts.csv", "quick": "posted_quick.csv"}
BUDGET = 5 * 3600 + 30 * 60
START = time.time()


def last_posted_at(kind):
    import csv
    times = []
    for k in (("reel", "quick") if kind == "reel" else (kind,)):  # full + quick reels share the slot gap
        path = os.path.join(HERE, CSV[k])
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                times += [datetime.fromisoformat(r["posted_at"]) for r in csv.DictReader(f) if r["posted_at"]]
    times = [t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in times]
    return max(times) if times else None


def read_posted(kind):
    import csv
    with open(os.path.join(HERE, CSV[kind]), encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("posted_at")]
    out = {}
    for r in rows:
        t = datetime.fromisoformat(r["posted_at"])
        out[r["id"]] = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return out


def carousel_ready():
    """(next carousel id, True) when a reel went up after the last carousel and that carousel's reel is posted."""
    import json
    with open(os.path.join(HERE, "carousels.json"), encoding="utf-8") as f:
        queue = json.load(f)
    done = read_posted("carousel")
    todo = sorted(pid for pid in queue if pid not in done)
    if not todo:
        return None, False
    reels = read_posted("reel")
    if todo[0] not in reels or not reels:
        return todo[0], False
    return todo[0], not done or max(reels.values()) > max(done.values())


def carousel_wait():
    """Poll until the next reel is posted; False = hand over to the next run."""
    while True:
        git("pull", "--rebase", check=False)
        pid, ready = carousel_ready()
        if ready:
            print(f"Reel posted -> carousel {pid} now", flush=True)
            return True
        if BUDGET - (time.time() - START) < POLL:
            print("No new reel in this run; handing over to the next run.", flush=True)
            return False
        time.sleep(POLL)


def next_slot(now, kind):
    if kind in EVERY:
        last = last_posted_at(kind)
        return max(last + EVERY[kind], now) if last else now
    slots = []
    for day in (0, 1, 2):
        d = (now + timedelta(days=day)).replace(second=0, microsecond=0)
        slots += [d.replace(hour=h, minute=m) for h, m in TIMES[kind]]
    last = last_posted_at(kind)  # never two posts close together (e.g. when the schedule changes)
    gap = last + MIN_SLOT_GAP if last else now
    return min(s for s in slots if s > now and s >= gap)


def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=REPO_ROOT, check=check)


def save(csv_name):
    git("add", f"scheduler/{csv_name}", check=False)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=REPO_ROOT).returncode == 0:
        return
    git("commit", "-m", f"Update {csv_name}")
    for _ in range(5):
        try:
            git("pull", "--rebase")
            git("push")
            return
        except subprocess.CalledProcessError:
            time.sleep(10)
    print(f"Warning: could not push {csv_name}")


def post(kind):
    git("pull", "--rebase", check=False)
    result = subprocess.run([sys.executable, "-u", "post_next.py", kind], cwd=HERE,
                            capture_output=True, text=True)
    print(result.stdout, result.stderr, flush=True)
    save(CSV[kind])
    return "Nothing to post" in result.stdout


def main():
    kind = os.environ.get("LOOP_KIND", "")
    if kind not in TIMES and kind not in EVERY and kind != "carousel":
        sys.exit("Set LOOP_KIND to reel or carousel")

    if os.environ.get("POST_NOW", "no") == "yes":
        print(f"POST NOW: {kind}", flush=True)
    elif kind == "carousel":
        if not carousel_wait():
            return
    else:
        git("pull", "--rebase", check=False)
        now = datetime.now(timezone.utc)
        slot = next_slot(now, kind)
        wait = (slot - now).total_seconds()
        if wait > BUDGET:
            print(f"Next {kind} at {slot:%H:%M} UTC is beyond this run; handing over to the next run.")
            time.sleep(BUDGET)
            return
        print(f"Next: {kind} at {slot:%Y-%m-%d %H:%M} UTC, sleeping {wait / 60:.0f} min", flush=True)
        time.sleep(max(0, wait))
    what = kind
    if kind == "reel" and os.environ.get("POST_NOW", "no") != "yes":
        what = SLOT_KIND.get((slot.hour, slot.minute), "reel")
    if what == "quick":
        if not post("quick"):
            return
        print("No quick reel ready for this slot: posting a full reel instead.", flush=True)
        what = "reel"
    if post(what):
        print(f"No {what} ready right now; checking again in 1 hour.", flush=True)
        time.sleep(3600)


if __name__ == "__main__":
    main()

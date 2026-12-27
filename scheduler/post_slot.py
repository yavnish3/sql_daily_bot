"""One posting slot, then exit (started by an outside timer, e.g. cron-job.org; no sleeping or self-restarting runs).

Slots (IST): 07:00 quick, 09:00 full reel + its carousel, 21:00 quick (not on a day with a Python reel, see python_series/), 23:00 full reel + its carousel
(user 2026-12-24, from the insights: best hours 06-09 and 21-24). A quick slot with no quick reel ready posts a full reel. Safe to trigger twice: a reel slot is
skipped when a reel (full or quick) went up in the last 1.5 h, and a carousel only follows its own posted reel.

    python post_slot.py            # the slot of the current time (from 15 min before to 3 h after it)
    python post_slot.py quick|reel # force a kind (manual run), the 1.5 h guard still applies
"""

import csv
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SLOTS = {(1, 30): "quick", (3, 30): "reel", (15, 30): "quick", (17, 30): "reel"}  # UTC = IST 07:00 09:00 21:00 23:00 (user 2026-12-24: best hours 06-09 + 21-24)
EARLY, LATE = timedelta(minutes=15), timedelta(hours=3)
MIN_GAP = timedelta(hours=1, minutes=30)  # slots are 2 h apart; still blocks a double trigger of one slot
CSV = {"reel": "posted.csv", "carousel": "posted_posts.csv", "quick": "posted_quick.csv"}


def posted(kind):
    path = os.path.join(HERE, CSV[kind])
    if not os.path.exists(path):
        return {}
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("posted_at"):
                t = datetime.fromisoformat(r["posted_at"])
                out[r["id"]] = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return out


def slot_kind(now):
    """The latest slot that has started (15 min early allowed) and is at most 3 h old."""
    found = []
    for day in (now.date(), now.date() - timedelta(days=1)):
        for (h, m), kind in SLOTS.items():
            at = datetime(day.year, day.month, day.day, h, m, tzinfo=timezone.utc)
            if at - EARLY <= now <= at + LATE:
                found.append((at, kind))
    if not found:
        return None, None
    at, kind = max(found)
    return kind, at


def waiting(kind):
    done = posted(kind)
    if kind == "quick":
        path = os.path.join(HERE, "quick_posts.csv")
        ids = [r["id"].strip() for r in csv.DictReader(open(path, encoding="utf-8-sig"))] if os.path.exists(path) else []
    elif kind == "reel":
        ids = [r["id"].strip() for r in csv.DictReader(open(os.path.join(HERE, "sql_reel_posts.csv"), encoding="utf-8-sig"))]
    else:
        ids = list(json.load(open(os.path.join(HERE, "carousels.json"), encoding="utf-8")))
    return sorted(i for i in ids if i and i not in done)


MORNING = (3, 30)  # 09:00 IST: the new-type main reels (TYPxxx) go here, one a day; 23:00 keeps the SQLxxx stock (user 2026-12-25)


EVENING = (15, 30)  # 21:00 IST


def python_day(at):
    """The Python series runs on its own (python_series/, its own cron job): on a day with a Python reel it takes the
    21:00 slot, so no quick reel goes up then (user 2026-12-27)."""
    try:
        sys.path.insert(0, os.path.join(HERE, "..", "python_series"))
        import post as python_series
        return python_series.busy(at)
    except Exception as e:  # noqa: BLE001 - a problem there must never stop the SQL posts
        print(f"Python series not readable ({type(e).__name__}: {e})")
        return False


def post(kind, *extra):
    print(f"--> posting {kind} {' '.join(extra)}", flush=True)
    r = subprocess.run([sys.executable, "-u", "post_next.py", kind, *extra], cwd=HERE)
    return r.returncode == 0


def carousel_due():
    """The next carousel goes up once its own reel is posted and a reel went up after the last carousel."""
    todo = waiting("carousel")
    if not todo:
        return None
    reels, done = posted("reel"), posted("carousel")
    if todo[0] not in reels:
        return None
    return todo[0] if not done or max(reels.values()) > max(done.values()) else None


def main():
    now = datetime.now(timezone.utc)
    force = next((a for a in sys.argv[1:] if a in ("quick", "reel")), None)
    kind, at = (force, now) if force else slot_kind(now)
    ok = True
    if not kind:
        print(f"{now:%H:%M} UTC is not near a posting slot: nothing to post")
    else:
        if not force and (at.hour, at.minute) == EVENING and python_day(at):
            print("21:00 belongs to the Python reel today: nothing to post here")
            sys.exit(0)
        last = max(list(posted("reel").values()) + list(posted("quick").values()), default=None)
        if last and now - last < MIN_GAP:
            print(f"A reel went up at {last:%H:%M} UTC (< 2.5 h ago): this slot is already done")
        else:
            if kind == "quick" and not waiting("quick"):
                print("No quick reel ready: posting a full reel in this quick slot")
                kind = "reel"
            morning = kind == "reel" and not force and (at.hour, at.minute) == MORNING
            ok = post(kind, *(["--morning"] if morning else []))
    pid = carousel_due()
    if pid:
        time.sleep(120)  # the carousel follows its reel a couple of minutes later, like before
        ok = post("carousel") and ok
    elif kind == "reel":
        print("Carousel: nothing due")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

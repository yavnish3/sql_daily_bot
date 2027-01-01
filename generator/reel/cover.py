"""Cover (1080x1920 JPG) of the voice Quick reels and the Challenge reels; Classic reels keep thumb.html. No AI, no internet.
Every text comes from the bank entry: topic, title / hook with its [[marked]] words, emoji.

    python cover.py out_dir QUK024 TYP012 ...      # look at covers (QUKnnn = entry nnn-24 of voice_bank.json)
"""
import asyncio
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
QUICK = os.path.join(os.path.dirname(HERE), "quick")
sys.path[:0] = [p for p in (HERE, QUICK) if p not in sys.path]
QUICK_THEMES = ["neon", "ocean", "fire", "candy", "matrix", "gold"]      # the same order as the old Quick covers
# pill text, [pill, its text, second glow, background]
TYPES = {"wrong_first": ("❌ GALTI PAKDO", ["#FF3B3B", "#fff", "#FFD23F", "#0B0607"]),
         "result_first": ("🎯 QUERY SOCHO", ["#FF7A1A", "#160800", "#FFD23F", "#0B0704"]),
         "junior_senior": ("🤓 JUNIOR vs SENIOR 😎", ["#FF4F9A", "#1A0510", "#B79BFF", "#0B060A"])}


def short(hook):
    """A very long hook: only the sentence with the marked words."""
    if len(re.sub(r"\[\[|\]\]", "", hook)) <= 45:
        return hook
    return next((s for s in re.split(r"(?<=[.!?])\s+|(?<=[.!?]\]\])\s+", hook) if "[[" in s), hook)


def weight(line, hint):
    """How much a query line matters on the cover: words of the topic / title first, then the kind of clause."""
    words = [w for w in re.findall(r"[A-Z]{2,}", hint) if w not in ("SQL", "ID", "HR")]
    w = 4 * sum(1 for x in set(words) if re.search(rf"\b{x}\b", line))
    if line.startswith("SELECT"):
        return w + (6 if re.search(r"CASE|OVER|DISTINCT|[A-Z_]{4,}\(|[-/%]", line) else 3.2 if "(" in line else 1)
    if re.search(r"ROLLUP|OFFSET", line):
        return w + 7
    return w + {"HAVING": 7, "WHERE": 6.5, "AND": 5, "UNION": 6, "LEFT": 5, "RIGHT": 5, "CROSS": 5, "JOIN": 5, "ORDER": 3, "LIMIT": 2.8, "GROUP": 2.6}.get(line.split()[0], .5)


def rough(rows):
    """Ugly line breaks: a short rest alone on a row, a row that starts with a comparison."""
    return sum(8 * (len(x.strip()) <= 6) + 6 * bool(re.match(r" +(=|<|>|!)", x)) for x, _ in rows if x.startswith("  ") or x == "SELECT")


def codes(lines, hint, key=None, brk=None):
    """Ways to draw the query, best first: [{px, rows: [[text, key line]]}]. brk = the line breaks of the bank entry. Whole lines only go ("..."), the rest is never changed."""
    from voice_quick import split
    w = [weight(x, hint) for x in lines]
    key = w.index(max(w)) if key is None else key
    ways, keep = [], list(range(len(lines)))

    def parts(x, n):
        cut = sorted(i for i in (x.find(b) for b in brk or []) if i > 0)
        mine = [("  " if a else "") + x[a:b].strip() for a, b in zip([0, *cut], [*cut, len(x)])]
        return [x] if len(x) <= n else mine if cut and max(map(len, mine)) <= n else split(x, n)

    while True:
        found = []
        for px in range(72, 46, -2):
            rows, last = [], -1
            try:
                for i in keep:
                    rows += [["...", False]] * (i > last + 1) + [[x, i == key] for x in parts(lines[i], int(930 / (px * .6)))]
                    last = i
            except ValueError:      # a word is longer than the row: smaller letters
                continue
            found.append({"px": px, "rows": rows + [["...", False]] * (last < len(lines) - 1)})
        ways += sorted(found, key=lambda c: 8 * len(c["rows"]) + rough(c["rows"]) - c["px"])      # big letters, but not many broken lines
        rest = [i for i in keep if i != key and i != 0] or [i for i in keep if i != key]
        if not rest:
            return ways
        keep.remove(min(rest, key=lambda i: w[i]))


def quick_data(plan, emoji):
    from make_reel import THEMES
    a, b, c, bg = THEMES[QUICK_THEMES[plan["n"] % len(QUICK_THEMES)]]
    return {"pill": f"🎯 SQL INTERVIEW Q #{plan['n']}", "topic": plan["topic"], "hook": plan["title"], "emoji": emoji,
            "codes": codes(plan["lines"], plan["topic"] + " " + plan["title"]), "colors": [b, "#0B0716", a, bg]}


def type_data(spec):
    """The code = the last (right) query, its lit line = the one that is not in the first query.
    GALTI PAKDO (user 2027-01-01): the WRONG query with no lit line, the viewer has to find the mistake."""
    pill, colors = TYPES[spec["type"]]
    hunt = spec["type"] == "wrong_first"
    query, other = (spec["queries"][0], spec["queries"][-1]) if hunt else (spec["queries"][-1], spec["queries"][0])
    q = query["lines"]
    new = [i for i, x in enumerate(q) if x not in other["lines"]]
    hint = spec["topic"] + " " + spec["hook"]["show"]
    ways = codes(q, hint, max(new, key=lambda i: weight(q[i], hint)) if new else None, query.get("brk"))
    if hunt:
        ways = [{**c, "rows": [[x, False] for x, _ in c["rows"]]} for c in ways]
    return {"pill": pill, "topic": spec["topic"], "hook": short(spec["hook"]["show"]), "emoji": spec["sticker"],
            "codes": ways, "colors": colors}


async def render_all(jobs):
    """[(data, out_jpg)] with one browser. Raises when a text does not fit."""
    from playwright.async_api import async_playwright
    fonts = open(f"{QUICK}/fonts/fonts.css", encoding="utf-8").read().replace("url(fonts/", f"url(file://{QUICK}/fonts/")
    page = open(f"{HERE}/cover.html", encoding="utf-8").read().replace("__FONTS__", fonts)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1080, "height": 1920})
        for data, out in jobs:
            tmp = os.path.abspath(out) + ".html"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(page.replace("__COVER__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")))
            try:
                await pg.goto("file://" + tmp)
                await pg.wait_for_function("window.ready === true", timeout=20000)
                if await pg.evaluate("window.bad.length"):
                    raise ValueError(f"cover: {await pg.evaluate('window.bad')} of {data['topic']} does not fit")
                await pg.wait_for_timeout(100)
                await pg.screenshot(path=out, type="jpeg", quality=92)
            finally:
                os.remove(tmp)
        await b.close()


def quick_cover(plan, emoji, out_jpg):
    asyncio.run(render_all([(quick_data(plan, emoji), out_jpg)]))
    return out_jpg


def type_cover(spec, out_jpg):
    asyncio.run(render_all([(type_data(spec), out_jpg)]))
    return out_jpg


if __name__ == "__main__":
    qb = json.load(open(f"{QUICK}/voice_bank.json", encoding="utf-8"))
    tb = {t["id"]: t for t in json.load(open(os.path.join(os.path.dirname(HERE), "type_bank.json"), encoding="utf-8"))}
    os.makedirs(sys.argv[1], exist_ok=True)
    asyncio.run(render_all([(type_data(tb[i]) if i in tb else quick_data({**qb[int(i[3:]) - 24], "n": int(i[3:])}, qb[int(i[3:]) - 24]["emoji"]),
                             f"{sys.argv[1]}/{i}.jpg") for i in sys.argv[2:]]))

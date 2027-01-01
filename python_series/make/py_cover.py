"""The cover of a Python reel (py_cover.html over the reel's own scene). Every text comes from scripts/PYTxxx.json, no AI:
code and result are one block of "code" / "out" (make.run_code has run it), a reel without code shows the list of its cards.

    python py_cover.py OUT_DIR [PYT009 ...]      # look at covers, no voice, no AI
"""
import asyncio
import json
import os
import re
import sys

H = os.path.dirname(os.path.abspath(__file__))
WORD = r"[A-Za-z_]\w*|\d+(?:\.\d+)?"
SIGN = r"[-+*/%=<>!#]+"


def block(r):
    """The code block that belongs to the hook: its result or words are in the hook, the topic's words are in its code; else the first."""
    if isinstance(r.get("cover"), int):             # a script may say it itself
        return r["cover"]
    hook, label, kind = r["hook"], r["label"], r["kind"]
    said = [w.strip(",.!?:;\"'") for w in hook.split()]
    fewest = min(len(c.split("\n")) for c in r["code"])
    best, top = 0, -1
    for k, (code, out) in enumerate(zip(r["code"], r["out"])):
        words, signs = set(re.findall(WORD, code.lower())), set(re.findall(SIGN, code))
        s = 6 * bool(out and not re.search(rf"(?m)^{re.escape(out)}\b *=", code) and (out in said or any(re.fullmatch(r"\d+\.\d+", w) and out.startswith(w) for w in said)))
        s += 3 * len((set(re.findall(WORD, label)) & words - {"print", "code"}) | (set(re.findall(SIGN, label)) & signs))
        s += len(set(re.findall(WORD, hook.lower())) & words - {"ek", "aur", "ye", "ka", "ki", "ke", "se", "print", "pinky", "bunty", "golu", "boss"})
        s += 4 * (wrong(r, k) and (kind.startswith(("Galti", "Junior")) or "error" in hook.lower()))
        s += 5 * ("1 line" in hook + label and len(code.split("\n")) == fewest)
        if s > top:
            best, top = k, s
    return best


def wrong(r, k):
    """Red only when the script itself shows this result as a mistake."""
    out, outs = r["out"][k], r["out"]
    if "Error" in out or any(isinstance(c := t["v"].get("code"), dict) and c.get("bad") and "\n".join(c["l"]) == r["code"][k] for t in r["talk"]):
        return True
    return (r["kind"].startswith(("Galti", "Junior")) and k == 0 and len(outs) > 1 and out != outs[1] and bool(out)
            and out not in ("True", "False") and f"Python bola {out}" not in r["hook"])


def data(r):
    d = {"n": int(r["id"][3:]), "label": r["label"], "hook": r["hook"], "file": "main.py", "code": [], "out": [], "error": False, "bad": False, "list": None}
    if r["code"]:
        k = block(r)
        out = r["out"][k]
        return {**d, "code": r["code"][k].split("\n"), "out": out.split("\n") if out else [], "error": "Error" in out, "bad": wrong(r, k)}
    parts = [(t["v"]["ct"], t["v"]["cards"]) for t in r["talk"] if t["v"].get("ct") and t["v"].get("cards")]
    if not parts:
        raise ValueError("no code and no list")
    rows = [c[0].partition(" ")[::2] for c in parts] if len(parts) > 2 else [("✅", c[0]) for _, cards in parts for c in cards]
    return {**d, "file": "python", "list": [list(x) for x in rows][:8]}


async def draw(pg, pid, out_jpg):
    """pg = the open scene of the reel. Raises when something does not fit (the caller then takes the old cover)."""
    import type_reel
    r = json.load(open(f"{H}/scripts/{pid}.json", encoding="utf-8"))
    html = open(f"{H}/py_cover.html", encoding="utf-8").read()
    css, js = re.search(r"<style>(.*?)</style>", html, re.S)[1], re.search(r"<script>(.*?)</script>", html, re.S)[1]
    try:
        await pg.add_style_tag(content=re.sub(r"</?style>", "", type_reel.fonts()) + css)
        await pg.evaluate("Promise.all([\"800 60px 'Bricolage Grotesque'\",\"700 60px 'JetBrains Mono'\",\"800 30px Inter\"].map(f => document.fonts.load(f, 'A₹')))")
        await pg.add_script_tag(content=js)
        bad = await pg.evaluate("c => pyCover(c)", data(r))
        if bad:
            raise ValueError(f"does not fit: {bad}")
        await pg.wait_for_timeout(200)
        await pg.screenshot(path=out_jpg, type="jpeg", quality=92)
    except Exception:
        await pg.evaluate("window.pyCoverOff && pyCoverOff()")
        raise


async def samples(folder, ids):
    import make as K
    from playwright.async_api import async_playwright
    os.makedirs(folder, exist_ok=True)
    gate = asyncio.Semaphore(6)

    async def one(pid):
        async with gate, async_playwright() as pw:
            r, wd = K.load(pid), f"{K.OUT}/{pid}"
            os.makedirs(wd, exist_ok=True)
            d = K.timeline(r, *K.guess(r))
            d["env"] = [[.3] * 99 for _ in d["s"]]
            b, pg = await K.T.open_page(pw, K.scene(d, wd), [])
            try:
                await draw(pg, pid, f"{folder}/{pid}.jpg")
                print(pid, await pg.evaluate("window.cvInfo || 'list'"), block(r) if r["code"] else "")
            except Exception as e:  # noqa: BLE001
                print(pid, "FAILED", str(e)[:300])
            await b.close()
    await asyncio.gather(*[one(p) for p in ids or K.scripts()])


if __name__ == "__main__":
    sys.path.insert(0, H)
    asyncio.run(samples(sys.argv[1], sys.argv[2:]))

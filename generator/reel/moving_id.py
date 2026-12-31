"""The page name moves (user 2026-12-31): always at one edge it could be cropped away by people who re-use the reels.
Before the real render the page is looked at every STEP seconds; the name then goes to a place that stays empty for the whole visit
(no code, table, caption or emoji), somewhere else every few seconds, mostly in the middle of the screen. No empty place = the old
place at the edge. Any problem here = the old fixed name; it never stops a reel. No AI, no extra library (ffmpeg + plain Python)."""
import subprocess

STEP, S = .25, 4                    # look every .25 s, at a quarter of the size
W, HT, PAD = 268, 48, 12            # the name on the screen, and the empty space around it
STAY, LEAST, FADE = 5.0, 1.75, .3   # seconds at one place
XS = tuple(range(56, 757, 100))      # left edges
YS = range(150, 1561, 30)           # below 1560 Instagram's own text covers it
LEFT, RIGHT = 240, 110              # no letters this near on its left / right: "FROM vehicles @the30secdev" looks like code
BLINK = 1.25                        # no empty place for less than this: no name at all, instead of a jump to the edge and back
EDGE, EDGE_AVG = 7, 2.5             # the border of a box = a jump between two pixel rows, strong AND along the whole row (not dots, not a grid)
FLAT, DARK = 28, 105                # an empty place: nearly one colour, and dark enough for white letters

JS = """(v) => { const old = document.querySelector('#handle, #hd'), txt = (old && old.textContent) || '@the30secdev';
if (old) old.style.visibility = 'hidden';
const e = document.createElement('div'); e.id = 'wm'; e.textContent = txt;
e.style.cssText = 'position:fixed;z-index:99999;width:%dpx;height:%dpx;line-height:%dpx;text-align:center;font:600 33px/%dpx Inter,system-ui,sans-serif;letter-spacing:0;color:#fff;text-shadow:0 0 8px rgba(0,0,0,.55);white-space:nowrap;pointer-events:none;opacity:0';
document.body.appendChild(e); const draw = window.renderFrame;
window.renderFrame = t => { const r = draw(t), k = v.find(x => t >= x[0] && t < x[1]);
  if (old) old.style.visibility = k && k[2] == null && !k[5] ? 'visible' : 'hidden';
  if (!k || k[2] == null) e.style.opacity = 0;
  else { e.style.left = k[2] + 'px'; e.style.top = k[3] + 'px';
    e.style.opacity = .62 * Math.max(0, Math.min(1, k[0] <= 0 ? 1 : (t - k[0]) / %s, k[4] ? 1 : (k[1] - t) / %s)); }
  return r; }; }""" % (W, HT, HT, HT, FADE, FADE)


def empty_places(jpgs):
    """For every picture the set of (x, y) places where the name fits."""
    w, h = 1080 // S, 1920 // S
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-i", "-", "-vf", f"scale={w}:{h}:flags=area",
                          "-pix_fmt", "gray", "-f", "rawvideo", "-"], input=b"".join(jpgs), capture_output=True, check=True).stdout
    if len(raw) != w * h * len(jpgs):
        raise RuntimeError("pictures could not be read")
    out = []
    for n in range(len(jpgs)):
        f, free = n * w * h, set()
        for x in XS:
            a, b = (x - PAD) // S, (x + W + PAD) // S
            rows = [raw[f + r * w + a:f + r * w + b] for r in range(h)]
            lo, hi = [min(r) for r in rows], [max(r) for r in rows]
            avg = [sum(r) / len(r) for r in rows]
            edge = [False] + [abs(avg[r] - avg[r - 1]) > EDGE_AVG and max(abs(m - n) for m, n in zip(rows[r], rows[r - 1])) > EDGE
                              for r in range(1, h)]
            left, right = max(0, (x - LEFT) // S), min(w, (x + W + RIGHT) // S)
            for y in YS:
                p, q = (y - PAD) // S, (y + HT + PAD) // S
                top = max(hi[p:q])
                if top <= DARK and top - min(lo[p:q]) <= FLAT and not any(edge[p + 1:q]) and \
                        all(max(raw[f + r * w + left:f + r * w + right]) <= DARK for r in range(y // S, (y + HT) // S)):
                    free.add((x, y))
        out.append(free)
    return out


def visits(free, dur):
    """[[from, to, x, y, last, hide]]: x = None -> the old place (hide = 1: too short for a jump, no name)."""
    n, need, out, i, used = len(free), round(LEAST / STEP), [], 0, []
    while i < n:
        best = None
        for c in free[i]:
            k = i
            while k < n and k - i < STAY / STEP and c in free[k]:
                k += 1
            if k - i < need and k < n:
                continue
            x, y = c
            if used and abs(x - used[-1][0]) < 190 and abs(y - used[-1][1]) < 260:
                continue
            middle = 1 - min(1, abs(y - 850) / 700)                     # a crop there cuts the reel itself
            score = (k - i) * STEP / STAY * 2 + middle * 1.2 - .7 * sum(abs(x - a) < 190 and abs(y - b) < 200 for a, b in used[-4:])
            if best is None or (score, c) > best[0]:
                best = ((score, c), k)
        if best:
            (_, c), k = best
            out.append([i * STEP, k * STEP, c[0], c[1], 0])
            used.append(c)
            i = k
        else:
            if out and out[-1][2] is None:
                out[-1][1] = (i + 1) * STEP
            else:
                out.append([i * STEP, (i + 1) * STEP, None, None, 0])
            i += 1
    out[-1][1], out[-1][4] = dur + 1, 1
    for v in out:
        v.append(int(v[2] is None and v[1] - v[0] < BLINK))
    return out


async def plan(open_page, dur):
    """open_page() -> (browser, page), ready to draw. -> visits, or None (= the name stays where it was)."""
    b = None
    try:
        b, pg = await open_page()
        await pg.evaluate("() => { const o = document.querySelector('#handle, #hd'); if (o) o.style.opacity = 0; }")
        pics, t = [], 0
        while t < dur:
            await pg.evaluate(f"window.renderFrame({t})")
            pics.append(await pg.screenshot(type="jpeg", quality=80, timeout=90000))
            t += STEP
        free = empty_places(pics)
        # a visit must also be empty at the moment after it: only places free in this AND the next picture count
        free = [a & c for a, c in zip(free, free[1:] + free[-1:])]
        v = visits(free, dur)
        at = sum(x[1] - x[0] for x in v if x[2] is not None)
        print(f"  page name: {sum(x[2] is not None for x in v)} places, {min(100, round(100 * at / (dur + 1)))} % of the time away from the edge", flush=True)
        return v
    except Exception as e:  # noqa: BLE001
        print(f"  page name stays at its place ({type(e).__name__}: {str(e)[:120]})", flush=True)
        return None
    finally:
        if b:
            await b.close()


async def put(pg, v):
    if v:
        await pg.evaluate(JS, v)

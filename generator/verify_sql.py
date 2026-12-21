"""Run a post's query on its own sample table (DuckDB) and compare with the result slide.

verify(c) -> (status, message)
  "ok"       query ran and the result slide matches
  "mismatch" query ran but the result slide shows different rows   -> the post is wrong
  "bad"      the query refers to a column the sample table does not have -> the post is wrong
  "skip"     cannot check (dialect-only function, a second table that is not shown, no tables, ...)
"""

import re

MYSQL_FIX = [  # small MySQL -> DuckDB rewrites so common interview queries can run
    (r"\bDATE_FORMAT\s*\(", "strftime("),
    (r"\bIFNULL\s*\(", "coalesce("),
    (r"\bNOW\s*\(\s*\)", "current_timestamp"),
    (r"\bCURDATE\s*\(\s*\)", "current_date"),
    (r"\bDATEDIFF\s*\(\s*([^,()]+?)\s*,\s*([^,()]+?)\s*\)", r"date_diff('day', CAST(\2 AS DATE), CAST(\1 AS DATE))"),
]


def clean(v):
    return re.sub(r"\*\*|\[\[|\]\]", "", str(v)).strip()


def num(v):
    s = clean(v).replace(",", "").rstrip("%")
    try:
        return float(s)
    except ValueError:
        return None


def same(a, b):
    x, y = num(a), num(b)
    if x is not None and y is not None:
        return abs(x - y) <= max(0.011, abs(y) * 0.005)  # 66.67 vs 66.666..
    sa, sb = clean(a).lower(), clean(b).lower()
    if sa in ("null", "none", "-", "") and sb in ("null", "none", "-", ""):
        return True
    return sa == sb or sa[:10] == sb[:10] and len(sa) >= 10  # dates vs timestamps


def table_name(code):
    m = re.search(r"\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)", code, re.I)
    return m.group(1) if m else None


def verify(c):
    try:
        import duckdb
    except ImportError:
        return "skip", "duckdb not installed"
    s = c.get("slides", [])
    code = next((x.get("code") for x in s if x.get("type") == "code" and x.get("code")), None)
    tables = [x for x in s if x.get("type") == "table" and x.get("columns") and x.get("rows")]
    if not code or len(tables) < 2:
        return "skip", "no query or no sample/result tables"
    sample, result = tables[0], tables[-1]
    name = table_name(code)
    if not name:
        return "skip", "no FROM table in the query"
    cols = [re.sub(r"\W", "_", clean(h)).lower() for h in sample["columns"]]
    db = duckdb.connect()
    defs = []
    for k, col in enumerate(cols):
        vals = [r[k] for r in sample["rows"] if k < len(r)]
        kind = "DOUBLE" if all(num(v) is not None or clean(v).lower() == "null" for v in vals) else "VARCHAR"
        if kind == "VARCHAR" and all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", clean(v)) for v in vals if clean(v).lower() != "null"):
            kind = "DATE"
        defs.append((col, kind))
    db.execute(f'CREATE TABLE "{name}" (' + ", ".join(f'"{c_}" {t}' for c_, t in defs) + ")")
    for r in sample["rows"]:
        vals = []
        for (col, kind), v in zip(defs, r):
            v = clean(v)
            vals.append(None if v.lower() == "null" else (float(v.replace(",", "")) if kind == "DOUBLE" else v))
        db.execute(f'INSERT INTO "{name}" VALUES (' + ",".join("?" * len(vals)) + ")", vals)
    q = code
    for a, b in MYSQL_FIX:
        q = re.sub(a, b, q, flags=re.I)
    q = re.sub(r"%Y-%m", "%Y-%m", q)
    try:
        got = db.execute(q).fetchall()
    except Exception as e:  # noqa: BLE001
        msg = str(e).split("\n")[0]
        if re.search(r"Table with name .* does not exist", msg):
            return "skip", f"uses another table not shown on the slides ({msg[:80]})"
        if re.search(r'Referenced column "?(\w+)"? not found', msg):
            col = re.search(r'Referenced column "?(\w+)"? not found', msg).group(1)
            return "bad", f'the query uses column "{col}" but the sample table has only {", ".join(cols)}'
        return "skip", f"could not run in DuckDB ({msg[:90]})"
    want = [[clean(v) for v in row] for row in result["rows"]]
    if len(got) != len(want):
        return "mismatch", f"the query returns {len(got)} rows but the result slide shows {len(want)}: real result = {got[:5]}"
    left = [list(r) for r in got]
    for row in want:  # order-insensitive row match, column by column
        hit = next((g for g in left if len(g) >= len(row) and all(same(g[i], row[i]) for i in range(len(row)))), None)
        if hit is None:
            hit = next((g for g in left if len(g) == len(row) and sorted(map(str, g)) and
                        all(any(same(x, y) for x in g) for y in row)), None)
        if hit is None:
            return "mismatch", f"result slide row {row} is not what the query returns; real result = {got[:5]}"
        left.remove(hit)
    return "ok", f"query ran on the sample table: {len(got)} rows match the result slide"

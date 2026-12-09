"""Parse Baseball-Reference register team pages (KBO) into per-club player lines.

Each club page holds the club's batting, pitching and per-position fielding tables and its
roster (with birth dates), so a traded player has one line per club and can be matched to
data/hb.json by birth date.

    python3 scripts/bref.py data/sources/2026/bref_2026.json team_*.html

The pages are the ten club pages linked from the league page
(https://www.baseball-reference.com/register/league.cgi?id=163dcec5 for 2026), saved locally.
"""
import html
import re
from pathlib import Path

TEAM = {"Hanwha Eagles": "한화", "Samsung Lions": "삼성", "Doosan Bears": "두산", "Kia Tigers": "KIA", "KIA Tigers": "KIA",
        "Kiwoom Heroes": "키움", "Lotte Giants": "롯데", "NC Dinos": "NC", "SSG Landers": "SSG", "KT Wiz": "KT",
        "LG Twins": "LG"}


def _table(s, tid):
    m = re.search(r'<table[^>]*id="%s".*?</table>' % tid, s, re.S)
    if not m:
        return []
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(0), re.S):
        cells = dict()
        pid = re.search(r'register/player\.fcgi\?id=([^"&]+)', tr)
        for k, v in re.findall(r'data-stat="([^"]+)"[^>]*>(.*?)</t[dh]>', tr, re.S):
            cells[k] = html.unescape(re.sub(r"<[^>]+>", "", v)).strip()
        if pid and cells.get("player"):
            cells["pid"] = pid.group(1)
            out.append(cells)
    return out


def team_page(path):
    s = Path(path).read_text(encoding="utf-8").replace("<!--", "").replace("-->", "")
    title = re.search(r"<title>\s*\d{4}\s+(.*?)\s+(?:Statistics|Roster|-|\|)", s)
    name = title.group(1).strip() if title else ""
    team = next((v for k, v in TEAM.items() if k in name), None)
    if team is None:
        team = next(v for k, v in TEAM.items() if k in s[:5000])
    roster = {r["pid"]: r for r in _table(s, "standard_roster")}
    field = {}
    for pos in ("C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "P"):
        for r in _table(s, "team_fielding_" + pos):
            field.setdefault(r["pid"], {})[pos] = r
    return {"team": team, "bat": _table(s, "team_batting"), "pit": _table(s, "team_pitching"), "roster": roster, "field": field}


def num(x, k):
    v = (x.get(k) or "").replace(",", "")
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return 0


def outs(ip):
    if not ip:
        return 0
    w, _, f = str(ip).partition(".")
    return int(w or 0) * 3 + int(f or 0)


def dob(r):
    """roster date_of_birth → YYYYMMDD int (0 if unknown)."""
    d = (r or {}).get("date_of_birth", "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", d)
    if m:
        return int("".join(m.groups()))
    import datetime
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return int(datetime.datetime.strptime(d, fmt).strftime("%Y%m%d"))
        except ValueError:
            pass
    return 0


BAT_KEYS = ("G", "PA", "AB", "R", "H", "2B", "3B", "HR", "RBI", "SB", "CS", "BB", "SO", "GIDP", "HBP", "SH", "SF", "IBB")
PIT_KEYS = ("W", "L", "G", "GS", "CG", "SV", "IP", "H", "R", "ER", "HR", "BB", "IBB", "SO", "HBP", "batters_faced")
FLD_KEYS = ("G", "Inn_def", "PO", "A", "E_def")


def compact(paths):
    """Club pages → the few columns the season scripts read (kept in data/sources/<Y>/bref_<Y>.json)."""
    out = {}
    for p in sorted(paths):
        t = team_page(p)
        born = {pid: dob(r) for pid, r in t["roster"].items()}
        keep = lambda l, ks: {"pid": l["pid"], "name": l["player"].rstrip("*#"), "dob": born.get(l["pid"], 0), **{k: l.get(k, "") for k in ks}}
        out[t["team"]] = {
            "bat": [keep(l, BAT_KEYS) for l in t["bat"]],
            "pit": [keep(l, PIT_KEYS) for l in t["pit"]],
            "field": {pid: {pos: {k: v.get(k, "") for k in FLD_KEYS} for pos, v in f.items()} for pid, f in t["field"].items()},
        }
    return out


if __name__ == "__main__":   # python3 scripts/bref.py OUT.json team_page.html ...
    import json
    import sys
    data = compact(sys.argv[2:])
    Path(sys.argv[1]).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(sys.argv[1], {k: (len(v["bat"]), len(v["pit"])) for k, v in data.items()})

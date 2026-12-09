"""Add one new season to data/ from the KBO season CSVs (Kaggle "KBO Player Dataset" layout).

    python3 scripts/add_season.py 2026 BATTING.csv PITCHING.csv [--standings data/sources/2026/standings.json]

    (add --bref data/sources/2026/bref_2026.json --bref-prev data/sources/2026/bref_2025.json to take
     GS, IBB and fielding from Baseball-Reference; see "Baseball-Reference" below)

The CSVs are the yearly tables (Id, Player, Born, Position, BatThrow, Career, Season, Team, …) for
every season up to the new one. They carry the classic counting stats but not WAR, games started
or intentional walks, which the game needs, so those are estimated from models fitted on the
seasons already in data/ (where the original dataset had them):

- GS: share of games started from outs per game, saves, holds and decisions (OLS on 2008~),
  clear starters (13+ outs a game, no saves/holds) start every game, short relievers none, then
  each club's total is scaled to its 144 games. Holdout 2025: mean error 0.5 starts.
- IBB: the player's own IBB/BB rate over his last three seasons, regressed toward the league.
- WAR: batters on batting runs (wOBA vs league), positional and replacement credit by PA,
  SB/CS and GDP; pitchers on runs allowed and FIP vs league by innings, saves and holds.
  Both add half the player's last-season residual (his fielding/park that the box score misses).
  Holdout 2025: batters RMSE 0.47 WAR (R² .93), pitchers RMSE 0.33 (R² .96).

The CSV lists a traded player once, at his final club, so he gets one row there. Fielding for a
returning batter carries over from his last season (positions, familiarity, error rate); a new
batter gets his listed position only, at league-average error rate. Left/right splits (sp) are not
available for the new season and stay neutral. League constants come from the CSV totals, scaled
by how the same formulas compare with data/lg.json over the two previous seasons.

Baseball-Reference (--bref, scripts/bref.py output): each CSV line is matched to a B-Ref player by
birth date and PA/outs (summed over his clubs). A matched line takes the actual GS and IBB, and a
matched batter's fielding is rebuilt from his B-Ref position games, putouts, assists and errors
(see fielding()); unmatched lines keep the estimates above. lg IBB/PA and outs per start/relief
appearance come from the B-Ref totals, scaled by last season's B-Ref totals vs data/lg.json.
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import jsonio

POSADJ = {"C": 12.5, "SS": 7.5, "2B": 2.5, "3B": 2.5, "CF": 2.5, "LF": -7.5, "RF": -7.5, "1B": -12.5, "DH": -17.5}
POS8 = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF"]
MIN_PA, MIN_OUTS = 30, 15          # the thresholds data/rows.json already uses
ASIA = ("일본", "호주", "대만", "홍콩", "필리핀", "인도네시아", "태국", "베트남", "몽골", "싱가포르", "말레이시아")
ASIA_FROM = 2026                   # KBO 아시아쿼터: one extra foreign player per club from 2026


# ── small linear algebra (no numpy in the repo) ──
def ols(X, y):
    k = len(X[0])
    A = [[sum(r[i] * r[j] for r in X) for j in range(k)] for i in range(k)]
    b = [sum(r[i] * t for r, t in zip(X, y)) for i in range(k)]
    for c in range(k):                       # Gauss-Jordan with partial pivoting
        p = max(range(c, k), key=lambda r: abs(A[r][c]))
        A[c], A[p], b[c], b[p] = A[p], A[c], b[p], b[c]
        for r in range(k):
            if r != c and A[c][c]:
                f = A[r][c] / A[c][c]
                A[r] = [a - f * x for a, x in zip(A[r], A[c])]
                b[r] -= f * b[c]
    return [b[i] / A[i][i] if A[i][i] else 0.0 for i in range(k)]


dot = lambda a, b: sum(x * y for x, y in zip(a, b))


def num(x, k):
    v = (x.get(k) or "").strip()
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return 0


def outs_of(s):
    o = 0
    for t in (s or "").split():
        if "/" in t:
            o += int(t.split("/")[0])
        elif t.isdigit():
            o += int(t) * 3
    return o


def born(x):
    return int(x["Born"].replace("-", "")) if x.get("Born") else 0


def read_csv(p):
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def woba(T):
    s1 = T["H"] - T["2B"] - T["3B"] - T["HR"]
    d = T["AB"] + T["BB"] + T["HBP"] + T["SF"]
    return (0.69 * T["BB"] + 0.72 * T["HBP"] + 0.89 * s1 + 1.27 * T["2B"] + 1.62 * T["3B"] + 2.1 * T["HR"]) / d if d else 0


BK = ("PA", "AB", "H", "2B", "3B", "HR", "RBI", "BB", "HBP", "SO", "SB", "CS", "GDP", "SF", "R")
PK = ("ER", "R", "H", "HR", "BB", "HBP", "SO", "G", "W", "L", "SV", "HLD", "CG", "TBF")


# ── Baseball-Reference season (scripts/bref.py output): actual GS, IBB and fielding ──
OF = ("LF", "CF", "RF")
K_REL, A_ERR = 150, -6.82          # fitted on 2025 (B-Ref fielding vs data/rows.json); see data/README.md


class load_bref:
    def __init__(self, path):
        D = json.loads(Path(path).read_text(encoding="utf-8"))
        self.lines = {0: defaultdict(list), 1: defaultdict(list)}      # (t, dob) → per-player aggregate
        agg = {}
        for team, T in D.items():
            for t, key in ((0, "bat"), (1, "pit")):
                for l in T[key]:
                    a = agg.setdefault((t, l["pid"]), {"dob": l["dob"], "size": 0, "H": 0, "G": 0, "IBB": 0, "GS": 0,
                                                       "o": 0, "field": defaultdict(Counter)})
                    a["size"] += num(l, "PA") if t == 0 else outs_ip(l["IP"])
                    for k in ("H", "G", "IBB", "GS"):
                        a[k] += num(l, k)
                    if t == 1:
                        a["o"] += outs_ip(l["IP"])
            for pid, f in T["field"].items():
                if (0, pid) in agg:
                    for p, v in f.items():
                        if p in POS8:
                            for k in ("G", "PO", "A", "E_def"):
                                agg[(0, pid)]["field"][p][k] += num(v, k)
        for (t, pid), a in agg.items():
            self.lines[t][a["dob"]].append(a)
        self.agg = agg
        E, C = Counter(), Counter()
        for (t, pid), a in agg.items():
            for p, v in a["field"].items():
                g = "OF" if p in OF else p
                E[g] += v["E_def"]; C[g] += v["PO"] + v["A"] + v["E_def"]
        self.lr = {g: E[g] / C[g] for g in C if C[g]}

    def line(self, t, c, size):
        """The B-Ref player for a CSV line: same birth date and PA/outs, else (B-Ref birth dates are
        sometimes off) the only player with the same PA/outs and hits. None when B-Ref has no match."""
        cand = [a for a in self.lines[t].get(born(c), []) if a["size"] == size]
        if not cand:
            cand = [a for (u, _), a in self.agg.items() if u == t and a["size"] == size and a["H"] == num(c, "H")]
        return cand[0] if len(cand) == 1 else None

    def lgraw(self):
        """lg[16] IBB/PA, lg[18] outs per start, lg[19] outs per relief appearance (before scaling)."""
        pa = sum(a["size"] for (t, _), a in self.agg.items() if t == 0)
        ibb = sum(a["IBB"] for (t, _), a in self.agg.items() if t == 0)
        so = ro = starts = apps = 0
        for (t, _), a in self.agg.items():
            if t == 1 and a["G"]:
                s = a["o"] * a["GS"] / a["G"]
                so += s; ro += a["o"] - s; starts += a["GS"]; apps += a["G"] - a["GS"]
        return {16: ibb / pa, 18: so / starts, 19: ro / apps}


def outs_ip(ip):
    w, _, f = str(ip or "0").partition(".")
    return int(w or 0) * 3 + int(f or 0)


def fielding(br, fld, lr):
    """posIdx name, posMask and field data from a batter's B-Ref fielding lines.
    Positions: 10+ games or 20%+ of his fielding games. Main: most games (DH if he fielded in under
    half his games). Familiarity 100 at the main spot, else games/60. Error rate vs league, regressed
    with 150 chances (outfield pooled); the stored extra error rate away from the main spot follows
    the 2025 fit."""
    F = br["field"]
    fg = sum(v["G"] for v in F.values())
    if not fg:
        return "DH", 0, [8]
    main = max(F, key=lambda p: (F[p]["G"], -POS8.index(p)))
    mask = 0
    for p, v in F.items():
        if v["G"] >= 10 or v["G"] >= 0.2 * fg or p == main:
            mask |= 1 << POS8.index(p)
    grp = defaultdict(lambda: [0, 0])
    for p, v in F.items():
        g = "OF" if p in OF else p
        grp[g][0] += v["E_def"]; grp[g][1] += v["PO"] + v["A"] + v["E_def"]

    def rel(p):
        g = "OF" if p in OF else p
        e, ch = grp[g]
        return ((e + K_REL * lr[g]) / (ch + K_REL)) / lr[g]
    j = POS8.index(main)
    rm = rel(main)
    base = (rm - 1) * fld[main][0] * fld[main][1] * 144
    d = [j]
    for k in range(8):
        if not (mask >> k) & 1:
            continue
        p = POS8[k]
        r = rel(p)
        if p == main:
            d += [100, 0, round(r * 100)]
        else:
            fam = min(100, round(F[p]["G"] / 60 * 100))
            err = round(A_ERR * ((r - 1) * fld[p][0] * fld[p][1] * 144 - base))
            d += [fam, err, round(r * 100)]
    lp = "DH" if fg < 0.5 * br["G"] else main
    return lp, mask, d


def main(Y, bat_csv, pit_csv, standings=None, bref=None, bref_prev=None):
    B, P = read_csv(bat_csv), read_csv(pit_csv)
    BR = load_bref(bref) if bref else None
    fld = jsonio.load("field")
    rows, names, teams, pos, hb, lg = (jsonio.load(k) for k in ("rows", "names", "teams", "pos", "hb", "lg"))
    if any(r[3] + 1982 == Y for r in rows):
        sys.exit(f"{Y} is already in data/rows.json")
    nm = lambda r: names[r[1]]
    bd_of = lambda i: (hb.get(str(i)) or [0, 0])[1]
    by_y = lambda X, y: [x for x in X if x["Season"] == str(y)]

    # league totals per season from the CSV
    LB, LP = {}, {}
    for y in range(2008, Y + 1):
        LB[y] = Counter({k: sum(num(x, k) for x in by_y(B, y)) for k in BK})
        q = Counter({k: sum(num(x, k) for x in by_y(P, y)) for k in PK})
        q["o"] = sum(outs_of(x["IP"]) for x in by_y(P, y))
        LP[y] = q

    # rows ↔ CSV lines (same name, birth date, season, and the full season's numbers)
    cb = {(x["Player"], born(x), int(x["Season"])): x for x in B}
    cp = {(x["Player"], born(x), int(x["Season"])): x for x in P}
    multi = Counter((r[5], r[3], r[0]) for r in rows)

    # ── GS model ──
    def gs_feats(G, o, SV, HLD, W, L, CG):
        og = o / G
        return [1, og, og * og, SV / G, HLD / G, (W + L) / G, min(og, 18) * (W + L) / G, CG / G]
    X, yv = [], []
    for r in rows:
        y = r[3] + 1982
        if r[0] != 1 or y < 2008 or multi[(r[5], r[3], 1)] > 1:
            continue
        c = cp.get((nm(r), bd_of(r[5]), y))
        if c and num(c, "G") and outs_of(c["IP"]) == r[10]:
            X.append(gs_feats(num(c, "G"), r[10], num(c, "SV"), num(c, "HLD"), num(c, "W"), num(c, "L"), num(c, "CG")))
            yv.append(r[17] / num(c, "G"))
    gsb = ols(X, yv)

    def est_gs(lines, games):
        raw = []
        for c in lines:
            G, o = num(c, "G"), outs_of(c["IP"])
            if not G:
                raw.append(0); continue
            g = max(0.0, min(1.0, dot(gs_feats(G, o, num(c, "SV"), num(c, "HLD"), num(c, "W"), num(c, "L"), num(c, "CG")), gsb))) * G
            if o / G >= 13 and num(c, "SV") + num(c, "HLD") <= 1:
                g = G
            elif o / G < 3.6:
                g = 0
            raw.append(g)
        out, tot = [], defaultdict(float)
        for c, g in zip(lines, raw):
            tot[c["Team"]] += g
        for c, g in zip(lines, raw):
            t = tot[c["Team"]]
            out.append(round(min(num(c, "G"), g * games[c["Team"]] / t)) if t else 0)
        return out

    # ── WAR models ──
    lw = {y: woba(LB[y]) for y in LB}

    def lgp(y):
        L = LP[y]; ip = L["o"] / 3
        return 9 * L["R"] / ip, (13 * L["HR"] + 3 * (L["BB"] + L["HBP"]) - 2 * L["SO"]) / ip

    def bfe(c, y, pm):
        T = Counter({k: num(c, k) for k in BK})
        return [(woba(T) - lw[y]) / 1.2 * T["PA"], T["PA"] / 616 * POSADJ[pm], T["PA"] / 616 * 20,
                0.2 * T["SB"] - 0.4 * T["CS"], T["GDP"]]

    def pfe(c, y):
        o = outs_of(c["IP"]); ip = o / 3
        lra, lfip = lgp(y)
        fip = (13 * num(c, "HR") + 3 * (num(c, "BB") + num(c, "HBP")) - 2 * num(c, "SO")) / ip if ip else 0
        ra = 9 * num(c, "R") / ip if ip else 0
        return [(lra - ra) * ip / 9, (lfip - fip) * ip / 9, ip, num(c, "SV"), num(c, "HLD")]

    BD, PD = [], []
    for r in rows:
        y = r[3] + 1982
        if y < 2012 or multi[(r[5], r[3], r[0])] > 1:
            continue
        k = (nm(r), bd_of(r[5]), y)
        if r[0] == 0 and k in cb and num(cb[k], "PA") == r[10]:
            BD.append((y, r[5], bfe(cb[k], y, pos[r[4]]), r[6] / 100))
        elif r[0] == 1 and k in cp and outs_of(cp[k]["IP"]) == r[10]:
            PD.append((y, r[5], pfe(cp[k], y), r[6] / 100))
    wb = ols([d[2] for d in BD], [d[3] for d in BD])
    wp = ols([d[2] for d in PD], [d[3] for d in PD])

    # ── new season's lines ──
    by_key = {}
    for r in rows:
        by_key.setdefault((nm(r), bd_of(r[5])), r[5])
    last = {}                                   # (id, t) → latest row (most PA/outs that season)
    for r in rows:
        k = (r[5], r[0])
        if k not in last or (r[3], r[10]) > (last[k][3], last[k][10]):
            last[k] = r
    hist_rows = defaultdict(list)
    for r in rows:
        hist_rows[(r[5], r[0])].append(r)
    next_id = max(r[5] for r in rows) + 1
    new_ids, name_idx = {}, {n: i for i, n in enumerate(names)}

    def pid(c):
        nonlocal next_id
        k = (c["Player"], born(c))
        if k in by_key:
            return by_key[k]
        if k not in new_ids:
            new_ids[k] = next_id; next_id += 1
        return new_ids[k]

    def foreign(c, i):
        prev = [r for t in (0, 1) for r in hist_rows.get((i, t), [])]
        if prev:
            return max(prev, key=lambda r: r[3])[9]
        first = (c.get("Career") or "").split("-")[0]
        if "초" in first or first.startswith("(") or not first:
            return 0
        return 2 if Y >= ASIA_FROM and first.split()[0] in ASIA else 1

    def code(c):
        bt = (c.get("BatThrow") or "R/R").split("/")
        return (bt[1] if len(bt) > 1 else "R") + bt[0]

    games = {}
    if standings:
        for t, w, l, d in standings:
            games[t] = w + l + d
    tlines = [x for x in by_y(P, Y)]
    for x in tlines:
        games.setdefault(x["Team"], 144)
    gs_all = dict(zip((id(x) for x in tlines), est_gs(tlines, games)))

    # IBB rate, regressed: league IBB per BB over the last three seasons
    def lg_ibb_bb(t):
        I = sum(r[22 if t == 0 else 21] for r in rows if r[0] == t and r[3] + 1982 >= Y - 3)
        b = sum(r[17 if t == 0 else 14] for r in rows if r[0] == t and r[3] + 1982 >= Y - 3)
        return I / b

    lib = {0: lg_ibb_bb(0), 1: lg_ibb_bb(1)}

    def est_ibb(i, t, BB):
        h = [r for r in hist_rows.get((i, t), []) if r[3] + 1982 >= Y - 3]
        I = sum(max(0, r[22 if t == 0 else 21]) for r in h)
        b = sum(r[17 if t == 0 else 14] for r in h)
        return round(BB * (I + 50 * lib[t]) / (b + 50))

    def prior_resid(i, t, feats_of, coef):
        h = [r for r in hist_rows.get((i, t), []) if r[3] + 1982 == Y - 1]
        if not h:
            return 0.0, 0
        y = Y - 1
        k = (nm(h[0]), bd_of(i), y)
        c = (cb if t == 0 else cp).get(k)
        if not c:
            return 0.0, 0
        size = num(c, "PA") if t == 0 else outs_of(c["IP"]) / 3
        war = sum(r[6] for r in h) / 100
        f = feats_of(c, y, pos[max(h, key=lambda r: r[10])[4]]) if t == 0 else feats_of(c, y)
        return war - dot(f, coef), size

    new_rows, new_hb = [], {}
    team_i = {t: i for i, t in enumerate(teams)}
    sv_lead = {}
    for x in tlines:
        if outs_of(x["IP"]) >= MIN_OUTS and num(x, "SV") >= 15 and num(x, "SV") > sv_lead.get(x["Team"], (0,))[0]:
            sv_lead[x["Team"]] = (num(x, "SV"), x["Player"], born(x))
    gen = {"OF": "LF"}

    for t, lines in ((0, by_y(B, Y)), (1, tlines)):
        for c in lines:
            size = num(c, "PA") if t == 0 else outs_of(c["IP"])
            if size < (MIN_PA if t == 0 else MIN_OUTS):
                continue
            i = pid(c)
            if c["Player"] not in name_idx:
                name_idx[c["Player"]] = len(names); names.append(c["Player"])
            if str(i) not in hb:
                new_hb[str(i)] = [code(c), born(c)]
            f = foreign(c, i)
            br = BR and BR.line(t, c, size)
            if t == 0 and br and br["field"]:
                pm, e, d = fielding(br, fld, BR.lr)
                feats = bfe(c, Y, pm)
                res, sz = prior_resid(i, 0, bfe, wb)
                war = dot(feats, wb) + (0.5 * res * min(1, num(c, "PA") / sz) if sz else 0)
                BB = num(c, "BB")
                s = [num(c, "PA"), num(c, "AB"), num(c, "H"), num(c, "2B"), num(c, "3B"), num(c, "HR"), num(c, "RBI"),
                     BB, num(c, "HBP"), num(c, "SO"), num(c, "SB"), num(c, "GDP"), br["IBB"], num(c, "SF")]
                new_rows.append([0, name_idx[c["Player"]], team_i[c["Team"]], Y - 1982, pos.index(pm), i,
                                 round(war * 100), e, d, f] + s)
                continue
            if t == 0:
                lp = c["Position"] if c["Position"] in POSADJ else gen.get(c["Position"], "DH")
                prev = last.get((i, 0))
                if prev and (pos[prev[4]] == lp or (c["Position"] == "OF" and pos[prev[4]] in ("LF", "CF", "RF"))):
                    pm, e, d = pos[prev[4]], prev[7], list(prev[8])
                else:
                    pm = lp
                    e, d = (prev[7], list(prev[8])) if prev else (0, [8])
                    if pm != "DH":
                        j = POS8.index(pm)
                        if not (e >> j) & 1:      # first time at this spot: add it, league-average error rate
                            ps = [k for k in range(8) if (e >> k) & 1]
                            trip = [d[1 + 3 * q: 4 + 3 * q] for q in range(len(ps))]
                            e |= 1 << j
                            ps2 = [k for k in range(8) if (e >> k) & 1]
                            trip.insert(ps2.index(j), [100, 0, 100])
                            d = [j] + [v for tr in trip for v in tr]
                        else:
                            d[0] = j
                    elif not prev:
                        d = [8]
                feats = bfe(c, Y, pm)
                res, sz = prior_resid(i, 0, bfe, wb)
                war = dot(feats, wb) + (0.5 * res * min(1, num(c, "PA") / sz) if sz else 0)
                BB = num(c, "BB")
                s = [num(c, "PA"), num(c, "AB"), num(c, "H"), num(c, "2B"), num(c, "3B"), num(c, "HR"), num(c, "RBI"),
                     BB, num(c, "HBP"), num(c, "SO"), num(c, "SB"), num(c, "GDP"), br["IBB"] if br else est_ibb(i, 0, BB), num(c, "SF")]
                new_rows.append([0, name_idx[c["Player"]], team_i[c["Team"]], Y - 1982, pos.index(pm), i,
                                 round(war * 100), e, d, f] + s)
            else:
                G, GS = num(c, "G"), br["GS"] if br else gs_all[id(c)]
                role = "SP" if G and GS / G >= 0.5 else "CL" if sv_lead.get(c["Team"], (0, None, None))[1:] == (c["Player"], born(c)) else "RP"
                feats = pfe(c, Y)
                res, sz = prior_resid(i, 1, pfe, wp)
                war = dot(feats, wp) + (0.5 * res * min(1, size / 3 / sz) if sz else 0)
                BB = num(c, "BB")
                s = [size, num(c, "ER"), num(c, "H"), num(c, "HR"), BB, num(c, "HBP"), num(c, "SO"), GS,
                     num(c, "SV"), num(c, "W"), G, br["IBB"] if br else est_ibb(i, 1, BB), num(c, "L")]
                new_rows.append([1, name_idx[c["Player"]], team_i[c["Team"]], Y - 1982, pos.index(role), i,
                                 round(war * 100), 0, [], f] + s)

    # ── league constants ──
    def raw_lg(y, gs_of):
        T, L = LB[y], LP[y]
        pa, ip = T["PA"], L["o"] / 3
        s1 = T["H"] - T["2B"] - T["3B"] - T["HR"]
        era = 9 * L["ER"] / ip
        lines = by_y(P, y)
        starts = sum(gs_of[k] for k in range(len(lines)))
        so = sum(outs_of(x["IP"]) * (gs_of[k] / num(x, "G")) for k, x in enumerate(lines) if num(x, "G"))
        apps = sum(num(x, "G") for x in lines)
        return {0: woba(T), 1: era, 2: era - (13 * L["HR"] + 3 * (L["BB"] + L["HBP"]) - 2 * L["SO"]) / ip,
                3: (T["H"] + T["BB"] + T["HBP"]) / (T["AB"] + T["BB"] + T["HBP"]), 4: T["H"] / T["AB"],
                5: (T["2B"] + 2 * T["3B"] + 3 * T["HR"]) / T["AB"], 6: T["SB"] / pa,
                7: s1 / pa, 8: T["2B"] / pa, 9: T["3B"] / pa, 10: T["HR"] / pa, 11: T["BB"] / pa, 12: T["HBP"] / pa,
                13: T["SO"] / pa, 14: T["SB"] / pa, 15: pa / L["o"], 17: T["GDP"] / pa,
                18: so / starts, 19: (L["o"] - so) / (apps - starts)}

    def gs_for(y):
        lines = by_y(P, y)
        g = {}
        for x in lines:
            g.setdefault(x["Team"], 144 if y >= 2015 else 0)
        if y < 2015:
            return None
        return est_gs(lines, g)

    raws = {y: raw_lg(y, gs_for(y)) for y in (Y - 2, Y - 1)}
    rawY = raw_lg(Y, [gs_all[id(x)] for x in tlines])
    new_lg = [0.0] * 23
    for j in rawY:
        sc = sum(lg[str(y)][j] / raws[y][j] for y in raws if raws[y][j]) / len(raws)
        new_lg[j] = rawY[j] * sc
    new_lg[16] = sum(lg[str(y)][16] for y in range(Y - 3, Y)) / 3      # IBB not in the CSV
    if BR and bref_prev:
        # actual starts and intentional walks: the same B-Ref totals for last season, scaled to its lg
        b0, b1 = BR.lgraw(), load_bref(bref_prev).lgraw()
        for j in (16, 18, 19):
            new_lg[j] = b0[j] * lg[str(Y - 1)][j] / b1[j]
    new_lg[20] = 1.0
    # era spread (lg[21] batters, lg[22] pitchers): SD among regulars, centred 5-season mean,
    # vs the fixed 2016~2025 reference; anchored to last season's published value
    allrows = rows + new_rows

    def lgv(y):
        return new_lg if y == Y else lg[str(y)]

    def sd(v):
        m = sum(v) / len(v)
        return (sum((a - m) ** 2 for a in v) / len(v)) ** 0.5

    def spread(y):
        l = lgv(y)
        b, p = [], []
        for r in allrows:
            if r[3] + 1982 != y:
                continue
            if r[0] == 0 and r[10] >= 300 * l[20]:
                PA, AB, H, D2, T3, HR, RBI, BB, HBP, SO, SB, GDP, IBB, SF = r[10:24]
                u = BB - max(0, IBB); s1 = H - D2 - T3 - HR; den = AB + u + HBP + max(0, SF)
                b.append((0.69 * u + 0.72 * HBP + 0.89 * s1 + 1.27 * D2 + 1.62 * T3 + 2.1 * HR) / den / (l[0] - 0.69 * l[16]))
            elif r[0] == 1 and r[10] >= 300 * l[20] and r[17] >= 0.5 * r[20]:
                p.append(r[11] * 27 / r[10] / l[1])
        return sd(b), sd(p)
    sp = {y: spread(y) for y in range(Y - 4, Y + 1)}
    roll = lambda y, j: sum(sp[k][j] for k in range(y - 2, y + 3) if k in sp) / len([k for k in range(y - 2, y + 3) if k in sp])
    for j, li in ((0, 21), (1, 22)):
        prev = lg[str(Y - 1)][li]
        # last season's window was Y-3..Y-1 (truncated at the end of the data); this one is Y-2..Y
        prev_roll = sum(sp[k][j] for k in range(Y - 3, Y)) / 3
        new_lg[li] = prev * prev_roll / roll(Y, j)
    rnd = [4, 3, 3, 4, 4, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 4, 5, 5, 3, 3, 1, 4, 4]
    lg[str(Y)] = [round(v, rnd[j]) for j, v in enumerate(new_lg)]

    rows.extend(new_rows)
    hb.update(new_hb)
    for k, v in (("rows", rows), ("names", names), ("hb", hb), ("lg", lg)):
        jsonio.save(k, v)
    if standings:
        st = jsonio.load("st")
        st[str(Y)] = [list(s) for s in standings]
        jsonio.save("st", st)

    nb = sum(1 for r in new_rows if r[0] == 0)
    print(f"{Y}: {len(new_rows)} rows ({nb} batters, {len(new_rows) - nb} pitchers), {len(new_ids)} new players")
    print(f"lg[{Y}] = {lg[str(Y)]}")
    return new_rows


if __name__ == "__main__":
    a = sys.argv[1:]
    opt = {}
    for flag in ("--standings", "--bref", "--bref-prev"):
        if flag in a:
            k = a.index(flag)
            opt[flag] = a[k + 1]
            del a[k:k + 2]
    st = json.loads(Path(opt["--standings"]).read_text(encoding="utf-8")) if "--standings" in opt else None
    main(int(a[0]), a[1], a[2], st, opt.get("--bref"), opt.get("--bref-prev"))

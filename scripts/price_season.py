"""Moneyball prices for a new season (D.mb.pay.c[Y], nt, roy) from that season's salary list.

    python3 scripts/price_season.py 2026

Inputs (data/sources/<Y>/):
  salaries_raw.json    every registered player's salary [rank, English name, club, position, "₩…"]
                       (salarysport.com, all 989 players of 2026 on 24 September 2026)
  pricing_inputs.json  national teams, last season's Golden Gloves, recent MVPs, name aliases
Writes data/sources/<Y>/salaries.json (who got which salary) and the price tables.

Rules (README "머니볼 가격", 2005~):
  base   market value = max(salary, the salary at his rank of projected WAR (5/4/3 over the last
         three seasons)); its rank in the whole league list → 20위까지 5, 40위 4, 60위 3, 150위 2, 그 밖 1
  steps  last season 5+ WAR +1 · a full-time last season under 0.5 WAR −1 · reputation +1 (recent
         MVP, last season's Golden Glove or individual title, franchise star) · 30+ with neither of
         the last two seasons at 1.5 WAR −1 (규칙 A) — domestic players only
  foreign as before 2026: the ten best-paid foreigners by salary, the rest at the game's foreign-player
         price (new signing 4, mid-season 3, re-signed by last season) capped at the tier of the 10th;
         Asia-quota players (2026~, salary capped at $200k) by their salary
  missing a domestic player who left the list before 24 September keeps at least last season's price
The game then adds the rookie floor, full-time minimum, national team +1, etc. (src/index.html coinOf).
"""
import json
import re
import sys
from collections import defaultdict

import jsonio
import romanize as R

CLUB = {"Lotte Giants": "롯데", "Samsung Lions": "삼성", "Kia Tigers": "KIA", "LG Twins": "LG", "Kiwoom Heroes": "키움",
        "NC Dinos": "NC", "Hanwha Eagles": "한화", "KT Wiz": "KT", "SSG Landers": "SSG", "Doosan Bears": "두산"}
TIERS = [(20, 5), (40, 4), (60, 3), (150, 2)]
LINEAGE_HER = {"우리", "히어로즈", "넥센", "키움"}


def tier(rank):
    for lim, c in TIERS:
        if rank <= lim:
            return c
    return 1


def main(Y):
    src = jsonio.DATA / "sources" / str(Y)
    sal = json.loads((src / "salaries_raw.json").read_text(encoding="utf-8"))
    inp = json.loads((src / "pricing_inputs.json").read_text(encoding="utf-8"))
    rows, names, teams, hb, fr = (jsonio.load(k) for k in ("rows", "names", "teams", "hb", "fr"))
    pay, roy, royx = jsonio.load("moneyball/pay"), jsonio.load("moneyball/roy"), jsonio.load("moneyball/royx")
    lg = jsonio.load("lg")
    won = [int(re.sub(r"\D", "", x[4])) for x in sal]

    cur = [r for r in rows if r[3] + 1982 == Y]
    players = {}                                   # id → (name, club, t, foreign) for this season
    for r in sorted(cur, key=lambda r: -r[10]):
        players.setdefault(r[5], (names[r[1]], teams[r[2]], r[0], r[9]))

    # ── who is who: English list ↔ this season's players, best pairs first, within a club ──
    alias = {k: v.split("|") for k, v in inp["alias"].items()}
    pairs, fixed = [], {}
    for i, (_, en, club, posn, _) in enumerate(sal):
        t = CLUB[club]
        if en in alias:
            for pid, (n, c, _, _) in players.items():
                if n == alias[en][0] and c == alias[en][1]:
                    fixed[pid] = i
            continue
        ko = R.is_korean(en)
        for pid, (n, c, tt, f) in players.items():
            if c != t or (f > 0) == ko:
                continue
            pairs.append((R.score(n, en, f > 0) + (0.03 if (tt == 1) == (posn == "Pitcher") else -0.1), i, pid, ko))
    pairs.sort(key=lambda p: -p[0])
    got, used = dict(fixed), set(fixed.values())
    for sc, i, pid, ko in pairs:
        if i in used or pid in got or sc < (0.8 if ko else 0.55):
            continue
        got[pid] = i; used.add(i)

    # ── WAR history, per 144 games ──
    gf = lambda y: lg[str(y)][20] or 1
    war = defaultdict(dict)
    for r in rows:
        y = r[3] + 1982
        war[r[5]][y] = war[r[5]].get(y, 0) + r[6] / 100 / gf(y)
    prev_full = defaultdict(bool)
    for r in rows:
        if r[3] + 1982 == Y - 1:
            g = gf(Y - 1)
            ft = r[10] >= 360 * g if r[0] == 0 else (r[17] >= 20 * g or r[10] >= 220 * g or r[20] >= 50 * g)
            prev_full[r[5]] |= ft
    proj = {pid: (5 * war[pid].get(Y - 1, 0) + 4 * war[pid].get(Y - 2, 0) + 3 * war[pid].get(Y - 3, 0)) / 12 for pid in players}
    by_proj = sorted(players, key=lambda p: -proj[p])
    slot = {pid: won[k] if k < len(won) and proj[pid] > 0 else 0 for k, pid in enumerate(by_proj)}

    # ── reputation: titles last season, Golden Glove, MVP, franchise stars ──
    def ids_of(entries):
        out = set()
        for e in entries:
            n, c = e.split("|")
            cand = [p for p, v in players.items() if v[0] == n]
            pick = [p for p in cand if players[p][1] == c] or ([p for p in cand if any(teams[r[2]] == c for r in rows if r[5] == p)]) or (cand if len(cand) == 1 else [])
            out |= set(pick[:1])
        return out
    rep = ids_of(inp["gg_prev"]) | ids_of(inp["mvp_recent"])
    last = [r for r in rows if r[3] + 1982 == Y - 1 and r[9] == 0]
    g = gf(Y - 1)
    B = [r for r in last if r[0] == 0]
    Pq = [r for r in last if r[0] == 1]
    qualB = [r for r in B if r[10] >= 3.1 * 144 * g]
    qualP = [r for r in Pq if r[10] >= 3 * 144 * g]
    lead = lambda pool, f: max(pool, key=f)[5] if pool else None
    titles = {lead(qualB, lambda r: r[12] / r[11]), lead(B, lambda r: r[15]), lead(B, lambda r: r[16]), lead(B, lambda r: r[12]),
              lead(B, lambda r: r[20]), lead(qualB, lambda r: (r[12] + r[17] + r[18]) / (r[11] + r[17] + r[18] + r[23])),
              lead(qualP, lambda r: -r[11] / r[10]), lead(Pq, lambda r: r[19]), lead(Pq, lambda r: r[16]), lead(Pq, lambda r: r[18])}
    rep |= {t for t in titles if t}
    club_of = lambda r: "HER" if teams[r[2]] in LINEAGE_HER else fr.get(teams[r[2]], teams[r[2]])
    seasons, cw = defaultdict(set), defaultdict(float)
    for r in rows:
        if r[3] + 1982 < Y:
            seasons[(r[5], club_of(r))].add(r[3]); cw[(r[5], club_of(r))] += r[6] / 100 / gf(r[3] + 1982)
    icon = set()
    by_club = defaultdict(list)
    for (pid, c), s in seasons.items():
        if len(s) >= 3:
            by_club[c].append((cw[(pid, c)], pid, c))
    for c, l in by_club.items():
        icon |= {(pid, c) for _, pid, c in sorted(l, reverse=True)[:3]}
    clubrow = {r[5]: club_of(r) for r in sorted(cur, key=lambda r: r[10])}

    # ── prices ──
    c_prev = pay["c"].get(str(Y - 1), {})
    ftop = sorted((p for p in got if players[p][3] == 1), key=lambda p: -won[got[p]])[:10]
    out, trace = {}, []
    for pid, (n, club, t, f) in players.items():
        s = won[got[pid]] if pid in got else None
        market = max(s or 0, slot[pid])
        rank = 1 + sum(1 for w in won if w > market) if market else 999
        coin, why = tier(rank), [f"rank {rank}"]
        if f == 0:
            w1, w2 = war[pid].get(Y - 1), war[pid].get(Y - 2)
            if w1 is not None and w1 >= 5:
                coin += 1; why.append("5WAR+1")
            if prev_full[pid] and w1 is not None and w1 < 0.5:
                coin -= 1; why.append("full<0.5 −1")
            if pid in rep or (pid, clubrow.get(pid)) in icon:
                coin += 1; why.append("reputation+1")
            by = (hb.get(str(pid)) or [0, 0])[1] // 10000
            if by and Y - by >= 30 and w1 is not None and w2 is not None and max(w1, w2) < 1.5 and len(war[pid]) >= 3:
                coin -= 1; why.append("A −1")
            if s is None and str(pid) in c_prev:
                coin = max(coin, c_prev[str(pid)]); why.append(f"no salary, {Y - 1} price {c_prev[str(pid)]}")
            # 변동 완충: without a collapse (a full season under 0.5 WAR) or the 30+ decline step, a price
            # falls at most one step a year — the list's salary leaves out FA signing bonuses, which the
            # guaranteed average of earlier seasons included
            p0 = c_prev.get(str(pid))
            if p0 and coin < p0 - 1 and not "full<0.5 −1" in why and not "A −1" in why:
                coin = p0 - 1; why.append(f"완충 {Y - 1} {p0} → {coin}")
        elif f == 1 and pid not in ftop:
            continue                      # the game's foreign-player price, capped (fcap)
        elif s is None:
            continue
        coin = max(1, min(5, coin))
        out[str(pid)] = coin
        trace.append([pid, n, club, s, slot[pid], rank, coin, "; ".join(why), sal[got[pid]][1] if pid in got else ""])

    pay["c"][str(Y)] = out
    if len(ftop) >= 10:
        pay["fcap"][str(Y)] = tier(1 + sum(1 for w in won if w > won[got[ftop[9]]]))
    nt = ids_of(inp["national_team"]["kbs2025"]) | ids_of(inp["national_team"]["wbc2026"])
    for pid in nt:
        if players[pid][3] == 0:
            pay["nt"][f"{pid}|{Y}"] = 1
    jsonio.save("moneyball/pay", pay)
    (src / "salaries.json").write_text("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in
                                       sorted(trace, key=lambda x: -(x[3] or 0))) + "\n]\n", encoding="utf-8")
    from collections import Counter
    print(f"{Y}: priced {len(out)} players, salary found for {len(got)}/{len(players)}; coins {sorted(Counter(out.values()).items())}; nt {len(nt)}; fcap {pay['fcap'].get(str(Y))}")
    print("no salary:", [players[p][0] + "/" + players[p][1] for p in players if p not in got])


if __name__ == "__main__":
    main(int(sys.argv[1]))

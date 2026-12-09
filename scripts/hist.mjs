// Adds a season's real clubs to the 머니볼 efficiency baselines (data/moneyball/hist.json, hist29.json)
// and prints the refitted lines for MB_FIT in src/index.html.
//
//   node scripts/hist.mjs 2026
//
// A club's core is priced by the game's own coinOf (src/index.html), so run this after the season's
// prices are in data/. Core 18: 9 batters with the most PA, the 5 SP with the most innings, then
// the 4 other pitchers with the most innings. Core 29 (연장): 15 batters, 5 SP + 9 pitchers.
// Winning pct from data/st.json (W ÷ (W + L), ties out).
import { readFileSync, writeFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { loadData } from "./build.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const Y = +process.argv[2];
if (!Y) { console.error("usage: node scripts/hist.mjs <year>"); process.exit(1); }

// the engine and the price code, without the page around them
const src = readFileSync(join(root, "src/index.html"), "utf8");
const scripts = [...src.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const game = scripts[1].slice(0, scripts[1].indexOf("const prevOf")).replace("const D = /*__DATA__*/null;", "");
const D = loadData();
const ctx = { D, console, S: { cfg: {} }, matchMedia: () => ({ matches: false, addEventListener() {} }),
  document: { querySelector: () => null, getElementById: () => null }, localStorage: { getItem: () => null, setItem() {} } };
vm.createContext(ctx);
vm.runInContext(scripts[0].replace(/^const ENG =/m, "var ENG =") + "\n" + game + "\n;globalThis.__ = { ROWS, coinOf };", ctx);
const { ROWS, coinOf } = ctx.__;

const core = (L, nb, np) => {
  const b = L.filter(r => !r.t).sort((x, y) => y.s[0] - x.s[0]).slice(0, nb);
  const p = L.filter(r => r.t), sp = p.filter(r => r.p === "SP").sort((x, y) => y.s[0] - x.s[0]).slice(0, 5);
  return [...b, ...sp, ...p.filter(r => !sp.includes(r)).sort((x, y) => y.s[0] - x.s[0]).slice(0, np - sp.length)];
};
const st = D.st[Y]; if (!st) { console.error(`no standings for ${Y} in data/st.json`); process.exit(1); }
const by = {}; for (const r of ROWS) if (r.y === Y) (by[r.tm] ||= []).push(r);
const fit = h => {   // OLS: pct = a + b × coins
  const n = h.length, mx = h.reduce((s, r) => s + r[2], 0) / n, my = h.reduce((s, r) => s + r[3], 0) / n;
  const b = h.reduce((s, r) => s + (r[2] - mx) * (r[3] - my), 0) / h.reduce((s, r) => s + (r[2] - mx) ** 2, 0);
  return [+(my - b * mx).toFixed(3), +b.toFixed(4)];
};
for (const [file, nb, np] of [["hist", 9, 9], ["hist29", 15, 14]]) {
  const p = join(root, `data/moneyball/${file}.json`);
  const h = JSON.parse(readFileSync(p, "utf8")).filter(r => r[0] !== Y);
  for (const [tm, w, l] of st) {
    const L = by[tm]; if (!L) continue;
    h.push([Y, tm, core(L, nb, np).reduce((s, r) => s + coinOf(r), 0), Math.round(w / (w + l) * 1e4) / 1e4]);
  }
  writeFileSync(p, "[\n" + h.map(r => JSON.stringify(r)).join(",\n") + "\n]" + (readFileSync(p, "utf8").endsWith("\n") ? "\n" : ""));
  console.log(`${file}: ${h.length} clubs, line ${JSON.stringify(fit(h))}`, h.filter(r => r[0] === Y).map(r => `${r[1]} ${r[2]}`).join(" · "));
}

"""Read/write data/*.json in the exact layout each file already uses (keeps git diffs small)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
C = dict(separators=(",", ":"), ensure_ascii=False)


def load(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def dumps(name, v):
    base = name.split("/")[-1]
    if base == "rows" or base in ("hist", "hist29"):
        return "[\n" + ",\n".join(json.dumps(x, **C) for x in v) + "\n]"
    if base in ("hb", "sp"):
        return "{" + ",\n".join(f"{json.dumps(k)}:{json.dumps(x, **C)}" for k, x in v.items()) + "}"
    if base == "pay":
        c = '"c":{' + ",\n".join(f'"{y}":' + json.dumps(z, **C) for y, z in v["c"].items()) + "}"
        out = ""
        for k, x in v.items():   # a new line after each object-valued key
            if out:
                out += ",\n" if out.endswith("}") else ","
            out += c if k == "c" else json.dumps(k) + ":" + json.dumps(x, **C)
        return "{" + out + "}"
    return json.dumps(v, indent=1, ensure_ascii=False)


def save(name, v):
    p = DATA / f"{name}.json"
    old = p.read_text(encoding="utf-8")
    s = dumps(name, v)
    if old.endswith("\n") and not s.endswith("\n"):
        s += "\n"
    p.write_text(s, encoding="utf-8")


if __name__ == "__main__":   # round-trip check: every file must come back byte-identical
    for p in sorted(DATA.glob("*.json")) + sorted((DATA / "moneyball").glob("*.json")):
        name = str(p.relative_to(DATA))[:-5]
        old = p.read_text(encoding="utf-8")
        s = dumps(name, json.loads(old))
        if old.endswith("\n") and not s.endswith("\n"):
            s += "\n"
        print("ok  " if s == old else "DIFF", name)

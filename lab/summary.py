"""Turn every report.json under a folder into one table a person can read.

    python lab/summary.py results [--gate]

--gate exits 1 unless every task passed every time on every machine.
"""
import json, sys
from pathlib import Path

MARK = {"pass": "✅", "fail": "❌", "blocked": "⚪"}


def cell(tries):
    good = sum(t["verdict"] == "pass" for t in tries)
    known = sum(t["verdict"] != "blocked" for t in tries)
    if not known:
        return "⚪ not tested"
    if good == len(tries):
        return f"✅ {good}/{len(tries)}"
    if not good:
        return f"❌ 0/{known}"
    return f"⚠️ {good}/{len(tries)}"


def merge(reports):
    """Tasks for one machine and version may come from several parallel jobs."""
    out = {}
    for r in reports:
        key = (r["version"], r["system"])
        have = out.setdefault(key, {**r, "tasks": {}})
        for t in r["tasks"]:
            have["tasks"].setdefault(t["id"], {"title": t["title"], "tries": []})["tries"] += t["tries"]
    return dict(sorted(out.items(), key=lambda kv: ([int(n) for n in kv[0][0].split(".")], kv[0][1])))


def render(runs):
    titles = {}
    for r in runs.values():
        for id_, t in r["tasks"].items():
            titles.setdefault(id_, t["title"])
    lines = ["# Hover, used like a new user", "",
             "Public installer, clean machine, real mouse and keyboard. Results are read from the target app.", "",
             "| | " + " | ".join(f"**{v}**<br>{s}" for v, s in runs) + " |",
             "|---|" + "---|" * len(runs)]
    lines.append("| Trusted by the system | " + " | ".join(
        "✅" if r["install"]["trusted_by_os"] else "❌ warning" for r in runs.values()) + " |")
    for id_, title in titles.items():
        lines.append(f"| {title} | " + " | ".join(
            cell(r["tasks"][id_]["tries"]) if id_ in r["tasks"] else "⚪ not tested" for r in runs.values()) + " |")
    lines += ["", "⚪ means the test could not run, so nothing is known.", ""]
    notes = []
    for (version, system), r in runs.items():
        for t in r["tasks"].values():
            for said in sorted({(x["verdict"], x["why"], x["hover_says"][:200]) for x in t["tries"]
                                if x["verdict"] != "pass"}):
                notes.append(f"- {MARK[said[0]]} **{version}, {system}, {t['title']}.** "
                             f"{said[1] or 'It did not happen'}. Hover said: “{said[2]}”")
        asked = {p for t in r["tasks"].values() for x in t["tries"] for p in x["system_prompts"]}
        for t in r["tasks"].values():
            slow = [e for x in t["tries"] for e in x.get("extra", [])]
            if slow:
                notes.append(f"- ℹ️ **{version}, {system}, {t['title']}.** {slow[0]} ({len(slow)} times)")
        notes += [f"- ℹ️ **{version}, {system}.** The system interrupted with: “{p}”" for p in sorted(asked)]
    return "\n".join(lines + (["## Details", ""] + notes if notes else []))


def main():
    reports = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(sys.argv[1]).rglob("report.json"))]
    if not reports:
        sys.exit("No reports found. Nothing was tested.")
    runs = merge(reports)
    print(render(runs))
    clean = all(x["verdict"] == "pass" for r in runs.values() for t in r["tasks"].values() for x in t["tries"])
    if "--gate" in sys.argv and not clean:
        sys.exit(1)


if __name__ == "__main__":
    main()

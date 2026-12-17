"""Tables and exports derived from a report dict, for the Assessment page (note 95 §4). Display only:
nothing here changes a status."""
from __future__ import annotations

import csv
import io

ORDER = ["Conflict", "Change Required", "Unknown", "Pass", "Not applicable"]
CATEGORY = {"R1": "Wiring & pins", "R2": "Wiring & pins", "R3": "Electrical", "R4": "Electrical",
            "R5": "Communication", "R6": "Communication", "R7": "Firmware", "R8": "Firmware",
            "R9": "Resources", "R10": "Resources", "R11": "Mission", "R12": "Mission"}


def _rule_no(r: dict) -> int:
    return int(r["rule"][1:])


def result_rows(report: dict) -> list[dict]:
    rows = [{"rule": r["rule"], "category": CATEGORY[r["rule"]], "instance": r["instance"], "status": r["status"],
             "message": r["message"], "fix_hint": r["fix_hint"]} for r in report["results"]]
    return sorted(rows, key=lambda x: (ORDER.index(x["status"]), int(x["rule"][1:]), x["instance"]))


def trace_rows(report: dict) -> list[dict]:
    rows = []
    for r in sorted(report["results"], key=lambda x: (_rule_no(x), x["instance"])):
        for t in r["inputs"]:
            rows.append({"rule": r["rule"], "instance": r["instance"], "status": r["status"], "source": t["source"],
                         "component": t.get("component"), "field": t["field"],
                         "value": "" if t.get("value") is None else str(t["value"]), "unit": t.get("unit") or "",
                         "pages": ", ".join(str(p) for p in t.get("pages") or []), "evidence": t.get("evidence") or "",
                         "review_status": t.get("review_status") or ""})
    return rows


def unknown_rows(report: dict) -> list[dict]:
    """Unknown results and the catalog fields that would close them."""
    rows = []
    for r in sorted(report["results"], key=lambda x: (_rule_no(x), x["instance"])):
        if r["status"] != "Unknown":
            continue
        missing = sorted({f"{t['component']}.{t['field']} ({t.get('review_status') or 'missing'})" for t in r["inputs"]
                          if t["source"] == "catalog" and t.get("review_status") not in ("confirmed", "corrected", "filled")})
        rows.append({"rule": r["rule"], "instance": r["instance"], "message": r["message"],
                     "to_find": "; ".join(missing) or "configuration / decision input (see message)"})
    return rows


def assurance_rows(report: dict) -> list[dict]:
    return [{"item": a["item"], "subject": a["subject"], "status": a["status"], "message": a["message"]}
            for a in report["assurance"]]


def results_csv(report: dict) -> str:
    rows = result_rows(report)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]) if rows else ["rule"], lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def _md_table(rows: list[dict], cols: list[str]) -> str:
    def cell(v):
        return str(v).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
                     + ["| " + " | ".join(cell(r[c]) for c in cols) + " |" for r in rows])


def report_markdown(report: dict) -> str:
    i = report["inputs"]
    fw = i["firmware_table"]
    lines = [f"# Assessment report: {report['config_id']}", "",
             f"**Configuration status: {report['config_status']}**  ",
             "Counts: " + ", ".join(f"{k} {v}" for k, v in report["status_counts"].items()), ""]
    lines += [f"> **{w}**" for w in report["warnings"]] + ([""] if report["warnings"] else [])
    lines += ["## Inputs", "",
              f"- Configuration SHA-256: `{i['configuration']['sha256']}`",
              f"- Catalog SHA-256: `{i['catalog']['sha256']}` ({len(i['catalog']['records'])} records)",
              f"- Firmware: {fw['release_tag']} table v{fw['table_version']}, SHA-256 `{fw['sha256']}`, "
              f"lock `{fw['lock_sha256']}`",
              f"- Rule parameters: " + ", ".join(f"{k} = {v}" for k, v in i["rule_parameters"].items()),
              f"- Tool commit: `{i['tool'].get('commit')}` ({'dirty' if i['tool'].get('dirty', True) else 'clean'})", "",
              "## Compatibility (worst first)", "",
              _md_table(result_rows(report), ["rule", "category", "instance", "status", "message", "fix_hint"]), "",
              "## Assurance (screening evidence, not compliance)", "",
              _md_table(assurance_rows(report), ["item", "subject", "status", "message"]), ""]
    unk = unknown_rows(report)
    if unk:
        lines += ["## Unknowns: what to find", "", _md_table(unk, ["rule", "instance", "to_find"]), ""]
    return "\n".join(lines)

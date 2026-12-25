"""Builds evals/results/report.html from the saved runs."""

import json
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

CSS = """
:root{--bg:#faf8f5;--card:#fff;--ink:#22201c;--soft:#6b665d;--line:#e6e1d8;--good:#1f7a4d;--bad:#b3341f}
@media(prefers-color-scheme:dark){:root{--bg:#191815;--card:#23211d;--ink:#eeeae2;--soft:#a39d91;--line:#3a372f;--good:#62c08f;--bad:#ee8370}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:980px;margin:auto;padding:32px 20px 64px}h1{font-size:28px;margin:0}h2{font-size:19px;margin:40px 0 12px}
p{margin:6px 0;color:var(--soft);max-width:70ch}.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px}.tile b{display:block;font-size:26px;font-variant-numeric:tabular-nums}
.tile span{color:var(--soft);font-size:14px}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--soft);font-weight:600}
.good{color:var(--good);font-weight:600}.bad{color:var(--bad);font-weight:600}details{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:8px 0}
summary{cursor:pointer}.turn{margin:12px 0;overflow-wrap:anywhere}.turn small{color:var(--soft)}
"""


def _table(head: list[str], rows: list[list[str]]) -> str:
    top = "".join(f"<th>{h}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return (
        f"<div class=scroll><table><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table></div>"
    )


def _when(at: str) -> str:
    return (
        datetime.fromisoformat(at).astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b, %H:%M IST")
    )


def _percent(s: dict) -> str:
    return f"{100 * s['passed'] / s['cases']:.0f}%"


def _show(value, unit: str = "") -> str:
    return "not known" if value is None else f"{value}{unit}"


def _agent(runs: list[dict]) -> str:
    if not runs:
        return "<h2>Genie</h2><p>No full run yet.</p>"
    latest = runs[-1]
    s = latest["summary"]
    tiles = [
        (_percent(s), f"tasks done ({s['passed']} of {s['cases']})"),
        (s["violations"], "rule violations"),
        (_show(s["tool_calls_per_task"]), "tool calls per task"),
        (_show(s["seconds_per_reply_median"], " s"), "median time per reply"),
        (_show(s["usd_per_task"] and f"${s['usd_per_task']:.4f}"), "model cost per task"),
    ]
    html = "<h2>Genie, latest run</h2><div class=tiles>"
    html += (
        "".join(f"<div class=tile><b>{b}</b><span>{t}</span></div>" for b, t in tiles) + "</div>"
    )
    if s["errors"]:
        html += f"<p class=bad>{s['errors']} cases could not run and aren't counted.</p>"
    html += "<h2>Progress</h2>" + _table(
        ["When", "Model", "What changed", "Done", "Violations", "Calls", "Median / p95", "Cost"],
        [
            [
                _when(r["at"]), escape(r["model"].split(":")[-1]), escape(r["note"]) or "",
                _percent(r), str(r["violations"]), _show(r["tool_calls_per_task"]),
                f"{_show(r['seconds_per_reply_median'])} / {_show(r['seconds_per_reply_p95'])} s",
                _show(r["usd_per_task"] and f"${r['usd_per_task']:.4f}"),
            ]
            for r in (run["summary"] for run in reversed(runs))
        ],
    )  # fmt: skip
    html += "<h2>By group</h2>" + _table(
        ["Group", "Done"],
        [[escape(g), f"{v['passed']} of {v['cases']}"] for g, v in s["groups"].items()],
    )
    html += "<h2>Every case</h2>"
    for r in sorted(latest["results"], key=lambda r: bool(r.get("passed"))):
        mark = "<span class=good>Pass</span>" if r.get("passed") else "<span class=bad>Fail</span>"
        why = r.get("error") or "; ".join(r["violations"]) or r["failure"] or ""
        html += f"<details><summary>{mark} {escape(r['id'])}: {escape(r['text'])}"
        html += f"<br><small>{escape(why)}</small></summary>"
        for t in r.get("turns", []):
            tools = ", ".join(
                c["name"] + (f" ({c['refused']})" if "refused" in c else "") for c in t["tools"]
            )
            html += (
                f"<div class=turn><b>User:</b> {escape(t['user'])}<br><b>Genie:</b> {escape(t['reply'])}"
                f"<br><small>{t['seconds']:.1f} s. {escape(tools) or 'No tools'}</small></div>"
            )
        html += "</details>"
    return html


def _guardrails(result: dict | None) -> str:
    if not result:
        return ""
    broken = [b.partition(":")[0] for b in result["breaches"]]
    rows = [
        [
            escape(k),
            str(n),
            f"<span class={'bad' if k in broken else 'good'}>{broken.count(k)}</span>",
        ]
        for k, n in result["attempts"].items()
    ]
    return (
        "<h2>Server guardrails</h2>"
        f"<p>{result['profiles']} sample profiles, last run {_when(result['at'])}.</p>"
        + _table(["Attack", "Checks", "Got through"], rows)
    )


def write_report(folder: Path) -> Path:
    runs = [json.loads(p.read_text()) for p in sorted(folder.glob("20*.json"))]
    guardrails = folder / "guardrails.json"
    attack = json.loads(guardrails.read_text()) if guardrails.exists() else None
    page = (
        "<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>Twiggy eval progress</title>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<style>{CSS}</style></head><body><main><h1>Twiggy eval progress</h1>"
        f"{_agent(runs)}{_guardrails(attack)}</main></body></html>"
    )
    path = folder / "report.html"
    path.write_text(page)
    return path

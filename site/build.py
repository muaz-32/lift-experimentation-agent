"""Build the Lift website: static HTML pages from site/data.json. Standard library only.

    python3 site/build.py                 # writes site/dist/
    SITE_URL=https://example.com python3 site/build.py

Render runs this on every deploy (see render.yaml). Every number on the site comes from site/data.json,
which scripts/build_site_data.py writes from the real runs. Every page is complete HTML, so search engines
and AI crawlers read it without running JavaScript; app.js only adds the chart and small interactions.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
DATA = json.loads((HERE / "data.json").read_text())
SITE = (os.getenv("SITE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "https://lift-experimentation-agent.onrender.com").rstrip("/")
REPO = "https://github.com/muaz-32/lift-experimentation-agent"
AUTHOR = {"@type": "Person", "name": "Muazul Islam", "url": "https://github.com/muaz-32"}
PUBLISHED = "2026-12-12"
TODAY = dt.date.today().isoformat()
NAME = "Lift"
TAGLINE = "The AI experimentation analyst that can't fudge the math"

def esc(s: str) -> str:
    """Escape for text and double-quoted attributes (apostrophes stay readable)."""
    return html.escape(str(s), quote=False).replace('"', "&quot;")


# ---------------------------------------------------------------- numbers

def money(x: float) -> str:
    return ("−$" if x < 0 else "$") + f"{abs(round(x)):,}"


def short(x: float) -> str:
    a = abs(x)
    s = f"{a / 1e6:.1f}M" if a >= 1e6 else f"{round(a / 1e3)}k" if a >= 1e3 else str(round(a))
    return ("−$" if x < 0 else "$") + s


def pct(a: float, b: float) -> int:
    return round(100 * a / b) if b else 0


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


A, C = DATA["bench"]["agent"], DATA["bench"]["chat"]
AGENT, CHECK = DATA["agent"], DATA["checklist"]
ORACLE, SHIP_ALL = DATA["reference"]["oracle"], DATA["reference"]["ship_all"]
ORACLE_END, SHIP_ALL_END = ORACLE[-1], SHIP_ALL[-1]
AGENT_DONE = bool(AGENT and AGENT["weeks_done"] >= AGENT["weeks"])
WEEKS = CHECK["weeks"]
MODEL = A["model"].replace("groq/", "")
DAYS = len(ORACLE)


def bug_label(label: str) -> str:
    return cap(re.sub(r" from day \d+$", "", label))


def season_sentence() -> str:
    """One honest sentence on where the agent's season stands."""
    if AGENT_DONE:
        return (f"Over a {WEEKS}-week simulated season Lift earned {money(AGENT['value'])} above doing nothing: "
                f"{pct(AGENT['value'], ORACLE_END)}% of the best possible, against {pct(CHECK['value'], ORACLE_END)}% "
                f"for a no-AI checklist and {pct(SHIP_ALL_END, ORACLE_END)}% for shipping every idea untested.")
    if AGENT:
        played = AGENT["weeks_done"] * 7
        oracle_so_far = ORACLE[played - 1] if played else 0
        check_so_far = CHECK["series"][played - 1] if played else 0
        return (f"Lift's {WEEKS}-week season is still being played on a free model tier: after {AGENT['weeks_done']} weeks "
                f"it has earned {money(AGENT['value'])} above doing nothing ({pct(AGENT['value'], oracle_so_far)}% of the best "
                f"possible over those days), against {money(check_so_far)} ({pct(check_so_far, oracle_so_far)}%) for a no-AI "
                f"checklist over the same weeks.")
    return "Lift's own season hasn't been played yet; the checklist and reference lines are complete."


# ---------------------------------------------------------------- icons

ICON = {
    "ship": "M5 12.5l4.5 4.5L19 7.5", "fix": "M5 12.5l4.5 4.5L19 7.5", "check": "M5 12.5l4.5 4.5L19 7.5",
    "launch": "M8 5.5v13l10-6.5z", "stop": "M7 7h10v10H7z",
    "autostop": "M12 4l9 16H3zM12 10v4M12 17v.5", "false_alarm": "M12 4l9 16H3zM12 10v4M12 17v.5",
    "none": "M6 12h12", "bad": "M7 7l10 10M17 7L7 17",
    "arrow": "M5 12h14M13 6l6 6-6 6",
    "github": None,
    "search": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4",
    "sigma": "M18 5H6l6 7-6 7h12",
    "shield": "M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z M8.5 12l2.5 2.5 4.5-5",
    "user": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c1-4 4.5-6 8-6s7 2 8 6",
    "book": "M5 4h10a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM5 17a3 3 0 0 1 3-3h10",
    "chip": "M8 8h8v8H8zM12 3v3M12 18v3M3 12h3M18 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
    "coins": "M4 7c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 7v5c0 1.7 3.6 3 8 3s8-1.3 8-3V7M4 12v5c0 1.7 3.6 3 8 3s8-1.3 8-3v-5",
    "lock": "M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3",
    "sun": "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
    "moon": "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z",
    "menu": "M4 7h16M4 12h16M4 17h16",
}
GITHUB_PATH = ("M12 2a10 10 0 0 0-3.2 19.5c.5.1.7-.2.7-.5v-1.7c-2.8.6-3.4-1.3-3.4-1.3-.5-1.2-1.1-1.5-1.1-1.5-.9-.6.1-.6.1-.6 "
               "1 .1 1.5 1 1.5 1 .9 1.5 2.3 1.1 2.9.8.1-.6.4-1.1.6-1.3-2.2-.3-4.6-1.1-4.6-5 0-1.1.4-2 1-2.7-.1-.3-.4-1.3.1-2.7 "
               "0 0 .8-.3 2.7 1a9.4 9.4 0 0 1 5 0c1.9-1.3 2.7-1 2.7-1 .5 1.4.2 2.4.1 2.7.6.7 1 1.6 1 2.7 0 3.9-2.3 4.7-4.6 "
               "5 .4.3.7.9.7 1.9V21c0 .3.2.6.7.5A10 10 0 0 0 12 2z")


def icon(name: str, cls: str = "") -> str:
    c = f' class="{cls}"' if cls else ""
    if name == "github":
        return f'<svg{c} viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path d="{GITHUB_PATH}"/></svg>'
    return (f'<svg{c} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{ICON[name]}"/></svg>')


LOGO = ('<svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="9" fill="var(--ink)"/>'
        '<path d="M8.5 21.5l5.2-5.2 3.8 3.4 6-7.2" fill="none" stroke="var(--bg)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M19.2 12.3h4.5v4.5" fill="none" stroke="var(--bg)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')
FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="9" fill="#0b0d12"/>'
           '<path d="M8.5 21.5l5.2-5.2 3.8 3.4 6-7.2M19.2 12.3h4.5v4.5" fill="none" stroke="#fff" stroke-width="2.6" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>\n')

# ---------------------------------------------------------------- events (from the run logs)

WHAT = {"launch": "Started a test", "ship": "Shipped to everyone", "stop": "Stopped a test",
        "autostop": "Auto-stopped: it was hurting conversion", "fix": "Reported a bug, engineering fixed it",
        "false_alarm": "False alarm: nothing was broken"}


def event_li(e: dict) -> str:
    subject = f": {esc(e['subject'])}" if e["subject"] else ""
    why = f'<span class="why">{esc(e["detail"])}</span>' if e["detail"] else ""
    return (f'<li class="ev {e["kind"]}"><span class="ic">{icon(e["kind"] if e["kind"] in ICON else "none")}</span>'
            f'<div><span class="what">{WHAT.get(e["kind"], e["kind"])}</span>{subject}{why}</div></li>')


def busiest_week(s: dict) -> dict | None:
    def score(w):
        return len(w["events"]) + 2 * sum(e["kind"] != "launch" for e in w["events"]) + 10 * sum(e["kind"] == "fix" for e in w["events"])
    return max(s["weeks_log"], key=score) if s["weeks_log"] else None


def upto(s: dict, week: int, kind: str) -> int:
    return sum(e["kind"] == kind for w in s["weeks_log"] if w["week"] <= week for e in w["events"])


# ---------------------------------------------------------------- layout

NAV = [("/how-it-works/", "How it works"), ("/benchmark/", "Benchmark"), ("/season/", "Season results"), ("/docs/", "Docs")]
FONTS = ("https://fonts.googleapis.com/css2?family=Geist:wght@400..700&family=Geist+Mono:wght@400..600"
         "&family=Instrument+Serif:ital@1&display=swap")
ASSETS: dict[str, str] = {}  # logical name -> fingerprinted path


def header(path: str) -> str:
    cur = ' aria-current="page"'
    links = "".join(f'<li><a href="{h}"{cur if path == h else ""}>{t}</a></li>' for h, t in NAV)
    return f"""<a class="skip" href="#main">Skip to content</a>
<header class="site-head">
  <div class="wrap nav">
    <a class="logo" href="/" aria-label="{NAME} home">{LOGO}<span>{NAME}</span></a>
    <nav aria-label="Main"><ul class="nav-links">{links}</ul></nav>
    <div class="nav-end">
      <button class="icon-btn theme-btn" type="button" aria-label="Switch color theme">{icon("sun", "sun")}{icon("moon", "moon")}</button>
      <a class="icon-btn" href="{REPO}" aria-label="Lift on GitHub" rel="noopener">{icon("github")}</a>
      <a class="btn btn-primary btn-sm" href="/docs/">Get started</a>
      <button class="icon-btn menu-btn" type="button" aria-label="Menu" aria-expanded="false" aria-controls="mobile-nav">{icon("menu")}</button>
    </div>
  </div>
  <nav id="mobile-nav" class="mobile-nav wrap" aria-label="Mobile" hidden><ul>{links}<li><a href="{REPO}">GitHub</a></li></ul></nav>
</header>"""


def footer() -> str:
    return f"""<footer class="site-foot">
  <div class="wrap">
    <div class="foot-grid">
      <div>
        <a class="logo" href="/">{LOGO}<span>{NAME}</span></a>
        <p>An AI experimentation analyst for online stores. The AI plans; code calculates.</p>
      </div>
      <div><h2>Product</h2><ul>
        <li><a href="/how-it-works/">How it works</a></li><li><a href="/season/">Season results</a></li>
        <li><a href="/benchmark/">LiftBench</a></li><li><a href="/#faq">FAQ</a></li></ul></div>
      <div><h2>Developers</h2><ul>
        <li><a href="/docs/">Quickstart</a></li><li><a href="/docs/#commands">CLI reference</a></li>
        <li><a href="{REPO}">Source on GitHub</a></li><li><a href="/llms.txt">llms.txt</a></li></ul></div>
      <div><h2>More</h2><ul>
        <li><a href="https://github.com/muaz-32">Made by Muazul Islam</a></li>
        <li><a href="https://github.com/muaz-32/bugfix-agent">bugfix-agent</a></li>
        <li><a href="/sitemap.xml">Sitemap</a></li></ul></div>
    </div>
    <div class="foot-base"><span>Results on this site come from simulated stores with a known hidden truth.</span>
      <span>Built from the real runs on {TODAY}.</span></div>
  </div>
</footer>"""


def crumbs_html(crumbs: list[tuple[str, str]]) -> str:
    items = "".join(f'<li><a href="{h}">{esc(t)}</a></li>' if i < len(crumbs) - 1 else f'<li aria-current="page">{esc(t)}</li>'
                    for i, (h, t) in enumerate(crumbs))
    return f'<nav aria-label="Breadcrumb"><ol class="crumbs">{items}</ol></nav>'


def breadcrumb_ld(crumbs: list[tuple[str, str]]) -> dict:
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": t, "item": SITE + h} for i, (h, t) in enumerate(crumbs)]}


def page(path: str, title: str, description: str, body: str, ld: list[dict], og_type: str = "website",
         chart: dict | None = None) -> str:
    url = SITE + path
    graph = {"@context": "https://schema.org", "@graph": ld}
    chart_json = (f'<script type="application/json" id="chart-data">{json.dumps(chart, separators=(",", ":"))}</script>'
                  if chart else "")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<script>try{{document.querySelector('meta[name="color-scheme"]').content=localStorage.getItem("color-scheme")??"light dark"}}catch(e){{}}</script>
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{url}">
<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1">
<meta name="author" content="Muazul Islam">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#fafaf8">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0a0c0f">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="{NAME}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Lift: the AI experimentation analyst that can't fudge the math">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
<meta name="twitter:image" content="{SITE}/og.png">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
<link rel="alternate" type="text/plain" title="LLM summary" href="/llms.txt">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONTS}">
<link rel="stylesheet" href="{ASSETS['style.css']}">
<script type="application/ld+json">{json.dumps(graph, separators=(",", ":"), ensure_ascii=False)}</script>
</head>
<body>
{header(path)}
<main id="main">
{body}
</main>
{footer()}
{chart_json}
<script src="{ASSETS['app.js']}" defer></script>
</body>
</html>
"""


# ---------------------------------------------------------------- shared blocks

def chart_payload() -> dict:
    series = [{"key": "oracle", "name": "Best possible (knows the truth)", "short": "Best possible", "cls": "ref", "data": [0, *ORACLE]}]
    if AGENT:
        name = "Lift agent" + ("" if AGENT_DONE else f" ({AGENT['weeks_done']} of {AGENT['weeks']} weeks so far)")
        series.append({"key": "agent", "name": name, "short": "Lift agent", "cls": "s1", "data": [0, *AGENT["series"]]})
    series += [{"key": "checklist", "name": "Checklist, no AI", "short": "Checklist", "cls": "s2", "data": [0, *CHECK["series"]]},
               {"key": "ship_all", "name": "Ship every idea untested", "short": "Ship everything", "cls": "s3", "data": [0, *SHIP_ALL]}]
    return {"start_day": DATA["start_day"], "days": DAYS, "weeks": WEEKS, "series": series,
            "bugs": [{"label": bug_label(b["label"]), "start_day": b["start_day"]} for b in DATA["bugs"]]}


def chart_block(title: str = "Extra revenue over the season") -> str:
    ch = chart_payload()
    legend = "".join(f'<li><span class="key k-{s["cls"]}"></span>{esc(s["name"])}</li>' for s in ch["series"])
    head = "".join(f'<th class="r" scope="col">{esc(s["short"])}</th>' for s in ch["series"])
    rows = ""
    for w in range(1, DAYS // 7 + 1):
        cells = "".join(f'<td class="r">{money(s["data"][w * 7]) if w * 7 < len(s["data"]) else "–"}</td>' for s in ch["series"])
        rows += f'<tr><th scope="row">End of week {w}</th>{cells}</tr>'
    return f"""<figure class="chart-card" style="margin:0">
  <div class="chart-top"><div><h3>{esc(title)}</h3>
    <p>Cumulative, above doing nothing, which earns {short(DATA['baseline_revenue'])} over the same {DAYS} days. Red lines: a bug starts.</p></div></div>
  <ul class="legend">{legend}</ul>
  <div class="chart" id="chart"><noscript><p class="quiet">The chart needs JavaScript; the table below has the same numbers.</p></noscript></div>
  <figcaption class="chart-note">{esc(season_sentence())}</figcaption>
  <details class="table-view"><summary>Show as a table</summary>
    <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th scope="col">Week</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>
  </details>
</figure>""", ch


def compare_table() -> str:
    def row(label, a, c, hi=True):
        return f'<tr><th scope="row">{label}</th><td class="{"hi" if hi else ""}">{a}</td><td>{c}</td></tr>'
    y = lambda t: f'<span class="y">{icon("check")}{t}</span>'
    n = lambda t: f'<span class="n">{icon("bad")}{t}</span>'
    return f"""<div class="table-wrap"><table class="compare">
<thead><tr><th scope="col">On {A['stores']} LiftBench stores, same model</th><th scope="col">Lift agent</th><th scope="col">Plain chat with a CSV export</th></tr></thead>
<tbody>
{row("Planted problems found", f"{A['found']}/{A['planted']}", f"{C['found']}/{C['planted']}")}
{row("…with the exact segment", f"{A['exact_segment']}/{A['planted']}", f"{C['exact_segment']}/{C['planted']}")}
{row("…with the right start day", f"{A['right_day']}/{A['planted']}", f"{C['right_day']}/{C['planted']}")}
{row("False alarms", str(A['false_alarms']), str(C['false_alarms']))}
{row("Experiment verdicts right", f"{A['experiments_correct']}/{A['experiments']}", f"{C['experiments_correct']}/{C['experiments']}")}
{row("Stores with a perfect report", f"{A['perfect']}/{A['stores']}", f"{C['perfect']}/{C['stores']}")}
{row("Statistics computed by", y("A tested stats engine"), n("The model, in its head"))}
{row("Median tokens per store", f"{round(A['median_tokens'] / 1000)}k", f"{round(C['median_tokens'] / 1000)}k", hi=False)}
</tbody></table></div>"""


RULES = [
    ("Only winners ship", "A change goes to everyone only if the stats engine's verdict is <code>winner</code>. The model can ask; code says no."),
    ("No peeking", "Before a test reaches its planned sample size the verdict is <code>too_early</code>, however good it looks."),
    ("Broken splits are rejected", "If a 50/50 test didn't get a 50/50 split (a sample-ratio mismatch), the result can't be trusted: <code>broken_split</code>."),
    ("Revenue is a guardrail", "More orders at a much lower order value is a <code>guardrail_fail</code>, not a win."),
    ("One test per funnel step", "Tests on the same step would contaminate each other, so a step holds one test until it ends."),
    ("Harmful tests stop themselves", "A test that significantly hurts conversion is auto-stopped, whatever the model planned."),
    ("Safe queries only", "Every filter the model sends is validated and parameterised before it touches the data store."),
    ("Graded against a hidden truth", "Planted problems and true effects never enter the data, so the score can't be gamed."),
]


def rules_list() -> str:
    return '<ul class="rules">' + "".join(
        f'<li>{icon("lock")}<div><b>{t}</b><span>{d}</span></div></li>' for t, d in RULES) + "</ul>"


def faq_items() -> list[tuple[str, str]]:
    return [
        ("What is Lift?",
         f"Lift is an AI experimentation analyst for online stores. Each week it checks the checkout funnel for problems, "
         f"plans and runs A/B tests, decides them with a deterministic statistics engine, ships only real winners and "
         f"reports bugs to engineering. A language model chooses what to look at and what to try; code calculates "
         f"every number."),
        ("How is Lift different from pasting my data into ChatGPT?",
         f"On LiftBench, the same model ({MODEL}) found {A['found']} of {A['planted']} planted problems as Lift, against "
         f"{C['found']} of {C['planted']} when it was given a dashboard-style CSV export in one chat message. Chat raised "
         f"{C['false_alarms']} false alarms to Lift's {A['false_alarms']}, and got {C['experiments_correct']} of "
         f"{C['experiments']} experiment verdicts right to Lift's {A['experiments_correct']} of {A['experiments']}. "
         f"Lift investigates with tools and leaves the statistics to code."),
        ("Can the AI ship a change on its own?",
         "Only inside rules enforced in code. A change ships only when the stats engine's verdict is winner, which already "
         "requires the full planned sample, a healthy 50/50 split and no revenue guardrail failure. By default a season "
         "approves requests that pass those rules; with <code>--approve ask</code> you answer every request yourself."),
        ("How does Lift avoid false winners from peeking?",
         "Every test has a planned sample size from a power calculation. Until it is reached the verdict is too_early. "
         "The test suite shows why: checking an A/A test every day and stopping at the first p &lt; 0.05 produces far more "
         "than 5% false winners."),
        ("Which language models does Lift work with?",
         "Any OpenAI-compatible endpoint: Groq, Gemini, OpenRouter and local Ollama are built in, plus Anthropic's Claude. "
         f"All published results use {MODEL} on Groq's free tier."),
        ("How much money did Lift make in the simulated season?", esc(season_sentence())),
        ("Does Lift work on real store data?",
         "Not yet. Today Lift runs on a built-in simulator that generates realistic store traffic with planted problems and "
         "known true effects, so every decision can be graded. The data layer is a DuckDB store of visits, funnel events, "
         "orders and experiment exposures; connecting a real store means loading its data into that shape."),
        ("Is Lift free?",
         f"Lift is a Python project you run yourself, and its source is on <a href=\"{REPO}\">GitHub</a>. The published "
         f"runs used a free model tier."),
        ("What does \"the AI plans, code calculates\" mean?",
         "Language models are unreliable at statistics: they call winners from noise and celebrate more orders while revenue "
         "falls. In Lift the model decides what to investigate and which experiment to try; sample sizes, z-tests, "
         "Welch's t-test, the sample-ratio check and multiple-testing correction are computed by tested code."),
    ]


def plain(s: str) -> str:
    return re.sub(r"<[^>]+>", "", html.unescape(s))


# ---------------------------------------------------------------- pages

def home() -> str:
    src = AGENT if AGENT and AGENT["weeks_log"] else CHECK
    who = "Lift" if src is AGENT else "The checklist"
    wk = busiest_week(src)
    w = wk["week"] if wk else 1
    events = "".join(event_li(e) for e in (wk["events"][:5] if wk else []))
    earned = src["series"][min(len(src["series"]), w * 7) - 1]
    ship = next((e for e in (wk["events"] if wk else []) if e["kind"] == "ship"), None)
    req = f"""<div class="req"><p class="sec-label" style="margin:0">Ship request</p>
        <p><b style="color:var(--ink)">{esc(ship['subject'])}</b></p>
        <div class="rule">{icon("check")}Stats engine verdict: winner</div>
        <div class="rule">{icon("check")}Full planned sample reached</div>
        <div class="rule">{icon("check")}50/50 split and revenue guardrail held</div>
        <div style="margin-top:12px"><span class="badge">Approved within the rules</span></div></div>""" if ship else ""
    day0 = DATA["start_day"] + 7 * (w - 1)
    terminal = f"""<div class="term" aria-hidden="true"><div><span class="p">$</span> lift season run stores/season-agent</div>
<div class="d">week {w} · day {day0} · reading the briefing…</div>
<div><span class="g">✓</span> {len(wk['events']) if wk else 0} decisions · report filed · 7 days pass</div></div>"""

    bench_pill = f'<a class="pill" href="/benchmark/"><b>LiftBench</b><span>Found {A["found"]}/{A["planted"]} planted problems. Plain chat: {C["found"]}/{C["planted"]}</span>{icon("arrow", "arrow")}</a>'
    value_tile = ((short(AGENT["value"]), f"extra revenue in a {WEEKS}-week season ({pct(AGENT['value'], ORACLE_END)}% of the best possible)")
                  if AGENT_DONE else (f"{pct(AGENT['value'], ORACLE[AGENT['weeks_done'] * 7 - 1])}%" if AGENT else "–",
                                      f"of the best possible revenue so far in its season ({AGENT['weeks_done'] if AGENT else 0} of {WEEKS} weeks played)"))
    chart, ch = chart_block("What each approach earned, day by day")
    faq = faq_items()
    faq_html = "".join(f'<details{" open" if i == 0 else ""}><summary>{esc(q)}</summary><div class="a"><p>{a}</p></div></details>'
                       for i, (q, a) in enumerate(faq))
    body = f"""
<section class="hero">
  <div class="wrap">
    <div class="hero-copy">
      {bench_pill}
      <h1>Your A/B tests, run by an agent that <span class="serif">can't fudge the math.</span></h1>
      <p class="lede">Lift watches your store's funnel every week, finds what broke, runs experiments with correct statistics
        and ships only real winners. The AI decides what to look at. Code decides what the numbers mean.</p>
      <div class="cta-row">
        <a class="btn btn-primary" href="/docs/">Get started {icon("arrow", "arrow")}</a>
        <a class="btn btn-ghost" href="/season/">See a 10-week season</a>
      </div>
      <div class="fine"><span>{icon("check")}Python, runs locally</span><span>{icon("check")}Works on a free model tier</span><span>{icon("check")}Every number from a tested stats engine</span></div>
    </div>
    <div class="stage">
      <div class="window">
        <div class="win-bar"><div class="dots"><i></i><i></i><i></i></div><span class="win-title">season-shop · week {w} of {WEEKS}</span>
          <div class="win-tabs"><span class="on">Weekly brief</span><span>Experiments</span><span>Notebook</span></div></div>
        <div class="brief">
          <div class="brief-main">
            <div class="brief-head"><h2>Week {w}: what {who} did</h2><span class="badge">Report filed</span></div>
            <div class="kpis">
              <div class="kpi"><small>Extra revenue</small><b>{short(earned)}</b></div>
              <div class="kpi"><small>Winners shipped</small><b>{upto(src, w, "ship")}</b></div>
              <div class="kpi"><small>Bugs caught</small><b>{upto(src, w, "fix")}</b></div>
            </div>
            <p class="sec-label">Decisions this week</p>
            <ul class="events">{events}</ul>
          </div>
          <div class="brief-side">
            {req}
            <div class="req"><p class="sec-label" style="margin:0">Checked every week</p>
              <p style="margin-bottom:0">Every funnel step over the last 28 days, each running test's verdict, and the untested backlog.</p></div>
          </div>
        </div>
      </div>
      {terminal}
    </div>
    <p class="stage-cap">A real week from Lift's simulated season, drawn from the run log.</p>
  </div>
</section>

<section style="padding-top:40px">
  <div class="wrap">
    <div class="proof reveal">
      <div><b>{A['found']}/{A['planted']}</b><span>planted problems found <em>(plain chat: {C['found']}/{C['planted']})</em></span></div>
      <div><b>{A['experiments_correct']}/{A['experiments']}</b><span>experiment verdicts right <em>(chat: {C['experiments_correct']}/{C['experiments']})</em></span></div>
      <div><b>{A['false_alarms']}</b><span>false alarm in {A['stores']} stores <em>(chat: {C['false_alarms']})</em></span></div>
      <div><b>{value_tile[0]}</b><span>{value_tile[1]}</span></div>
    </div>
    <p class="note">Measured on simulated stores with a hidden truth, using {esc(MODEL)} on Groq's free tier. <a href="/benchmark/">Method and per-store results</a>.</p>
  </div>
</section>

<section id="what" style="padding-top:40px">
  <div class="wrap define">
    <div><span class="eyebrow">What is Lift?</span><h2>An analyst that tests ideas instead of guessing</h2></div>
    <div>
      <p class="answer"><strong>Lift is an AI experimentation analyst for online stores.</strong> Every week it checks each step of the
        checkout funnel, finds where customers drop off and why, runs A/B tests on the most promising ideas, and ships a change only
        when a statistics engine says it really won.</p>
      <dl>
        <div><dt>Who it's for</dt><dd>Growth and product teams that have more ideas than traffic, and no analyst to run every test properly.</dd></div>
        <div><dt>What it does</dt><dd>Diagnoses funnel problems, plans tests with the right sample size, decides them, ships winners, files bug tickets.</dd></div>
        <div><dt>What it won't do</dt><dd>Call a winner early, ship a loser, or trust a test whose traffic split is broken. Those rules live in code.</dd></div>
      </dl>
    </div>
  </div>
</section>

<section id="features" class="band">
  <div class="wrap">
    <div class="sec-head"><span class="eyebrow">Product</span><h2>Everything a careful analyst does, every week</h2>
      <p>Lift uses tools, not intuition. Each tool is backed by the data store and the stats engine, so the model never does arithmetic.</p></div>
    <div class="bento">
      <article class="card wide reveal"><div class="feat-ic">{icon("search")}</div><h3>Finds what broke, and when</h3>
        <p>A health check covers every funnel step each week. When a step drops, Lift splits it by device, browser, country and source, and finds the day it changed.</p>
        <div class="viz"><div class="mini-q"><b>health_check</b>() → payment below its usual rate<br><b>compare_segments</b>(by=browser, step=payment)<br><b>when_did_it_change</b>(step=payment) <span class="ok">→ day 30, Safari only</span></div></div></article>
      <article class="card wide reveal"><div class="feat-ic">{icon("sigma")}</div><h3>Statistics it can't skip</h3>
        <p>Every verdict runs the same checks in the same order. A test that fails one never reaches the next.</p>
        <div class="viz"><div class="verdict-chain"><span>broken_split?</span><span>too_early?</span><span>guardrail_fail?</span><span class="win">winner / loser / no_effect</span></div></div></article>
      <article class="card reveal"><div class="feat-ic">{icon("shield")}</div><h3>Ships only winners</h3>
        <p>Shipping, stopping and launching go through rules in code: one test per funnel step, and harmful tests stop themselves.</p></article>
      <article class="card reveal"><div class="feat-ic">{icon("user")}</div><h3>You stay in charge</h3>
        <p>Run it hands-off within the rules, or with <code>--approve ask</code> to answer every launch and ship request yourself.</p></article>
      <article class="card reveal"><div class="feat-ic">{icon("book")}</div><h3>Remembers week to week</h3>
        <p>A weekly briefing plus a notebook Lift rewrites itself: what it's testing, what it learned, what to check next.</p></article>
      <article class="card wide reveal"><div class="feat-ic">{icon("chip")}</div><h3>Works with the model you have</h3>
        <p>Groq, Gemini, OpenRouter, a local Ollama model or Claude. Every published result was produced on a free tier.</p></article>
      <article class="card wide reveal"><div class="feat-ic">{icon("coins")}</div><h3>Scored in money, not vibes</h3>
        <p>A season's score is the exact expected revenue it earned above doing nothing, worked out from the hidden truth, so luck can't move it.</p></article>
    </div>
  </div>
</section>

<section id="how">
  <div class="wrap">
    <div class="sec-head"><span class="eyebrow">How a week works</span><h2>Four steps, then seven days pass</h2>
      <p>Lift runs as a weekly session. Nothing carries over except what's written down, just like a real analyst coming back on Monday.</p></div>
    <ol class="steps">
      <li class="reveal"><h3>Read the briefing</h3><p>What happened since last week, every running test's verdict, the untested ideas and how long each would take to test.</p></li>
      <li class="reveal"><h3>Check the funnel</h3><p>A health check of every step over the last 28 days. Anything unusual gets investigated by segment and start day.</p></li>
      <li class="reveal"><h3>Decide</h3><p>Stop tests that are done, request ships for winners, propose new tests. Code checks each request against the rules.</p></li>
      <li class="reveal"><h3>Report</h3><p>A written report. Problems in it go to engineering as tickets: a real bug gets fixed, a false alarm wastes their time.</p></li>
    </ol>
    <p style="margin-top:28px"><a class="more" href="/how-it-works/">How Lift works under the hood {icon("arrow", "arrow")}</a></p>
  </div>
</section>

<section id="results" class="band">
  <div class="wrap">
    <div class="sec-head"><span class="eyebrow">Season results</span><h2>Ten weeks running a store, scored in dollars</h2>
      <p>The same store, the same 12 ideas and the same two bugs, run four ways. The best possible line knows the hidden truth.</p></div>
    {chart}
    <p style="margin-top:22px"><a class="more" href="/season/">Week by week, and what each idea really did {icon("arrow", "arrow")}</a></p>
  </div>
</section>

<section id="compare">
  <div class="wrap">
    <div class="sec-head"><span class="eyebrow">Lift vs. chat</span><h2>Why not just paste the data into a chatbot?</h2>
      <p>Because a summary hides the problem, and a model doing statistics in its head guesses. Same model, same stores, same grader.</p></div>
    {compare_table()}
  </div>
</section>

<section id="rules" class="band">
  <div class="wrap">
    <div class="sec-head"><span class="eyebrow">Guardrails</span><h2>Rules the AI can't break</h2>
      <p>The model proposes. These checks run in code on every request, so a confident model can't talk its way past them.</p></div>
    {rules_list()}
  </div>
</section>

<section id="faq">
  <div class="wrap">
    <div class="sec-head center"><span class="eyebrow">FAQ</span><h2>Questions, answered</h2></div>
    <div class="faq">{faq_html}</div>
  </div>
</section>

<div class="cta-band">
  <div class="wrap">
    <div class="cta-box">
      <div><h2>Run a season on your machine</h2><p>Install Lift, simulate a store and watch it work, week by week. A free Groq key is enough.</p>
        <div class="cta-row" style="justify-content:flex-start"><a class="btn btn-primary" href="/docs/">Read the quickstart</a>
        <a class="btn btn-ghost" href="{REPO}">{icon("github")}View source</a></div></div>
      <pre class="code"><span class="c"># install</span>
<span class="p">$ </span>git clone {REPO}
<span class="p">$ </span>cd lift-experimentation-agent && pip install -e .
<span class="c"># a 10-week season, run by Lift</span>
<span class="p">$ </span>lift season new scenarios/season-shop.json stores/s1
<span class="p">$ </span>lift season run stores/s1
<span class="p">$ </span>lift season score stores/s1</pre>
    </div>
  </div>
</div>"""
    ld = [
        {"@type": "WebSite", "@id": SITE + "/#website", "url": SITE + "/", "name": NAME, "description": TAGLINE, "inLanguage": "en"},
        {"@type": "SoftwareApplication", "@id": SITE + "/#app", "name": NAME, "url": SITE + "/",
         "description": "An AI experimentation analyst for online stores: finds funnel problems, runs A/B tests with correct statistics and ships only real winners.",
         "applicationCategory": "BusinessApplication", "applicationSubCategory": "A/B testing and conversion analytics",
         "operatingSystem": "Linux, macOS, Windows", "softwareRequirements": "Python 3.11+",
         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
         "author": AUTHOR, "sameAs": [REPO], "image": SITE + "/og.png",
         "featureList": ["Weekly funnel health checks", "Segment and start-day diagnosis", "A/B test planning with power calculations",
                         "Deterministic verdicts: sample-ratio mismatch, too early, guardrails", "Ships only statistically significant winners",
                         "Human approval mode", "Works with Groq, Gemini, OpenRouter, Ollama and Claude"]},
        {"@type": "SoftwareSourceCode", "name": "lift-experimentation-agent", "codeRepository": REPO, "programmingLanguage": "Python", "author": AUTHOR},
        {"@type": "FAQPage", "@id": SITE + "/#faq", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in faq]},
    ]
    return page("/", f"{NAME}: an AI A/B testing analyst that can't fudge the math",
                f"Lift finds where shoppers drop off, runs A/B tests with correct statistics and ships only real winners. "
                f"It found {A['found']}/{A['planted']} planted problems; plain chat found {C['found']}/{C['planted']}.",
                body, ld, chart=ch)


def page_head(crumbs, eyebrow, h1, lede, tldr) -> str:
    return f"""<div class="page-head"><div class="wrap">{crumbs_html(crumbs)}<span class="eyebrow">{eyebrow}</span>
  <h1>{h1}</h1><p class="lede">{lede}</p><div class="tldr"><b>In short</b>{tldr}</div></div></div>"""


def season() -> str:
    crumbs = [("/", "Home"), ("/season/", "Season results")]
    chart, ch = chart_block()

    def weeks_panel(s, pid, hidden):
        if not s:
            return f'<div id="{pid}" class="weeks"{" hidden" if hidden else ""}><p class="quiet">Not played yet.</p></div>'
        by = {w["week"]: w["events"] for w in s["weeks_log"]}
        cards = ""
        for w in range(1, s["weeks_done"] + 1):
            ev = by.get(w, [])
            inner = f'<ul class="events">{"".join(event_li(e) for e in ev)}</ul>' if ev else '<p class="quiet">No changes: tests kept running.</p>'
            cards += f'<article class="card wk"><h3>Week {w} · day {DATA["start_day"] + 7 * (w - 1)}</h3>{inner}</article>'
        if s["weeks_done"] < s["weeks"]:
            cards += f'<article class="card wk"><h3>Weeks {s["weeks_done"] + 1}–{s["weeks"]}</h3><p class="quiet">Still to be played.</p></article>'
        return f'<div id="{pid}" class="weeks"{" hidden" if hidden else ""}>{cards}</div>'

    agent_day = DATA["start_day"] + 7 * AGENT["weeks_done"] if AGENT else 0

    def fate(s, idea, reached):
        f = s["fate"].get(idea["id"]) if s else None
        good_idea = idea["conversion"] * idea["order_value"] > 1
        if not s:
            return '<span class="verdict none">–</span>'
        if f == "shipped":
            k, t = ("good", "Shipped") if good_idea else ("bad", "Shipped (hurt revenue)" if idea["conversion"] * idea["order_value"] < 1 else "Shipped (no effect)")
        elif f == "stopped":
            k, t = ("bad", "Stopped (missed a gain)") if good_idea else ("good", "Stopped")
        elif f == "running":
            k, t = "none", "Testing"
        elif idea["available_day"] >= reached:
            k, t = "none", "Not arrived yet"
        else:
            k, t = ("bad", "Not tested (missed a gain)") if good_idea else ("good", "Skipped")
        return f'<span class="verdict {k}">{icon("check" if k == "good" else "bad" if k == "bad" else "none")}{t}</span>'

    rows = ""
    for i in DATA["ideas"]:
        v = i["conversion"] * i["order_value"]
        label = "Sells more, earns less" if i["order_value"] < 1 < i["conversion"] else "Real gain" if v > 1 else "Hurts" if v < 1 else "Does nothing"
        detail = "no change" if abs(v - 1) < 1e-9 else f"{'+' if v > 1 else '−'}{abs(round((v - 1) * 100))}% revenue per visitor"
        if i["order_value"] < 1:
            detail += f" (orders +{round((i['conversion'] - 1) * 100)}%, order value −{round((1 - i['order_value']) * 100)}%)"
        arrives = f" · arrives week {(i['available_day'] - DATA['start_day']) // 7 + 1}" if i["available_day"] > DATA["start_day"] else ""
        rows += (f'<tr><td><b>{esc(i["title"])}</b><span class="kind">{i["step"]} step{arrives}</span></td>'
                 f'<td><b>{label}</b><span class="kind">{detail}</span></td>'
                 f'<td>{fate(AGENT, i, agent_day)}</td><td>{fate(CHECK, i, DATA["end_day"])}</td></tr>')
    for b in DATA["bugs"]:
        cells = ""
        for s in (AGENT, CHECK):
            reached = agent_day if s is AGENT else DATA["end_day"]
            p = next((x for x in s["problems"] if x["label"] == b["label"]), None) if s else None
            if not s:
                cells += '<td><span class="verdict none">–</span></td>'
            elif p and p.get("reported_day") is not None:
                cells += f'<td><span class="verdict good">{icon("check")}Caught after {p["days_to_report"]} days</span></td>'
            elif b["start_day"] >= reached:
                cells += f'<td><span class="verdict none">{icon("none")}Not happened yet</span></td>'
            else:
                cells += f'<td><span class="verdict bad">{icon("bad")}{"Never looks" if s is CHECK else ("Never caught" if AGENT_DONE else "Not caught yet")}</span></td>'
        rows += (f'<tr><td><b>{esc(bug_label(b["label"]))}</b><span class="kind">a bug from day {b["start_day"]}, not an idea</span></td>'
                 f'<td><span class="kind">Engineering fixes it 2 days after a correct report</span></td>{cells}</tr>')

    stats = [(short(ORACLE_END), "the most any policy could earn (it knows the truth)"),
             (short(CHECK["value"]), f"a no-AI checklist: {pct(CHECK['value'], ORACLE_END)}% of the best possible"),
             (short(SHIP_ALL_END), f"shipping every idea untested: {pct(SHIP_ALL_END, ORACLE_END)}%")]
    if AGENT:
        played = "over the full season" if AGENT_DONE else f"after {AGENT['weeks_done']} of {WEEKS} weeks"
        stats.insert(0, (short(AGENT["value"]), f"Lift, {played}"))
    tiles = "".join(f'<div class="card stat-card"><b>{b}</b><span>{esc(t)}</span></div>' for b, t in stats)
    notebook = (f'<div class="page-sec"><div class="wrap"><h2>Lift\'s notebook</h2><p>Lift doesn\'t see last week\'s conversation. '
                f'This is the note it rewrote for itself at the end of its latest session, verbatim.</p>'
                f'<pre class="code" style="white-space:pre-wrap;max-width:820px">{esc(AGENT["notebook"])}</pre></div></div>') if AGENT and AGENT.get("notebook") else ""
    wrong = ""
    if AGENT and AGENT_DONE:
        items = []
        for i in DATA["ideas"]:
            v = i["conversion"] * i["order_value"]
            if AGENT["fate"].get(i["id"]) == "shipped" and v < 1:
                why = (f"It sells more but earns less: orders +{round((i['conversion'] - 1) * 100)}%, order value "
                       f"−{round((1 - i['order_value']) * 100)}%." if i["order_value"] < 1 < i["conversion"] else "It hurts revenue.")
                items.append(f"<li><strong>Shipped “{esc(i['title'])}”.</strong> {why} Its test came out a winner on "
                             f"{i['step']} conversion, and the revenue-per-visitor guardrail didn't find a significant drop, so it shipped.</li>")
        for p in AGENT["problems"]:
            if p.get("reported_day") is None:
                lbl = bug_label(p["label"])
                items.append(f"<li><strong>Never reported a bug:</strong> {esc(lbl[:1].lower() + lbl[1:])}, "
                             f"from day {p['start_day']}.</li>")
        if AGENT["false_alarms"]:
            n = AGENT["false_alarms"]
            items.append(f"<li><strong>{n} false alarm{'s' if n > 1 else ''}:</strong> engineering looked for a problem that wasn't there.</li>")
        notes = "".join(f'<div class="tldr" style="margin-top:20px"><b>Correction</b>{esc(c["text"])}</div>'
                        for c in AGENT.get("corrections", []))
        if items or notes:
            wrong = (f'<div class="page-sec prose"><div class="wrap"><h2>What Lift got wrong</h2>'
                     f'<p>{"Lift beat the checklist, but not by being right every time." if AGENT["value"] > CHECK["value"] else "Where Lift fell short."}</p><ul>{"".join(items)}</ul>{notes}</div></div>')

    def kind(i):
        v = i["conversion"] * i["order_value"]
        return "discount" if i["order_value"] < 1 < i["conversion"] else "gain" if v > 1 else "hurts" if v < 1 else "nothing"
    k = [kind(i) for i in DATA["ideas"]]
    kinds = (f"{k.count('gain')} are real gains, {k.count('nothing')} do nothing, {k.count('hurts')} hurts, and "
             f"<strong>{k.count('discount')} discounts sell more but earn less</strong>.")
    body = f"""{page_head(crumbs, "Case study", "Ten weeks running a store, scored in dollars",
        "One simulated store, twelve ideas arriving over the season, two bugs that start mid-season, and four ways to run it.",
        esc(season_sentence()))}
<div class="page-sec" style="padding-top:12px"><div class="wrap"><div class="grid-{len(stats) if len(stats) < 4 else 2}" style="grid-template-columns:repeat(auto-fit,minmax(220px,1fr))">{tiles}</div></div></div>
<div class="page-sec"><div class="wrap">{chart}</div></div>
<div class="page-sec prose"><div class="wrap">
  <h2>The setup</h2>
  <p>The store <code>season-shop</code> gets about 4,000 visits a day. Over {WEEKS} weeks, {len(DATA['ideas'])} ideas arrive in the backlog,
  {sum(i['available_day'] > DATA['start_day'] for i in DATA['ideas'])} of them mid-season. {kinds} Two bugs start during the season: {esc(DATA['bugs'][0]['label'])}, and {esc(DATA['bugs'][1]['label'])}.
  A test holds its funnel step until it ends, so testing a weak idea first delays the good ones.</p>
  <h3>The four ways to run it</h3>
  <ul>
    <li><strong>Lift agent</strong>: the model ({esc(MODEL)}) runs a weekly session with tools; requests are approved when they pass the code rules.</li>
    <li><strong>Checklist, no AI</strong>: tests ideas in backlog order with the same stats engine and ships winners. It never looks for bugs.</li>
    <li><strong>Ship every idea untested</strong>: what happens without experiments.</li>
    <li><strong>Best possible</strong>: knows the truth, ships every real gain the day it arrives, and has bugs fixed as they start.</li>
  </ul>
  <h3>How it's scored</h3>
  <p>Each day's <em>expected</em> revenue is worked out exactly from the hidden truth: every visitor segment through the funnel, with the
  effects, tests and shipped changes active that day. Luck in the simulated traffic doesn't move the score, and it matches the simulator
  to within 2%. A season's value is the extra revenue above doing nothing, which earns {money(DATA['baseline_revenue'])} over the same days.</p>
</div></div>
<div class="page-sec"><div class="wrap">
  <h2>Week by week</h2><p>Every event below comes from the run log.</p>
  <div class="seg" role="group" aria-label="Whose season to show">
    <button type="button" aria-pressed="true" aria-controls="wk-agent"{"" if AGENT else " disabled"}>Lift agent</button>
    <button type="button" aria-pressed="false" aria-controls="wk-check">Checklist, no AI</button>
  </div>
  {weeks_panel(AGENT, "wk-agent", False)}
  {weeks_panel(CHECK, "wk-check", True)}
</div></div>
<div class="page-sec"><div class="wrap">
  <h2>The hidden truth</h2><p>What each idea really does, which neither policy could see, next to what each one decided.</p>
  <div class="table-wrap"><table id="truth"><thead><tr><th scope="col">Idea</th><th scope="col">Really does</th><th scope="col">Lift agent</th><th scope="col">Checklist</th></tr></thead><tbody>{rows}</tbody></table></div>
</div></div>
{wrong}
{notebook}"""
    ld = [breadcrumb_ld(crumbs),
          {"@type": "TechArticle", "headline": "Ten weeks running a store, scored in dollars", "description": season_sentence(),
           "url": SITE + "/season/", "author": AUTHOR, "datePublished": PUBLISHED, "dateModified": TODAY,
           "image": SITE + "/og.png", "about": {"@id": SITE + "/#app"}}]
    return page("/season/", "Season results: Lift vs a checklist over 10 weeks | Lift",
                "A simulated store run for 10 weeks by the Lift agent, a no-AI checklist and ship-everything, scored in exact expected revenue against the best possible.",
                body, ld, og_type="article", chart=ch)


def benchmark() -> str:
    crumbs = [("/", "Home"), ("/benchmark/", "LiftBench")]
    bars = ""
    for label, k, of in [("Problems found", "found", "planted"), ("Exact segment", "exact_segment", "planted"),
                         ("Right start day", "right_day", "planted"), ("Experiment verdicts", "experiments_correct", "experiments"),
                         ("Perfect stores", "perfect", "stores")]:
        pair = ""
        for who, S, name in (("agent", A, "Lift agent"), ("chat", C, "Plain chat")):
            p = pct(S[k], S[of])
            pair += (f'<div class="bar {who}" tabindex="0" data-metric="{label}" data-pct="{p}" data-say="{name}: {S[k]} of {S[of]}" '
                     f'aria-label="{label}, {name}: {S[k]} of {S[of]} ({p}%)"><div class="track"><i style="width:{p}%"></i></div><b>{S[k]}/{S[of]}</b></div>')
        bars += f'<div class="bar-row"><span>{label}</span><div class="pair">{pair}</div></div>'
    traps = [("A real improvement", "winner"), ("Nothing really changed (A/A-like)", "no_effect: calling a winner is a false positive"),
             ("A tracking bug loses some of the variant's visits", "broken_split: the result can't be trusted"),
             ("More orders, but much less money per order", "guardrail_fail"), ("Started three days ago", "too_early")]
    trap_rows = "".join(f"<tr><td>{t}</td><td><code>{v.split(':')[0]}</code>{esc(v[len(v.split(':')[0]):])}</td></tr>" for t, v in traps)
    body = f"""{page_head(crumbs, "Benchmark", "LiftBench: an agent with tools vs. plain chat",
        f"{A['stores']} generated stores with planted problems and experiment traps. Two analysts, the same model, graded against the hidden truth the same way.",
        f"With tools and a stats engine, {esc(MODEL)} found {A['found']} of {A['planted']} planted problems with {A['false_alarms']} false alarm and got {A['experiments_correct']} of {A['experiments']} experiment verdicts right. Given a CSV export in one chat message, the same model found {C['found']} of {C['planted']}, raised {C['false_alarms']} false alarms and got {C['experiments_correct']} of {C['experiments']} verdicts right.")}
<div class="page-sec" style="padding-top:12px"><div class="wrap grid-2">
  <div class="card"><h2 style="font-size:18px;margin-bottom:6px">Results</h2>
    <ul class="legend"><li><span class="key k-s1"></span>Lift agent</li><li><span class="key k-s2"></span>Plain chat with a CSV export</li></ul>
    <div class="bars" style="margin-top:16px">{bars}</div></div>
  <div style="display:grid;gap:16px;align-content:start">
    <div class="card stat-card"><b>{A['false_alarms']} <span style="display:inline;font-size:1rem;color:var(--ink-3)">vs</span> {C['false_alarms']}</b><span>False alarms: problems reported that weren't there. In a live store, each one sends engineers on a chase.</span></div>
    <div class="card stat-card"><b>{round(A['median_tokens'] / 1000)}k <span style="display:inline;font-size:1rem;color:var(--ink-3)">vs</span> {round(C['median_tokens'] / 1000)}k</b><span>Median tokens per store. The agent costs about {round(A['median_tokens'] / C['median_tokens'])}× more, and is right far more often.</span></div>
    <div class="callout">Lift's remaining weakness is <strong>duplicates</strong> ({A['duplicates']}): after finding a bug it sometimes reports it again for a broader segment that only looks worse because it contains the broken one.</div>
  </div>
</div></div>
<div class="page-sec"><div class="wrap"><h2>Lift vs. chat, side by side</h2>{compare_table()}</div></div>
<div class="page-sec prose"><div class="wrap">
  <h2>How LiftBench works</h2>
  <p><code>lift bench generate</code> builds {A['stores']} stores with varied planted problems: one segment, two segments combined, or everyone;
  at different funnel steps and start days, plus quiet stores where nothing is wrong. Every generated store is checked before it's kept: each
  planted problem must be findable with the tools, and each experiment must get the verdict its trap is designed for. Nothing visible to the
  analyst hints at the answer; experiments have neutral names like <code>exp-1</code>.</p>
  <h3>The two analysts</h3>
  <ul><li><strong>Agent</strong>: Lift's tool-using analyst. It queries the funnel, compares segments, finds start days, and asks the stats engine for verdicts.</li>
  <li><strong>Chat</strong>: the model alone, given a dashboard-style CSV export (daily funnel, daily by device, each segment over the month, experiment totals) in one message. That's how most people use AI with their data today.</li></ul>
  <h3>Experiment traps</h3>
</div>
<div class="wrap"><div class="table-wrap" style="max-width:820px"><table><thead><tr><th scope="col">Trap</th><th scope="col">Correct verdict</th></tr></thead><tbody>{trap_rows}</tbody></table></div>
<p class="note">Model: {esc(MODEL)} on Groq's free tier, for both analysts. Per-store results: <a href="{REPO}/blob/main/bench/RESULTS.md">bench/RESULTS.md</a>.</p></div></div>"""
    ld = [breadcrumb_ld(crumbs),
          {"@type": "Dataset", "name": "LiftBench results: tool-using agent vs. plain chat", "url": SITE + "/benchmark/",
           "description": f"Results of grading two AI analysts on {A['stores']} simulated online stores with planted funnel problems and A/B test traps, against the hidden truth.",
           "creator": AUTHOR, "datePublished": PUBLISHED, "dateModified": TODAY, "isAccessibleForFree": True,
           "distribution": {"@type": "DataDownload", "encodingFormat": "text/markdown", "contentUrl": f"{REPO}/blob/main/bench/RESULTS.md"},
           "variableMeasured": ["planted problems found", "exact segment", "right start day", "false alarms", "experiment verdicts correct", "perfect stores", "median tokens per store"]}]
    return page("/benchmark/", "LiftBench: AI agent vs plain chat on store analytics | Lift",
                f"On {A['stores']} simulated stores the Lift agent found {A['found']}/{A['planted']} planted problems with {A['false_alarms']} false alarm; plain chat with a CSV found {C['found']}/{C['planted']} with {C['false_alarms']}.",
                body, ld, og_type="article")


def how() -> str:
    crumbs = [("/", "Home"), ("/how-it-works/", "How it works")]
    arch = [("Language model", "Chooses what to look at and what to try. Never computes a number.", "Groq · Gemini · Claude · Ollama", "ai"),
            ("Tools", "health_check, compare_segments, when_did_it_change, propose_test, request_ship…", "lift.live", ""),
            ("Stats engine", "Sample size, z-test, Welch's t-test, SRM check, Benjamini-Hochberg, verdict order.", "lift.stats", ""),
            ("Data store", "Visits, funnel events, orders and exposures in DuckDB. Validated, parameterised filters.", "lift.data", ""),
            ("Simulator", "Store traffic with segments, weekday cycles, noise, bots, planted problems and true effects.", "lift.sim", "")]
    arch_html = "".join(f'<div class="{c}"><b>{t}</b><span>{d}</span><code>{m}</code></div>' for t, d, m, c in arch)
    body = f"""{page_head(crumbs, "How it works", "The AI plans. Code calculates.",
        "Language models are bad at statistics. So Lift splits the job: the model decides what to investigate and test, and tested code decides what the numbers mean.",
        "Lift is a language model with a small set of tools. Each tool is backed by a DuckDB data store and a deterministic statistics engine, and every launch, stop or ship request is checked against rules in code before it takes effect.")}
<div class="page-sec"><div class="wrap"><h2>The architecture</h2><p>Five layers, and only the first one is AI. The other four are deterministic and covered by the test suite.</p><div class="arch" style="margin-top:24px">{arch_html}</div></div></div>
<div class="page-sec prose"><div class="wrap">
  <h2>The verdict, in order</h2>
  <p>Every experiment decision runs the same four checks. A test that fails one never reaches the next.</p>
  <ol>
    <li><strong>Broken split?</strong> If a 50/50 test didn't get a 50/50 split, something in assignment or tracking is broken and the result can't be trusted (<code>broken_split</code>).</li>
    <li><strong>Too early?</strong> Before the planned sample size, nothing is decided, however good it looks (<code>too_early</code>).</li>
    <li><strong>Guardrails.</strong> A variant that significantly lowers revenue per visitor is rejected even if conversion went up (<code>guardrail_fail</code>).</li>
    <li>Only then <code>winner</code>, <code>loser</code> or <code>no_effect</code>.</li>
  </ol>
  <h2 style="margin-top:48px">Proven by tests</h2>
  <ul>
    <li>Sample sizes match the textbook value (3,841 per arm for 10% → 12%), and simulating thousands of experiments at that size detects the effect 80% of the time, as promised.</li>
    <li>The z-test equals scipy's chi-square test; confidence intervals cover the truth 95% of the time; A/A tests give 5% false positives.</li>
    <li><strong>Peeking</strong> at an A/A test every day and stopping at the first p &lt; 0.05 gives far more than 5% false winners, which is why <code>too_early</code> exists.</li>
    <li><strong>Fishing through 20 segments</strong> finds a fake winner more than half the time; after correction, about 5% of the time.</li>
    <li>Every planted problem shows up in the data only where it was planted, and the hidden truth never appears in the data store.</li>
  </ul>
  <h2 style="margin-top:48px">Memory between weeks</h2>
  <p>Lift doesn't see last week's conversation. Each session starts with a <strong>briefing</strong> (what happened since its last session,
  every running test's verdict, the untested backlog with how long each test would take) and its own <strong>notebook</strong>, capped at
  2,000 characters, which it rewrites each week with <code>update_notebook</code>.</p>
  <h2 style="margin-top:48px">Tickets and engineering</h2>
  <p>Problems in Lift's weekly report become tickets. If a ticket matches a real fault, engineering fixes it two days later and the funnel
  recovers. A false alarm fixes nothing and is counted against Lift. Duplicate reports are recognised and ignored.</p>
</div></div>
<div class="page-sec"><div class="wrap"><h2>Rules enforced in code</h2>{rules_list()}</div></div>"""
    ld = [breadcrumb_ld(crumbs),
          {"@type": "TechArticle", "headline": "How Lift works: the AI plans, code calculates", "url": SITE + "/how-it-works/",
           "description": "Lift's architecture: a language model with tools backed by a DuckDB data store and a deterministic statistics engine, with every decision checked against rules in code.",
           "author": AUTHOR, "datePublished": PUBLISHED, "dateModified": TODAY, "image": SITE + "/og.png", "about": {"@id": SITE + "/#app"},
           "proficiencyLevel": "Intermediate"}]
    return page("/how-it-works/", "How Lift works: the AI plans, code calculates | Lift",
                "Lift's architecture: a language model chooses what to test, while a tested stats engine computes sample sizes, z-tests, SRM checks and guardrails.",
                body, ld, og_type="article")


def docs() -> str:
    crumbs = [("/", "Home"), ("/docs/", "Docs")]
    groups = [
        ("A season (autonomous, scored in money)", [
            ("lift season new scenarios/season-shop.json stores/s1", "Create a 10-week season run by Lift"),
            ("lift season new scenarios/season-shop.json stores/c1 --policy checklist", "The same season run by the no-AI checklist"),
            ("lift season run stores/s1", "Play the remaining weeks; resumes after a rate limit"),
            ("lift season run stores/s1 --approve ask", "Answer every launch and ship request yourself"),
            ("lift season score stores/c1 stores/s1", "Score seasons against the reference policies")]),
        ("A live store, week by week, with approvals", [
            ("lift live new scenarios/live-shop.json stores/shop", "A store at day 14, with history"),
            ("lift live session stores/shop", "Lift's weekly session; it may ask for approvals"),
            ("lift live status stores/shop", "Experiments, verdicts, and what's waiting for you"),
            ("lift live approve stores/shop req-1", "Approve a request (or lift live reject … --why)"),
            ("lift live advance stores/shop --days 7", "A week passes"),
            ("lift live score stores/shop", "The hidden truth, and what shipping earned")]),
        ("Analysis by hand (no AI)", [
            ("lift simulate scenarios/mobile-safari-payment.json", "Generate a store's traffic"),
            ("lift funnel data/mobile-safari-payment.duckdb --from payment --by browser", "A funnel step by segment"),
            ("lift decide data/mobile-safari-payment.duckdb product-photos", "The stats engine's verdict on an experiment"),
            ("lift sample-size --baseline 0.07 --min-effect 0.10 --daily 1500", "Visitors and days a test needs")]),
        ("LiftBench", [
            ("lift bench generate --count 12 --seed 1", "Generate checked stores with planted problems"),
            ("lift bench run --mode agent", "Run the agent (or --mode chat)"),
            ("lift bench report", "Write bench/RESULTS.md")]),
    ]
    cmd_html = ""
    for title, cmds in groups:
        rows = "".join(f"<tr><td><code>{esc(c)}</code></td><td>{esc(d)}</td></tr>" for c, d in cmds)
        cmd_html += f'<h3>{esc(title)}</h3><div class="table-wrap"><table><thead><tr><th scope="col">Command</th><th scope="col">What it does</th></tr></thead><tbody>{rows}</tbody></table></div>'
    providers = [("groq", "GROQ_API_KEY", "Free tier; all published results"), ("gemini", "GEMINI_API_KEY", "Free tier available"),
                 ("openrouter", "OPENROUTER_API_KEY", "Many models behind one key"), ("ollama", "none", "Local models at localhost:11434"),
                 ("anthropic", "ANTHROPIC_API_KEY", "Claude models"), ("openai-compatible", "LLM_API_KEY + LLM_BASE_URL", "Any other compatible endpoint")]
    prov_rows = "".join(f"<tr><td><code>{p}</code></td><td><code>{k}</code></td><td>{d}</td></tr>" for p, k, d in providers)
    steps = [("Clone and install", f"git clone {REPO}\ncd lift-experimentation-agent\npython3 -m venv .venv && source .venv/bin/activate\npip install -e \".[dev]\"\npytest"),
             ("Configure a model", "# .env\nLLM_PROVIDER=groq\nLLM_MODEL=openai/gpt-oss-120b\nGROQ_API_KEY=your-key"),
             ("Run a season", "lift season new scenarios/season-shop.json stores/s1\nlift season run stores/s1\nlift season score stores/s1")]
    steps_html = "".join(f'<li class="card"><h3>{t}</h3><pre class="code">{esc(c)}</pre></li>'
                         for i, (t, c) in enumerate(steps))
    body = f"""{page_head(crumbs, "Docs", "Quickstart",
        "Install Lift, point it at a model, and run a simulated store. Python 3.11 or newer; a free Groq key is enough.",
        "Clone the repository, run <code>pip install -e .</code>, set <code>LLM_PROVIDER</code>, <code>LLM_MODEL</code> and your provider's API key in <code>.env</code>, then run <code>lift season new</code> and <code>lift season run</code>.")}
<div class="page-sec" style="padding-top:12px"><div class="wrap"><ol class="qs">{steps_html}</ol></div></div>
<div class="page-sec prose"><div class="wrap">
  <h2>Models and providers</h2>
  <p>Set <code>LLM_PROVIDER</code> and <code>LLM_MODEL</code>, plus the key for that provider. <code>LLM_MAX_TOKENS</code> sets the reply budget (default 4,096, which fits Groq's free-tier limit of 8,000 tokens per request).</p>
</div><div class="wrap"><div class="table-wrap"><table><thead><tr><th scope="col">LLM_PROVIDER</th><th scope="col">Key</th><th scope="col">Notes</th></tr></thead><tbody>{prov_rows}</tbody></table></div></div></div>
<div class="page-sec prose" id="commands"><div class="wrap"><h2>CLI reference</h2><p>Every command has <code>--help</code>.</p>{cmd_html}</div></div>
<div class="page-sec prose"><div class="wrap"><h2>Example scenarios</h2>
  <p>Scenario files in <code>scenarios/</code> describe a store and its hidden truth: <code>calm-store</code> (nothing wrong),
  <code>mobile-safari-payment</code>, <code>checkout-broke-day-14</code>, <code>broken-tracking</code>, <code>upsell-hurts-revenue</code>,
  <code>live-shop</code> and <code>season-shop</code>.</p></div></div>"""
    ld = [breadcrumb_ld(crumbs),
          {"@type": "TechArticle", "headline": "Lift quickstart and CLI reference", "url": SITE + "/docs/",
           "description": "Install Lift, configure a language model provider and run a simulated store season from the command line.",
           "author": AUTHOR, "datePublished": PUBLISHED, "dateModified": TODAY, "about": {"@id": SITE + "/#app"}},
          {"@type": "HowTo", "name": "Run a Lift season on your machine", "totalTime": "PT10M",
           "step": [{"@type": "HowToStep", "position": i + 1, "name": t, "text": c} for i, (t, c) in enumerate(steps)]}]
    return page("/docs/", "Lift docs: quickstart and CLI reference | Lift",
                "Install Lift with pip, set LLM_PROVIDER and an API key (Groq's free tier works), and run a simulated 10-week store season from the command line.",
                body, ld, og_type="article")


def not_found() -> str:
    body = """<div class="page-head" style="text-align:center;padding:120px 0"><div class="wrap"><span class="eyebrow">404</span>
<h1 style="margin-inline:auto">This page didn't ship</h1><p class="lede" style="margin:18px auto 28px;text-align:center">It may have lost its A/B test. Try one of these instead.</p>
<div class="cta-row"><a class="btn btn-primary" href="/">Home</a><a class="btn btn-ghost" href="/docs/">Docs</a></div></div></div>"""
    return page("/404.html", "Page not found | Lift", "This page doesn't exist.", body, []).replace(
        '<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1">', '<meta name="robots" content="noindex">')


# ---------------------------------------------------------------- machine-readable files

PAGES = [("/", home, "1.0"), ("/how-it-works/", how, "0.8"), ("/benchmark/", benchmark, "0.8"), ("/season/", season, "0.8"), ("/docs/", docs, "0.7")]


def llms_txt() -> str:
    return f"""# {NAME}

> {NAME} is an AI experimentation analyst for online stores. Each week it checks the checkout funnel for problems, runs A/B tests
> with correct statistics, ships only statistically significant winners and reports bugs. A language model decides what to look at
> and what to try; a tested statistics engine computes every number ("the AI plans, code calculates").

Key facts:
- On LiftBench ({A['stores']} simulated stores, model {MODEL}), the Lift agent found {A['found']}/{A['planted']} planted problems with {A['false_alarms']} false alarm and got {A['experiments_correct']}/{A['experiments']} experiment verdicts right. The same model given a CSV export in one chat message found {C['found']}/{C['planted']}, raised {C['false_alarms']} false alarms and got {C['experiments_correct']}/{C['experiments']} verdicts right.
- Season: {season_sentence()}
- Verdict order: broken_split (sample-ratio mismatch), too_early (before the planned sample size), guardrail_fail (revenue per visitor), then winner / loser / no_effect.
- Works with Groq, Gemini, OpenRouter, Ollama, Anthropic Claude, or any OpenAI-compatible endpoint. Python 3.11+, runs locally.
- All results come from simulated stores with a known hidden truth; Lift does not yet connect to real store data.

## Pages
- [Home]({SITE}/): what Lift is, features, results, FAQ
- [How it works]({SITE}/how-it-works/): architecture, verdict order, tests, memory, guardrails
- [LiftBench]({SITE}/benchmark/): agent vs. plain chat, method and results
- [Season results]({SITE}/season/): a 10-week simulated season scored in dollars, week by week
- [Docs]({SITE}/docs/): quickstart, model providers, CLI reference

## Source
- [GitHub repository]({REPO})
- [Benchmark results]({REPO}/blob/main/bench/RESULTS.md)
- [Full text for LLMs]({SITE}/llms-full.txt)
"""


def llms_full() -> str:
    faq = "\n\n".join(f"### {q}\n{plain(a)}" for q, a in faq_items())
    rules = "\n".join(f"- {t}: {plain(d)}" for t, d in RULES)
    ideas = "\n".join(
        f"- {i['title']} ({i['step']} step): revenue per visitor x{i['conversion'] * i['order_value']:.2f}; "
        f"Lift: {(AGENT or {}).get('fate', {}).get(i['id'], 'not tested')}; checklist: {CHECK['fate'].get(i['id'], 'not tested')}"
        for i in DATA["ideas"])
    return f"""{llms_txt()}
## FAQ

{faq}

## Rules enforced in code

{rules}

## Season ideas and what each policy decided

{ideas}

Reference points over the same {DAYS} days: best possible {money(ORACLE_END)}, checklist {money(CHECK['value'])}, ship every idea untested {money(SHIP_ALL_END)}, doing nothing $0 (baseline revenue {money(DATA['baseline_revenue'])}).
{"".join(chr(10) + "Correction: " + c["text"] + chr(10) for c in (AGENT or {}).get("corrections", []))}"""


def sitemap() -> str:
    urls = "".join(f"<url><loc>{SITE}{p}</loc><lastmod>{TODAY}</lastmod><priority>{pr}</priority></url>" for p, _, pr in PAGES)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'


def robots() -> str:
    bots = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot",
            "Google-Extended", "Applebot-Extended", "Bingbot", "Googlebot"]
    named = "\n".join(f"User-agent: {b}" for b in bots)
    return f"# Search engines and AI assistants are welcome.\nUser-agent: *\nAllow: /\n\n{named}\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n"


def manifest() -> str:
    return json.dumps({"name": NAME, "short_name": NAME, "description": TAGLINE, "start_url": "/", "display": "standalone",
                       "background_color": "#fafaf8", "theme_color": "#0b0d12",
                       "icons": [{"src": "/favicon.svg", "sizes": "any", "type": "image/svg+xml"},
                                 {"src": "/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"}]}, indent=1)


# ---------------------------------------------------------------- build

def fingerprint(name: str) -> None:
    src = HERE / "static" / name
    h = hashlib.sha256(src.read_bytes()).hexdigest()[:10]
    stem, ext = name.rsplit(".", 1)
    out = f"/assets/{stem}.{h}.{ext}"
    (DIST / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, DIST / out.lstrip("/"))
    ASSETS[name] = out


def write(rel: str, text: str) -> None:
    p = DIST / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def main() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    for name in ("style.css", "app.js"):
        fingerprint(name)
    for f in ("og.png", "apple-touch-icon.png"):
        if (HERE / "static" / f).exists():
            shutil.copyfile(HERE / "static" / f, DIST / f)
    write("favicon.svg", FAVICON)
    for path, fn, _ in PAGES:
        write(path.strip("/") + "/index.html" if path != "/" else "index.html", fn())
    write("404.html", not_found())
    write("llms.txt", llms_txt())
    write("llms-full.txt", llms_full())
    write("sitemap.xml", sitemap())
    write("robots.txt", robots())
    write("site.webmanifest", manifest())
    n = sum(1 for _ in DIST.rglob("*") if _.is_file())
    print(f"Built {n} files in {DIST} for {SITE}")


if __name__ == "__main__":
    main()

"""Generate self-hosted GitHub stats cards for the profile README.

Writes three SVG files into ../assets:
  stats-overview.svg   - repositories, contributions, streaks
  top-languages.svg    - language share across the user's own public repos
  contributions.svg    - last-year contribution heatmap

Uses only the Python standard library. With GITHUB_TOKEN set (as in the
GitHub Action) contributions come from the GraphQL API; without it, they are
read from the public contribution calendar page.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

USER = os.environ.get("PROFILE_USER", "MElhossary23")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUT = Path(__file__).resolve().parent.parent / "assets"

# Palette: dark navy with blue and gold accents
BG = "#0D1B2A"
PANEL_BORDER = "#1F3352"
TEXT = "#E6EDF7"
MUTED = "#8FA3BF"
GOLD = "#D4A84B"
BLUE = "#4F95E8"
FONT = "'Segoe UI', Ubuntu, 'Helvetica Neue', Arial, sans-serif"

LANG_COLORS = {
    "JavaScript": "#4F95E8",
    "Python": "#D4A84B",
    "HTML": "#7FB2F0",
    "CSS": "#2E5F9E",
    "TypeScript": "#9CC3F5",
    "Dockerfile": "#8FA3BF",
}
FALLBACK_COLORS = ["#B8C7DA", "#5B6F8C", "#A88A4A", "#3A4F6E"]
HEAT = ["#14243A", "#1D3F68", "#2A64A3", "#4F95E8", GOLD]


def fetch(url: str, data: bytes | None = None, accept: str = "application/vnd.github+json") -> bytes:
    headers = {"User-Agent": "profile-stats-generator", "Accept": accept}
    if TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def get_json(url: str):
    return json.loads(fetch(url))


# ---------------------------------------------------------------- data

def load_profile():
    return get_json(f"https://api.github.com/users/{USER}")


def load_repos():
    repos, page = [], 1
    while True:
        batch = get_json(f"https://api.github.com/users/{USER}/repos?per_page=100&page={page}&type=owner")
        repos += batch
        if len(batch) < 100:
            return [r for r in repos if not r["fork"] and r["name"].lower() != USER.lower()]
        page += 1


def load_languages(repos):
    totals: dict[str, int] = {}
    for repo in repos:
        for lang, size in get_json(repo["languages_url"]).items():
            totals[lang] = totals.get(lang, 0) + size
    return dict(sorted(totals.items(), key=lambda kv: kv[1], reverse=True))


def load_calendar() -> list[tuple[dt.date, int]]:
    if TOKEN:
        query = """query($login:String!){user(login:$login){contributionsCollection{
          contributionCalendar{weeks{contributionDays{date contributionCount}}}}}}"""
        body = json.dumps({"query": query, "variables": {"login": USER}}).encode()
        data = json.loads(fetch("https://api.github.com/graphql", data=body))
        weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
        days = [(dt.date.fromisoformat(d["date"]), d["contributionCount"])
                for w in weeks for d in w["contributionDays"]]
    else:
        page = fetch(f"https://github.com/users/{USER}/contributions", accept="text/html").decode("utf-8")
        dates = dict(re.findall(r'data-date="([\d-]+)"\s+id="([^"]+)"', page))
        ids_to_date = {v: k for k, v in dates.items()}
        counts = {}
        for target, label in re.findall(r'<tool-tip[^>]*for="([^"]+)"[^>]*>([^<]*)', page):
            if target in ids_to_date:
                m = re.match(r"\s*(\d+)\s+contribution", label)
                counts[ids_to_date[target]] = int(m.group(1)) if m else 0
        days = [(dt.date.fromisoformat(d), c) for d, c in counts.items()]
    if len(days) < 300:
        raise RuntimeError(f"contribution calendar looks incomplete ({len(days)} days)")
    return sorted(days)


def longest_streak(days):
    longest = run = 0
    for _, count in days:
        run = run + 1 if count else 0
        longest = max(longest, run)
    return longest


# ---------------------------------------------------------------- svg helpers

def esc(text) -> str:
    return html.escape(str(text), quote=True)


def card(width: int, height: int, title: str, body: str, label: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(label)}">
  <title>{esc(label)}</title>
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" fill="{BG}" stroke="{PANEL_BORDER}"/>
  <rect x="24" y="22" width="4" height="18" rx="2" fill="{GOLD}"/>
  <text x="38" y="37" fill="{TEXT}" font-family="{FONT}" font-size="16" font-weight="600">{esc(title)}</text>
{body}
</svg>
"""


def overview_svg(repos_count, total, longest, active_days, since, updated):
    tiles = [
        (repos_count, "Public repositories"),
        (total, "Contributions · last 12 months"),
        (f"{longest} d", "Longest streak"),
        (active_days, "Active days · last 12 months"),
    ]
    body = []
    for i, (value, label) in enumerate(tiles):
        x = 24 + (i % 2) * 218
        y = 62 + (i // 2) * 62
        color = GOLD if i == 1 else BLUE
        body.append(
            f'  <text x="{x}" y="{y + 22}" fill="{color}" font-family="{FONT}" font-size="26" font-weight="700">{esc(value)}</text>\n'
            f'  <text x="{x}" y="{y + 42}" fill="{MUTED}" font-family="{FONT}" font-size="12">{esc(label)}</text>'
        )
    body.append(
        f'  <text x="24" y="206" fill="{MUTED}" font-family="{FONT}" font-size="11" opacity="0.8">'
        f'On GitHub since {esc(since)} · updated {esc(updated)}</text>'
    )
    return card(460, 222, "GitHub Overview", "\n".join(body),
                f"{USER} GitHub overview: {repos_count} public repositories, {total} contributions in the last year")


def languages_svg(langs: dict[str, int], updated):
    total = sum(langs.values()) or 1
    top = list(langs.items())[:6]
    colors = {}
    spare = iter(FALLBACK_COLORS)
    for lang, _ in top:
        colors[lang] = LANG_COLORS.get(lang) or next(spare, MUTED)
    body, x, bar_w = [], 24.0, 412
    body.append(f'  <clipPath id="bar"><rect x="24" y="60" width="{bar_w}" height="10" rx="5"/></clipPath>')
    body.append('  <g clip-path="url(#bar)">')
    for lang, size in top:
        w = bar_w * size / total
        body.append(f'    <rect x="{x:.2f}" y="60" width="{w + 0.5:.2f}" height="10" fill="{colors[lang]}"/>')
        x += w
    body.append(f'    <rect x="{x:.2f}" y="60" width="{max(0, 24 + bar_w - x):.2f}" height="10" fill="{PANEL_BORDER}"/>')
    body.append("  </g>")
    for i, (lang, size) in enumerate(top):
        cx = 24 + (i % 2) * 218
        cy = 102 + (i // 2) * 30
        pct = 100 * size / total
        body.append(
            f'  <circle cx="{cx + 5}" cy="{cy - 4}" r="5" fill="{colors[lang]}"/>\n'
            f'  <text x="{cx + 18}" y="{cy}" fill="{TEXT}" font-family="{FONT}" font-size="13">{esc(lang)}</text>\n'
            f'  <text x="{cx + 190}" y="{cy}" fill="{MUTED}" font-family="{FONT}" font-size="13" text-anchor="end">{pct:.1f}%</text>'
        )
    body.append(
        f'  <text x="24" y="206" fill="{MUTED}" font-family="{FONT}" font-size="11" opacity="0.8">'
        f'By code size across own public repositories · updated {esc(updated)}</text>'
    )
    summary = ", ".join(f"{l} {100 * s / total:.0f}%" for l, s in top)
    return card(460, 222, "Most Used Languages", "\n".join(body), f"Most used languages: {summary}")


def heatmap_svg(days, total):
    cell, gap = 12, 3
    left, top = 40, 66
    start = days[0][0] - dt.timedelta(days=(days[0][0].weekday() + 1) % 7)  # align to Sunday
    nonzero = sorted(c for _, c in days if c)
    def level(c):
        if not c:
            return 0
        if not nonzero:
            return 1
        q = [nonzero[int(len(nonzero) * p)] for p in (0.25, 0.5, 0.85)]
        return 1 + sum(c > t for t in q)
    weeks = ((days[-1][0] - start).days // 7) + 1
    width = left + weeks * (cell + gap) + 24
    height = top + 7 * (cell + gap) + 44
    body = []
    last_month = None
    for date, count in days:
        col = (date - start).days // 7
        row = (date.weekday() + 1) % 7
        x, y = left + col * (cell + gap), top + row * (cell + gap)
        body.append(f'  <rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{HEAT[level(count)]}">'
                    f'<title>{count} on {date.isoformat()}</title></rect>')
        if row == 0 and date.month != last_month and date.day <= 7:
            body.append(f'  <text x="{x}" y="{top - 8}" fill="{MUTED}" font-family="{FONT}" font-size="11">{date.strftime("%b")}</text>')
            last_month = date.month
    for row, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        body.append(f'  <text x="{left - 8}" y="{top + row * (cell + gap) + 10}" fill="{MUTED}" font-family="{FONT}" font-size="10" text-anchor="end">{name}</text>')
    ly = height - 22
    body.append(f'  <text x="{left}" y="{ly + 10}" fill="{MUTED}" font-family="{FONT}" font-size="11">{total} contributions in the last 12 months</text>')
    lx = width - 24 - 5 * (cell + gap) - 70
    body.append(f'  <text x="{lx}" y="{ly + 10}" fill="{MUTED}" font-family="{FONT}" font-size="11">Less</text>')
    for i, color in enumerate(HEAT):
        body.append(f'  <rect x="{lx + 30 + i * (cell + gap)}" y="{ly}" width="{cell}" height="{cell}" rx="2.5" fill="{color}"/>')
    body.append(f'  <text x="{lx + 34 + 5 * (cell + gap)}" y="{ly + 10}" fill="{MUTED}" font-family="{FONT}" font-size="11">More</text>')
    return card(width, height, "Contribution Activity", "\n".join(body),
                f"{USER} contribution heatmap: {total} contributions in the last 12 months")


# ---------------------------------------------------------------- main

def main() -> int:
    profile = load_profile()
    repos = load_repos()
    langs = load_languages(repos)
    days = load_calendar()
    total = sum(c for _, c in days)
    longest = longest_streak(days)
    active = sum(1 for _, c in days if c)
    since = dt.datetime.fromisoformat(profile["created_at"].replace("Z", "+00:00")).strftime("%b %Y")
    updated = dt.date.today().strftime("%d %b %Y")

    OUT.mkdir(exist_ok=True)
    files = {
        "stats-overview.svg": overview_svg(len(repos), total, longest, active, since, updated),
        "top-languages.svg": languages_svg(langs, updated),
        "contributions.svg": heatmap_svg(days, total),
    }
    for name, svg in files.items():
        (OUT / name).write_text(svg, encoding="utf-8", newline="\n")
        print(f"wrote assets/{name}")
    print(f"repos={len(repos)} contributions={total} longest={longest} active={active}")
    print("languages:", {k: v for k, v in list(langs.items())[:6]})
    return 0


if __name__ == "__main__":
    sys.exit(main())

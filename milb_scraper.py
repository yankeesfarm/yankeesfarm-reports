"""
YankeesFarm weekly stat scraper.

Pulls hitting/pitching tables from MiLB.com team stat pages, builds combined
Top 10 leaderboards across a group of teams, and returns report text ready
to email.

NOTE: MiLB.com's table markup can change without notice. This was built by
inspecting real pages on 2026-07-23. If parsing breaks, the most likely
fix is in `clean_name()` or the header-matching in `parse_table()`.
"""

import re
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; YankeesFarmBot/1.0; +https://yankeesfarmreport.com)"
}

# ---------------------------------------------------------------------------
# Team configuration
# ---------------------------------------------------------------------------

ROOKIE_TEAMS = {
    "DSL Bombers": {
        "hitting": "https://www.milb.com/tampa/stats/dsl-nyy-bombers?playerPool=ALL",
        "pitching": "https://www.milb.com/tampa/stats/pitching/dsl-nyy-bombers",
    },
    "DSL Yankees": {
        "hitting": "https://www.milb.com/tampa/stats/dsl-nyy-yankees?playerPool=ALL",
        "pitching": "https://www.milb.com/tampa/stats/pitching/dsl-nyy-yankees",
    },
    "FCL Yankees": {
        "hitting": "https://www.milb.com/tampa/stats/fcl-yankees?playerPool=ALL",
        "pitching": "https://www.milb.com/tampa/stats/pitching/fcl-yankees",
    },
}

AFFILIATE_TEAMS = {
    "Tampa Tarpons": {
        "hitting": "https://www.milb.com/tampa/stats/?playerPool=ALL",
        "pitching": "https://www.milb.com/tampa/stats/pitching",
    },
    "Hudson Valley Renegades": {
        "hitting": "https://www.milb.com/hudson-valley/stats/",
        "pitching": "https://www.milb.com/hudson-valley/stats/pitching",
    },
    "Somerset Patriots": {
        "hitting": "https://www.milb.com/somerset/stats/?playerPool=ALL",
        "pitching": "https://www.milb.com/somerset/stats/pitching",
    },
    "Scranton/Wilkes-Barre RailRiders": {
        "hitting": "https://www.milb.com/scranton-wb/stats/",
        "pitching": "https://www.milb.com/scranton-wb/stats/pitching",
    },
}

# Minimums so tiny-sample-size call-ups don't hijack rate-stat leaderboards.
MIN_AB = 40
MIN_IP = 15.0


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def ip_to_outs(ip_str):
    """Convert MiLB's '.1'/'.2' innings notation (thirds) to a float."""
    ip_str = ip_str.strip()
    if not ip_str:
        return 0.0
    whole, _, frac = ip_str.partition(".")
    whole = int(whole) if whole else 0
    frac = int(frac) if frac else 0
    return whole + frac / 3.0


def clean_name(raw):
    """
    MiLB.com repeats player names in the markup for accessibility
    (visible label + sortable label), which often collapses into
    something like 'CarlosC BelloBello'. This tries to recover a clean
    'First Last'.
    """
    raw = re.sub(r"\s+", " ", raw).strip()
    # Pattern: FirstFirstInitial LastLast  ->  First Last
    m = re.match(r"^([A-Za-z\.'\-]+)[A-Z] ([A-Za-z\.'\-]+)\2$", raw)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    # Fallback: if the string is literally "XY" where the back half repeats,
    # try splitting in half.
    if len(raw) % 2 == 0:
        half = len(raw) // 2
        if raw[:half] == raw[half:]:
            return raw[:half]
    return raw


def parse_table(html):
    """Parse a MiLB.com stats table into a list of row dicts keyed by header."""
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table")
    if table is None:
        return []

    headers = [th.get_text(strip=True) for th in table.find("thead").find_all("th")]
    rows = []
    for tr in table.find("tbody").find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) != len(headers):
            continue
        row = {}
        for header, cell in zip(headers, cells):
            link = cell.find("a")
            if link:
                row[header] = clean_name(link.get_text(strip=True))
            else:
                row[header] = cell.get_text(strip=True)
        rows.append(row)
    return rows


def fetch_rows(url):
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return parse_table(resp.text)


def fetch_all_pages(url, max_pages=5):
    """Follow simple ?page=N pagination if present. MiLB.com's pagination
    may be client-side (JS) in which case this will just return page 1 --
    verify manually for large affiliate rosters."""
    all_rows = []
    seen = set()
    for page in range(1, max_pages + 1):
        page_url = url if page == 1 else f"{url}{'&' if '?' in url else '?'}page={page}"
        rows = fetch_rows(page_url)
        if not rows:
            break
        key = tuple(r.get("PLAYER", "") for r in rows)
        if key in seen:
            break  # pagination isn't real, site returned same data again
        seen.add(key)
        all_rows.extend(rows)
        if len(rows) < 25:  # heuristic: short page likely means last page
            break
    return all_rows


# ---------------------------------------------------------------------------
# Stat compilation
# ---------------------------------------------------------------------------

def to_num(val, default=0.0):
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def collect_hitters(team_urls):
    all_hitters = []
    for team, urls in team_urls.items():
        for row in fetch_all_pages(urls["hitting"]):
            row["_team"] = team
            row["_AB"] = to_num(row.get("AB"))
            all_hitters.append(row)
    return all_hitters


def collect_pitchers(team_urls):
    starters, relievers = [], []
    for team, urls in team_urls.items():
        for row in fetch_all_pages(urls["pitching"]):
            row["_team"] = team
            row["_IP"] = ip_to_outs(row.get("IP", "0"))
            gs = int(to_num(row.get("GS")))
            (starters if gs >= 1 else relievers).append(row)
    return starters, relievers


def top10(rows, key, reverse=True, min_field=None, min_value=None, fmt="{:.0f}"):
    pool = rows
    if min_field is not None:
        pool = [r for r in rows if to_num(r.get(min_field)) >= min_value]
    pool = sorted(pool, key=lambda r: to_num(r.get(key)), reverse=reverse)
    return [(clean_name(r.get("PLAYER", "Unknown")), to_num(r.get(key))) for r in pool[:10]]


def top10_rate9(rows, numerator_key, min_field, min_value, best_low=False):
    """Top 10 for a per-9 rate stat we compute ourselves (K/9, BB/9)."""
    pool = [r for r in rows if r.get("_IP", 0) >= min_value]
    scored = []
    for r in pool:
        ip = r.get("_IP", 0)
        if ip <= 0:
            continue
        rate = to_num(r.get(numerator_key)) * 9 / ip
        scored.append((clean_name(r.get("PLAYER", "Unknown")), rate))
    scored.sort(key=lambda x: x[1], reverse=not best_low)
    return scored[:10]


def format_list(pairs, decimals=0):
    lines = []
    for name, val in pairs:
        if decimals == 3:
            lines.append(f"{name} - {val:.3f}".replace("0.", "."))
        elif decimals == 2:
            lines.append(f"{name} - {val:.2f}")
        else:
            lines.append(f"{name} - {val:g}")
    return "\n".join(lines)


def build_report(team_urls, title):
    hitters = collect_hitters(team_urls)
    starters, relievers = collect_pitchers(team_urls)

    sections = [f"# {title}", ""]

    hit_categories = [
        ("Hits", "H", None, 0, 0),
        ("Doubles", "2B", None, 0, 0),
        ("Triples", "3B", None, 0, 0),
        ("Home Runs", "HR", None, 0, 0),
        ("RBI", "RBI", None, 0, 0),
        ("Stolen Bases", "SB", None, 0, 0),
        ("Batting Average", "AVG", "_AB", MIN_AB, 3),
        ("On-Base Percentage", "OBP", "_AB", MIN_AB, 3),
        ("OPS", "OPS", "_AB", MIN_AB, 3),
    ]
    sections.append("## HITTERS\n")
    for label, field, min_field, min_val, decimals in hit_categories:
        pairs = top10(hitters, field, min_field=min_field, min_value=min_val)
        sections.append(f"### {label}")
        sections.append(format_list(pairs, decimals=decimals))
        sections.append("")
    sections.append("### wRC+\nNot available (not published by MiLB.com; FanGraphs requires JS rendering).\n")

    for group_name, group_rows in (("STARTING PITCHERS (GS >= 1)", starters),
                                    ("RELIEF PITCHERS (GS = 0)", relievers)):
        sections.append(f"## {group_name}\n")
        sections.append("### ERA")
        sections.append(format_list(
            top10(group_rows, "ERA", reverse=False, min_field="_IP", min_value=MIN_IP), decimals=2))
        sections.append("")
        sections.append("### WHIP")
        sections.append(format_list(
            top10(group_rows, "WHIP", reverse=False, min_field="_IP", min_value=MIN_IP), decimals=2))
        sections.append("")
        sections.append("### Innings Pitched")
        sections.append(format_list(
            [(n, v) for n, v in top10(group_rows, "_IP")]))
        sections.append("")
        sections.append("### Strikeouts")
        sections.append(format_list(top10(group_rows, "SO")))
        sections.append("")
        sections.append("### Walks (fewest, min IP)")
        sections.append(format_list(
            top10(group_rows, "BB", reverse=False, min_field="_IP", min_value=MIN_IP)))
        sections.append("")
        sections.append("### K/9")
        sections.append(format_list(top10_rate9(group_rows, "SO", "_IP", MIN_IP), decimals=2))
        sections.append("")
        sections.append("### BB/9 (best control)")
        sections.append(format_list(top10_rate9(group_rows, "BB", "_IP", MIN_IP, best_low=True), decimals=2))
        sections.append("")
        sections.append("### Opponent Batting Average")
        sections.append(format_list(
            top10(group_rows, "AVG", reverse=False, min_field="_IP", min_value=MIN_IP), decimals=3))
        sections.append("")

    return "\n".join(sections)


if __name__ == "__main__":
    print(build_report(ROOKIE_TEAMS, "YankeesFarm Rookie Report")[:2000])

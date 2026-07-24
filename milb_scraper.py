"""
YankeesFarm weekly stat scraper (v2).

MiLB.com's stat tables are filled in by JavaScript after the page loads --
a plain HTTP request (like Python's `requests` library) only gets an empty
shell with no rows. This version uses Playwright, which drives a real
headless Chromium browser, waits for the table to actually render, then
reads the finished page.

NOTE: I built this by inspecting real pages once; I could not run this
exact script against milb.com from my own environment before handing it
to you. Run `python run_reports.py` locally and check the output files
before trusting the Monday automation.
"""

import re
import time

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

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

MIN_AB = 40
MIN_IP = 15.0


# ---------------------------------------------------------------------------
# Browser-driven fetching
# ---------------------------------------------------------------------------

def render_page_html(page, url):
    """Load a URL in the headless browser and wait for the stats table
    to actually populate before grabbing the HTML.

    We wait for "domcontentloaded" rather than "networkidle" -- MiLB.com
    keeps background requests (ads/analytics) running indefinitely, so
    networkidle can time out even once the table itself is fully loaded.
    Instead we wait for the actual table rows to show up, which is the
    thing we really care about.
    """
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_selector("table tbody tr", timeout=30000)
    except Exception:
        # Table never showed up -- return whatever we have so the caller
        # can log an empty result rather than crash the whole run.
        return page.content()
    # Give any late-arriving rows a moment to settle.
    time.sleep(1.5)
    return page.content()


def click_through_pagination(page, max_pages=8):
    """MiLB.com paginates long rosters with a clickable 'Next' control
    rather than a URL parameter. Collect HTML from each page."""
    htmls = [page.content()]
    for _ in range(max_pages - 1):
        next_button = page.locator(
            'button[aria-label*="Next" i], a[aria-label*="Next" i], button:has-text(">")'
        ).first
        if next_button.count() == 0:
            break
        try:
            if next_button.is_disabled():
                break
            next_button.click()
            page.wait_for_timeout(1500)
            htmls.append(page.content())
        except Exception:
            break
    return htmls


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def ip_to_outs(ip_str):
    ip_str = (ip_str or "").strip()
    if not ip_str:
        return 0.0
    whole, _, frac = ip_str.partition(".")
    whole = int(whole) if whole else 0
    frac = int(frac) if frac else 0
    return whole + frac / 3.0


NAME_PATTERN = re.compile(r"^([A-Za-z.'\-]+)[A-Z]\s+([A-Za-z.'\-]+)\2$")


def clean_name(raw):
    """
    MiLB.com repeats player names in the markup for accessibility
    (e.g. 'CarlosC BelloBello' really means 'Carlos Bello'). Recover the
    clean version; if the pattern doesn't match, return the raw text
    rather than dropping it, so at least something shows up.
    """
    raw = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", raw)  # strip invisible chars
    raw = re.sub(r"\s+", " ", raw).strip()
    m = NAME_PATTERN.match(raw)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return raw


def parse_table_html(html):
    """Parse a rendered MiLB.com stats table into a list of row dicts."""
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table")
    if table is None or table.find("thead") is None or table.find("tbody") is None:
        return []

    raw_headers = [th.get_text(" ", strip=True) for th in table.find("thead").find_all("th")]
    # Header cells often duplicate their own label (mobile + desktop
    # versions), e.g. "AB AB" or "PLAYER PLAYER" -- collapse that.
    headers = []
    for h in raw_headers:
        parts = h.split()
        if len(parts) == 2 and parts[0] == parts[1]:
            headers.append(parts[0])
        else:
            headers.append(h)

    rows = []
    for tr in table.find("tbody").find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) != len(headers):
            continue
        row = {}
        for header, cell in zip(headers, cells):
            player_link = cell.find("a", href=re.compile(r"/player/"))
            if player_link:
                row[header] = clean_name(player_link.get_text(" ", strip=True))
            else:
                row[header] = cell.get_text(strip=True)
        rows.append(row)
    return rows


def fetch_all_rows(page, url):
    render_page_html(page, url)  # initial load + wait for table
    htmls = click_through_pagination(page)
    all_rows = []
    seen_signatures = set()
    for html in htmls:
        rows = parse_table_html(html)
        sig = tuple(r.get("PLAYER", "") for r in rows)
        if sig in seen_signatures:
            continue
        seen_signatures.add(sig)
        all_rows.extend(rows)
    return all_rows


# ---------------------------------------------------------------------------
# Stat compilation
# ---------------------------------------------------------------------------

def to_num(val, default=0.0):
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def collect_hitters(team_urls, page):
    all_hitters = []
    for team, urls in team_urls.items():
        for row in fetch_all_rows(page, urls["hitting"]):
            row["_team"] = team
            row["_AB"] = to_num(row.get("AB"))
            all_hitters.append(row)
    return all_hitters


def collect_pitchers(team_urls, page):
    starters, relievers = [], []
    for team, urls in team_urls.items():
        for row in fetch_all_rows(page, urls["pitching"]):
            row["_team"] = team
            row["_IP"] = ip_to_outs(row.get("IP", "0"))
            gs = int(to_num(row.get("GS")))
            (starters if gs >= 1 else relievers).append(row)
    return starters, relievers


def top10(rows, key, reverse=True, min_field=None, min_value=None):
    pool = rows
    if min_field is not None:
        pool = [r for r in rows if to_num(r.get(min_field)) >= min_value]
    pool = sorted(pool, key=lambda r: to_num(r.get(key)), reverse=reverse)
    return [(clean_name(r.get("PLAYER", "Unknown")), to_num(r.get(key))) for r in pool[:10]]


def top10_rate9(rows, numerator_key, min_field, min_value, best_low=False):
    pool = [r for r in rows if r.get(min_field, 0) >= min_value]
    scored = []
    for r in pool:
        ip = r.get(min_field, 0)
        if ip <= 0:
            continue
        rate = to_num(r.get(numerator_key)) * 9 / ip
        scored.append((clean_name(r.get("PLAYER", "Unknown")), rate))
    scored.sort(key=lambda x: x[1], reverse=not best_low)
    return scored[:10]


def format_list(pairs, decimals=0):
    if not pairs:
        return "(no qualifying players found)"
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
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(user_agent=HEADERS["User-Agent"])

        hitters = collect_hitters(team_urls, page)
        starters, relievers = collect_pitchers(team_urls, page)

        browser.close()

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
        sections.append(format_list(top10(group_rows, "_IP")))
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

# YankeesFarm Weekly Stat Reports

Automatically scrapes MiLB.com stat pages every Monday and emails you two
reports: one for the Rookie level (DSL Bombers, DSL Yankees, FCL Yankees)
and one for the four full-season affiliates (Tarpons, Renegades, Patriots,
RailRiders).

## ⚠️ Test locally before trusting the automation

MiLB.com's page structure can shift, and I built the parser by inspecting
real pages once — I did not have the ability to run this scraper live
against milb.com from my own environment. Before turning on the scheduled
job:

```bash
pip install -r requirements.txt
python run_reports.py
```

This writes `reports/rookie_report.md` and `reports/affiliate_report.md`.
Open both and sanity-check them against the live site — especially:

- **Player names.** The name-cleaning regex in `clean_name()` assumes MiLB's
  markup repeats "FirstF LastLast"-style. If names look garbled, that's the
  first thing to fix.
- **Full-season affiliate rosters** (Tarpons/Renegades/Patriots/RailRiders)
  are much bigger than Rookie rosters and MiLB.com paginates long tables.
  The scraper tries `?page=2`, `?page=3`, etc., but if MiLB's pagination is
  JavaScript-driven rather than a URL parameter, you'll only get page 1.
  Compare row counts in the report against the live site's player count.

## One-time setup

1. **Create a repo** (e.g. `yankeesfarm-reports`) and push these files:
   - `milb_scraper.py`
   - `run_reports.py`
   - `requirements.txt`
   - `.github/workflows/weekly-report.yml`

2. **Create a Gmail App Password** (Google Account → Security → 2-Step
   Verification → App Passwords). Regular Gmail passwords won't work with
   SMTP.

3. **Add repo secrets** (Settings → Secrets and variables → Actions):
   - `EMAIL_ADDRESS` — the Gmail address sending the report
   - `EMAIL_PASSWORD` — the App Password from step 2
   - `EMAIL_TO` — where you want the reports delivered (can be the same
     address, or your newsletter inbox)

4. **Enable Actions** on the repo if it's not on by default (Settings →
   Actions → General → Allow all actions).

5. Trigger it once manually to confirm it works: go to the **Actions** tab →
   "YankeesFarm Weekly Report" → **Run workflow**. Check your inbox.

## Adjusting the schedule

The cron `0 12 * * 1` runs Monday at 12:00 UTC, which is 8:00 AM Eastern
during Daylight Time (spring–fall) and 7:00 AM Eastern during Standard Time
(winter). If you want a fixed Eastern hour year-round, you'd need two cron
lines with date-range logic, or just accept the one-hour seasonal drift —
most people do.

## Changing thresholds or categories

Both live at the top of `milb_scraper.py`:
- `MIN_AB = 40` — minimum at-bats to qualify for AVG/OBP/OPS leaderboards
- `MIN_IP = 15.0` — minimum innings to qualify for ERA/WHIP/K-9/BB-9/AVG
  leaderboards

Categories themselves are defined in `hit_categories` inside `build_report()`
plus the pitching section further down — add/remove tuples there to change
what shows up.

## Known gap: wRC+

Not available. MiLB.com doesn't publish it, and FanGraphs (which does)
renders stats via JavaScript that a simple scraper can't read. If you want
this badly enough, the real fix would be a headless-browser scraper
(e.g. Playwright) against FanGraphs, which is a bigger lift than this
project — happy to help build that separately if it's worth it to you.

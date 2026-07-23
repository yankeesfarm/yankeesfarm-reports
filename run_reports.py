"""
Generates the two weekly reports and writes them to ./reports/
Run manually first with: python run_reports.py
"""
import datetime
import os

from milb_scraper import ROOKIE_TEAMS, AFFILIATE_TEAMS, build_report

OUT_DIR = "reports"


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    date_str = datetime.date.today().isoformat()

    rookie_report = build_report(ROOKIE_TEAMS, f"YankeesFarm Rookie Report — {date_str}")
    affiliate_report = build_report(AFFILIATE_TEAMS, f"YankeesFarm Affiliate Report — {date_str}")

    rookie_path = os.path.join(OUT_DIR, "rookie_report.md")
    affiliate_path = os.path.join(OUT_DIR, "affiliate_report.md")

    with open(rookie_path, "w") as f:
        f.write(rookie_report)
    with open(affiliate_path, "w") as f:
        f.write(affiliate_report)

    print(f"Wrote {rookie_path} and {affiliate_path}")


if __name__ == "__main__":
    main()

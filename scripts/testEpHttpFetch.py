#!/usr/bin/env python3
"""One-shot diagnostic; no production writes, no challenge retries."""
import argparse
import runpy
from pathlib import Path

URL = 'https://www.eliteprospects.com/team/12/frolunda-hc/2026-2027'

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--parser', type=Path, default=Path('scripts/getTeamRosters.py'))
    p.add_argument('--offline', type=Path)
    args = p.parse_args()
    parse = runpy.run_path(str(args.parser))['parse_roster_from_html']
    if args.offline:
        html = args.offline.read_text(encoding='utf-8')
    else:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=False)
            try:
                page = browser.new_page()
                response = page.goto(URL, wait_until='domcontentloaded', timeout=60000)
                if response is None:
                    print('No HTTP response'); return 1
                status = response.status
                challenge = response.headers.get('cf-mitigated', '')
                print(f'HTTP status: {status}\nFinal URL: {page.url}\ncf-mitigated: {challenge or "absent"}')
                if status != 200 or challenge.lower() == 'challenge':
                    print('Access unsuccessful; stopping without retry.'); return 1
                print(f'Title: {page.title()}')
                page.locator('table [data-stat="player"] a[href*="/player/"]').first.wait_for(timeout=15000)
                html = page.content()
            finally:
                browser.close()
    print(f'HTML bytes: {len(html.encode("utf-8"))}')
    rows = parse(html, '2026-2027', True)
    print(f'Parsed players: {len(rows)}')
    if not rows:
        return 2
    print('PASS: nonempty roster (compare count with current roster).')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())

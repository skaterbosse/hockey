#!/usr/bin/env bash
# Local refresh: getGames (Deep today / Shallow other dates) -> getClubs -> season catalogue -> publishable source CSVs.
# No Git operations, no Pages deployment, no external trigger.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON="${PYTHON:-python3}"
export TZ=Europe/Stockholm

RAW_FILE=""
if [[ "${1:-}" == "--raw-file" ]]; then
  [[ $# -eq 2 ]] || { echo "Usage: $0 --raw-file <headerless getGames CSV>" >&2; exit 2; }
  RAW_FILE="$2"
  [[ -f "$RAW_FILE" ]] || { echo "Missing raw file: $RAW_FILE" >&2; exit 2; }
elif [[ $# -eq 0 ]]; then
  read -r START END <<< "$("$PYTHON" - <<'PY'
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
today=datetime.now(ZoneInfo("Europe/Stockholm")).date()
print(today-timedelta(days=3), today+timedelta(days=8))
PY
)"
elif [[ $# -eq 2 ]]; then
  START="$1"
  END="$2"
  "$PYTHON" - "$START" "$END" <<'PY'
import sys
from datetime import date
start,end=map(date.fromisoformat,sys.argv[1:])
assert start<=end and (end-start).days<=365, "Invalid date interval"
PY
else
  echo "Usage: $0 [YYYY-MM-DD YYYY-MM-DD] | --raw-file <file>" >&2
  exit 2
fi

STAGE="$(mktemp -d "$ROOT/.localsport-hockey.XXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT
[[ -s data/HockeySeriesCatalog.csv ]] || { echo "Missing season catalogue: data/HockeySeriesCatalog.csv" >&2; exit 1; }

if [[ -n "$RAW_FILE" ]]; then
  cp "$RAW_FILE" "$STAGE/raw.csv"
else
  DEEP_ORDER="${LOCALSPORT_DEEP_ORDER:-dynamic}"
  DEEP_DATE="${LOCALSPORT_DEEP_DATE:-today}"
  FETCH_ARGS=(-sd "$START" -ed "$END" -ah null
    --deep-order "$DEEP_ORDER" --series-catalog data/HockeySeriesCatalog.csv)
  if [[ "$DEEP_DATE" != "all" ]]; then
    FETCH_ARGS+=(--deep-date "$DEEP_DATE")
  fi
  echo "Hockey (deep $DEEP_DATE, $DEEP_ORDER): $START – $END"
  "$PYTHON" scripts/getGames.py "${FETCH_ARGS[@]}" \
    -f "$STAGE/raw.csv" 2>&1 | tee "$STAGE/fetch.log"
  # getGames can skip isolated failed dates and still exit zero.
  # Do not replace current data from such an incomplete fetch.
  if grep -Eq 'Permanent fetch-fel|ERROR fetching|konsekutiva fetch-fel|Oväntat fel' "$STAGE/fetch.log"; then
    echo "Fetch errors: existing data and catalogue retained." >&2
    exit 1
  fi
fi
[[ -s "$STAGE/raw.csv" ]] || { echo "No fetched match rows: existing data retained." >&2; exit 1; }

"$PYTHON" scripts/getClubs.py \
  -gf "$STAGE/raw.csv" \
  -cf scripts/Clubs.txt \
  -af scripts/Arenas.csv \
  -scf scripts/Combined_clubs_teams.txt \
  -ogf "$STAGE/hockey_games.csv" -nw

# Check that enrichment did not lose rows and that all dates are valid.
"$PYTHON" - "$STAGE/raw.csv" "$STAGE/hockey_games.csv" <<'PY'
import csv,sys
from datetime import date
with open(sys.argv[1],encoding="utf-8-sig",newline="") as f:
    raw=list(csv.reader(f,delimiter=";"))
with open(sys.argv[2],encoding="utf-8-sig",newline="") as f:
    rows=list(csv.DictReader(f,delimiter=";"))
if not raw or len(raw)!=len(rows) or any(len(r)!=13 for r in raw):
    raise SystemExit("Invalid raw / enriched row count; keeping current data")
if any(not date.fromisoformat(r["date"]) for r in rows):
    raise SystemExit("Invalid match date")
print(f"Verified match rows: {len(rows)}")
PY

cp -p data/HockeySeriesCatalog.csv "$STAGE/HockeySeriesCatalog.csv"
"$PYTHON" scripts/updateHockeySeriesCatalog.py \
  --games "$STAGE/hockey_games.csv" \
  --clubs scripts/Clubs.txt \
  --catalog "$STAGE/HockeySeriesCatalog.csv"

# Catalogue first: the subsequent match snapshot will already have all series.
# Both source files were prepared and validated before replacement.
if ! cmp -s "$STAGE/HockeySeriesCatalog.csv" data/HockeySeriesCatalog.csv; then
  mv "$STAGE/HockeySeriesCatalog.csv" data/HockeySeriesCatalog.csv
fi
if ! cmp -s "$STAGE/hockey_games.csv" data/hockey_games.csv; then
  mv "$STAGE/hockey_games.csv" data/hockey_games.csv
fi
echo "Ready: data/hockey_games.csv and data/HockeySeriesCatalog.csv"
echo "Build locally with: bash scripts/build_site.sh"

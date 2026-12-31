#!/usr/bin/env bash
set -euo pipefail

# Build the complete LocalSport GitHub Pages artifact.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
SITE="$ROOT/_site"

required=(
  LocalSports.html
  SeriesAndTeams.html
  StatsByDate.html
  data/football_games.csv
  data/FootballClustersEnhanced.csv
  data/FootballSeriesRanking.csv
  data/hockey_games.csv
  data/HockeySeriesCatalog.csv
  data/ArenaClubCatalog.json
  scripts/Arenas.csv
  scripts/Clubs.txt
)
for file in "${required[@]}"; do
  if [[ ! -s "$file" ]]; then
    echo "ERROR: Missing or empty required file: $file" >&2
    exit 1
  fi
done

# Stage the build separately so a failed copy does not destroy an existing site.
STAGE="$(mktemp -d "$ROOT/.site-build.XXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT

copy_file() {
  local file="$1"
  if [[ -f "$file" ]]; then
    mkdir -p "$STAGE/$(dirname "$file")"
    cp "$file" "$STAGE/$file"
    echo "Included: $file"
  else
    echo "WARNING: Optional file missing: $file"
  fi
}

copy_dir() {
  local folder="$1"
  if [[ -d "$folder" ]]; then
    mkdir -p "$STAGE/$folder"
    cp -R "$folder/." "$STAGE/$folder/"
    echo "Included: $folder/"
  else
    echo "WARNING: Optional directory missing: $folder"
  fi
}

for file in "${required[@]}"; do copy_file "$file"; done
for file in index.html highlights.html; do
  copy_file "$file"
done
for folder in icons logos; do copy_dir "$folder"; done

# Resolve registered hockey club names to actual published image paths.
python3 "$ROOT/scripts/build_hockey_logo_index.py" \
  --clubs "$STAGE/scripts/Clubs.txt" \
  --logos "$STAGE/logos" \
  --logo-map "$ROOT/data/Clubs_Organisatons_logos__ClubOrgName_LogoFileName.txt" \
  --output "$STAGE/data/hockey_club_logos.json"
echo "Generated: data/hockey_club_logos.json"

for folder in games playerstats players ep raw/games recaps; do
  copy_dir "statsByDate/data/$folder"
done
copy_file statsByDate/data/updateSchedule.json
copy_file highlights/NHL_Teams.txt
copy_file highlights/AHL_Teams.txt

# Local backup/cache files are not part of the public artifact.
find "$STAGE" -type d \( -name .ep_backups -o -name __pycache__ \) -prune -exec rm -rf {} +
find "$STAGE" -type f -name .DS_Store -delete

for file in "${required[@]}"; do
  cmp -s "$file" "$STAGE/$file" || { echo "ERROR: Verification failed: $file" >&2; exit 1; }
done

# Replace only the generated output directory, never source files.
if [[ -L "$SITE" || ( -e "$SITE" && ! -d "$SITE" ) ]]; then
  echo "ERROR: Unexpected output path: $SITE" >&2
  exit 1
fi
rm -rf -- "$SITE"
mv "$STAGE" "$SITE"
trap - EXIT
printf '\nBuild complete: %s\n' "$SITE"
printf 'Files: '
find "$SITE" -type f | wc -l
du -sh "$SITE"

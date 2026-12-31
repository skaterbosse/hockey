#!/usr/bin/env python3
"""Build a seasonal arena/club association register, or only fill missing links.
No network access. Counts are scheduled home match rows, deduplicated.
"""
import argparse
import csv
import functools
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
import tempfile

import getClubs
from updateHockeySeriesCatalog import representative

ROOT = Path(__file__).resolve().parent.parent
RAW = "date time series_name link_to_series admin_host home_team away_team result result_link arena status iteration_fetched iterations_total".split()
FUTSAL = re.compile(r"futsal|\b[SR]FL\b", re.I)
LOGO = re.compile(r"https://staticcdn\.svenskfotboll\.se/img/teamssm/(\d+)\.png")
# Evidence from the 2026 archive: the raw pitch was mistakenly listed as an
# alias under Härlanda Park, but the actual Härryda cluster is registered.
# Kept separate from match/venue files; remove if confirmed incorrect.
FOOTBALL_VENUE_OVERRIDES = {"Härryda 2 Konstgräs": "Härryda"}

# Display-only replacements for the two major Stockholm arenas. Stable
# registry keys distinguish the arena from others with similar names.
HOCKEY_MAP_DISPLAY_OVERRIDES = {
    "hockey:arena:111": ("Djurgårdens IF", "AIK"),
    "hockey:arena:175": ("Djurgårdens IF", "AIK"),
}
# Pin the named club first, while keeping all ordinary associations.
HOCKEY_MAP_DISPLAY_PRIORITIES = {
    "hockey:cluster:46": ("Frölunda HC",),
    "hockey:cluster:54": ("Frölunda HC",),
}



def read_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f, delimiter=";")


def hockey_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, delimiter=";")
        first = next(rows, None)
        if not first:
            return
        if first[0] == "date":
            header = first
        else:
            header = RAW
            if len(first) != len(header):
                raise ValueError(f"{path}: unexpected hockey format")
            yield dict(zip(header, first))
        for row in rows:
            if len(row) != len(header):
                raise ValueError(f"{path}: unexpected hockey row length")
            yield dict(zip(header, row))


def coordinates(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
        return -90 <= lat <= 90 and -180 <= lon <= 180 and (lat != 0 or lon != 0)
    except (ValueError, TypeError):
        return False


def hockey_data(arenas_path, clubs_path, combined_path, paths):
    arenas = getClubs.read_csv(arenas_path, normalize_headers=True)
    clubs = getClubs.read_csv(clubs_path, normalize_headers=True)
    combined = getClubs.read_csv(combined_path, normalize_headers=True)
    primary, alt = getClubs.build_arena_indexes(arenas)
    registry, by_id = {}, {}
    for r in arenas:
        if not r["arena_nbr"] or not coordinates(r["lat"], r["long"]):
            continue
        if r.get("country", "").strip().casefold() != "sverige" or r.get("active", "").upper().startswith("NOK"):
            continue
        key = "hockey:cluster:" + r["cluster_nbr"] if r["cluster_nbr"] else "hockey:arena:" + r["arena_nbr"]
        by_id[r["arena_nbr"]] = key
        registry.setdefault(key, r["arenacluster"] or r["preferedname"] or r["arena"])
    names = {r["club_org"]: r["club_org"] for r in clubs
             if re.match(r"^(Syd|Ost|Vast|Norr)_", r.get("home_arena_list", ""))
             and representative(r["club_org"]) is None}

    @functools.lru_cache(None)
    def home_clubs(team):
        return [c.strip() for c in getClubs.find_club(team, clubs, combined, no_warning=True).split(",")
                if c.strip() in names]

    @functools.lru_cache(None)
    def arena_id(arena):
        return getClubs.match_arena(arena, primary, alt)[0]

    counts, seen, direct = defaultdict(Counter), set(), set()
    for path in paths:
        for r in hockey_rows(path):
            if not r.get("date") or not r.get("home_team"):
                continue
            # Same match may appear in multiple overlapping snapshots.
            key = tuple(r.get(k, "") for k in ("date", "time", "series_name", "link_to_series", "home_team", "away_team", "arena"))
            m = re.search(r"/Game/(?:Events|LineUps)/(\d+)", r.get("result_link", ""))
            gid = m.group(1) if m else ""
            if key in seen or (gid and gid in direct):
                continue
            seen.add(key)
            if gid:
                direct.add(gid)
            ak = by_id.get(arena_id(r.get("arena", "")))
            if ak:
                for club in set(home_clubs(r["home_team"])):
                    counts[club][ak] += 1
    return registry, names, counts, {}, []


def football_data(clusters_path, paths):
    registry, aliases, home_registry = {}, defaultdict(set), defaultdict(set)
    locations, by_name = {}, defaultdict(set)
    district_ids = set()
    for r in read_rows(clusters_path):
        name = r["ArenaKluster"].strip()
        c = r["Koordinater"].split(",")
        if not name or len(c) != 2 or not coordinates(*c):
            continue
        lat, lon = map(float,c)
        area = ",".join(sorted(set(re.findall(r"\d+",r["AssId"])),key=int)) or "?"
        key = f"football:{area}:{name}@{lat:.6f},{lon:.6f}"
        registry.setdefault(key, name)
        locations[key] = (lat,lon)
        by_name[name].add(key)
        district_ids.update(re.findall(r"\b[1-9]\d*\b", r["AssId"]))
        for alias in [name, *r.get("Planer", "").split("|")]:
            if alias.strip():
                aliases[alias.strip().casefold()].add(key)
        for home in r.get("Hemmalag", "").split("|"):
            name = re.sub(r"^\d+,\s*", "", home.strip())
            if name:
                home_registry[key].add(name.casefold())
    registered_names = set().union(*home_registry.values()) if home_registry else set()
    counts, labels, name_ids = defaultdict(Counter), defaultdict(Counter), defaultdict(set)
    seen, changes = set(), Counter()
    def nearest(keys, r):
        if len(keys) == 1:
            return next(iter(keys))
        if not keys or not coordinates(r.get("LS_Lat"),r.get("LS_Long")):
            return None
        lat,lon = float(r["LS_Lat"]),float(r["LS_Long"])
        def distance(k):
            a,b = locations[k]
            return (a-lat)**2 + ((b-lon)*0.55)**2
        ordered = sorted(keys,key=lambda k: (distance(k),k))
        # Never choose between distant namesakes based on the name alone.
        return ordered[0] if distance(ordered[0]) <= 0.0004 and distance(ordered[0]) < distance(ordered[1]) else None
    for path in paths:
        for r in read_rows(path):
            key = r["MatchId"] or tuple(r[k] for k in ("Datum", "Klockslag", "SerieId", "HemmalagNamn", "BortalagNamn", "ArenaNamn"))
            if key in seen or FUTSAL.search(r["SerieNamn"]):
                continue
            seen.add(key)
            for side in ("Hemmalag", "Bortalag"):
                m = LOGO.fullmatch(r[side+"LogoUrl"].strip())
                name = r[side+"Namn"].strip()
                assoc = r[side+"AssId"]
                # A club outside monitored districts can be used when the
                # Swedish venue register explicitly names it as home club.
                domestic = assoc in district_ids | {"1"} or (
                    side == "Bortalag" and bool(re.fullmatch(r"[1-9]\d*", assoc))
                    and name.casefold() in registered_names)
                if not m or not name or not domestic:
                    continue
                club = m.group(1)
                labels[club][name] += 1
                name_ids[name.casefold()].add(club)
                if side != "Hemmalag":
                    continue
                # Only use uniquely registered exact pitch names or the
                # existing safe match mapping; never use guessed N mappings.
                venue = r["ArenaNamn"].strip()
                original = r["ArenaKluster"].strip()
                ak = nearest(by_name.get(original,set()),r)
                exact = aliases.get(venue.casefold(), set())
                override = FOOTBALL_VENUE_OVERRIDES.get(venue)
                target = nearest(by_name.get(override,set()),r) if override else nearest(exact,r)
                if target:
                    if ak != target:
                        changes[(venue, ak or original, target)] += 1
                    ak = target
                elif r["SäkerMapping"].strip().upper() != "Y":
                    continue
                if ak in registry:
                    counts[club][ak] += 1

    # Display an observed name, preferring a shorter observed club name that
    # covers many team variants. Never merge differing logo IDs by name.
    def name_for(club):
        c = labels[club]
        return min(c, key=lambda n: (
            -sum(v for k,v in c.items() if k.casefold() == n.casefold() or k.casefold().startswith(n.casefold()+" ")),
            -c[n], len(n), n.casefold(), n))
    fallback = {}
    for key, names in home_registry.items():
        candidates = set()
        for name in names:
            ids = name_ids[name]
            if len(ids) == 1:
                candidates.update(ids)
        if candidates:
            fallback[key] = sorted(candidates, key=lambda x: (-counts.get(x, {}).get(key, 0), -sum(labels[x].values()), x))
    identities = set(counts) | {c for cc in fallback.values() for c in cc}
    names = {c: name_for(c) for c in identities}
    review = [("football", "arena_alias", venue, f"{old} -> {new}; {n} matchrader")
              for (venue,old,new),n in sorted(changes.items())]
    return registry, names, counts, fallback, review


def allocate(sport, registry, names, counts, fallback, previous=None):
    """Preserve old links on fill; new clubs get best home and gaps get one
    club with the most home matches there, then explicit registry evidence."""
    result = {}
    prior = previous or {}
    for key, items in prior.items():
        if key in registry:
            result[key] = list(items)
    def add(key, club, kind):
        items = result.setdefault(key, [])
        if any(c["id"] == club for c in items):
            return
        row = {"id": club, "name": names[club],
               "homeMatches": counts.get(club, {}).get(key, 0), "kind": kind}
        if sport == "football":
            row["logo"] = f"https://staticcdn.svenskfotboll.se/img/teamssm/{club}.png"
        items.append(row)

    present = {c["id"] for v in result.values() for c in v}
    for club, by_arena in sorted(counts.items()):
        if club not in present and by_arena:
            key = min(by_arena, key=lambda a: (-by_arena[a], a))
            add(key, club, "primary")
    for key in registry:
        if result.get(key):
            continue
        candidates = [c for c in counts if counts[c][key]]
        if candidates:
            add(key, min(candidates, key=lambda c: (-counts[c][key], c)), "coverage")
        elif fallback.get(key):
            add(key, fallback[key][0], "registry")
    result = {k: sorted(v, key=lambda c: (c["name"].casefold(), c["id"])) for k,v in sorted(result.items()) if v}
    mapped = {c["id"] for v in result.values() for c in v}
    review = [(sport, "unmapped_arena", k, name) for k,name in registry.items() if k not in result]
    review += [(sport,"retired_or_changed_arena_key",k,"Tidigare koppling saknar aktivt register-ID; kontrollera namn/ID/koordinater") for k in prior if k not in registry]
    # Football identities found only in registry fallback candidates aren't
    # necessarily active home clubs; report missing home-count identities only.
    expected = set(names) if sport == "hockey" else set(counts)
    review += [(sport, "unmapped_club", c, names[c]) for c in sorted(expected-mapped)]
    print(f"{sport}: {len(mapped)} klubbar, {len(result)}/{len(registry)} kluster; "
          f"{len(expected-mapped)} klubbar utan belagd koppling")
    return result, review



def _hockey_map_display_rules(registry, counts, rules, kind, previous=None):
    """Preserve seasonal counts in fill mode; recalculate on rebuild.

    A required display club may have zero observed scheduled home matches.
    It still appears, without manufacturing match evidence or changing
    any underlying arena/club association.
    """
    previous = previous or {}
    result = {}
    for key, clubs in rules.items():
        if key not in registry:
            continue
        old = {row["id"]: row for row in previous.get(key, [])
               if isinstance(row, dict) and "id" in row}
        rows = []
        for club in clubs:
            match_count = counts.get(club, {}).get(key, 0)
            if club in old:
                saved_count = old[club].get("homeMatches")
                if isinstance(saved_count, int) and saved_count >= 0:
                    match_count = saved_count
            rows.append({"id": club, "name": club, "homeMatches": match_count,
                         "kind": kind})
        result[key] = rows if kind == "display_priority" else sorted(rows, key=lambda c: (-c["homeMatches"], c["name"].casefold(), c["id"]))
    return result

def hockey_map_display_overrides(registry, counts, previous=None):
    return _hockey_map_display_rules(registry, counts, HOCKEY_MAP_DISPLAY_OVERRIDES,
                                     "display_override", previous)


def hockey_map_display_priorities(registry, counts, previous=None):
    return _hockey_map_display_rules(registry, counts, HOCKEY_MAP_DISPLAY_PRIORITIES,
                                     "display_priority", previous)


def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False, newline="") as f:
        f.write(text)
        temp = Path(f.name)
    temp.replace(path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--rebuild", action="store_true", help="Recompute all links from seasonal data")
    mode.add_argument("--fill", action="store_true", help="Only fill gaps (default)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--hockey-games", type=Path, nargs="+")
    p.add_argument("--football-games", type=Path, nargs="+")
    p.add_argument("--output", type=Path)
    p.add_argument("--review", type=Path)
    p.add_argument("--associations", type=Path, help="Optional full human-readable CSV report")
    a = p.parse_args()
    root = a.root
    out = a.output or root/"data/ArenaClubCatalog.json"
    hpaths = a.hockey_games or [root/"data/hockey_games.csv"]
    fpaths = a.football_games or ([root/"data/football_games_old.csv", root/"data/football_games.csv"] if a.rebuild else [root/"data/football_games.csv"])
    if a.rebuild and not a.hockey_games:
        p.error("--rebuild requires explicit --hockey-games with season-wide files")
    old = {}
    if not a.rebuild:
        if not out.exists():
            p.error("No existing catalog. Use --rebuild with seasonal inputs first.")
        old = json.loads(out.read_text(encoding="utf-8"))
        if old.get("schemaVersion") != 1 or not isinstance(old.get("arenas"), dict):
            p.error("Invalid existing catalog")
    specs = {
        "hockey": hockey_data(root/"scripts/Arenas.csv", root/"scripts/Clubs.txt", root/"scripts/Combined_clubs_teams.txt", hpaths),
        "football": football_data(root/"data/FootballClustersEnhanced.csv", fpaths)
    }
    result, review, associations = {}, [], []
    for sport,(registry,names,counts,fallback,notes) in specs.items():
        prev = {k:v for k,v in old.get("arenas", {}).items() if k.startswith(sport+":")}
        data, warnings = allocate(sport,registry,names,counts,fallback,prev)
        result.update(data)
        review.extend(warnings+notes)
        for key, items in data.items():
            for club in items:
                associations.append((sport,registry[key],key,club["name"],club["id"],club["homeMatches"],club["kind"]))
                if club["kind"] == "registry":
                    review.append((sport,"registry_evidence",key,club["name"]+"; ingen hemmamatch i underlaget"))
    hregistry, _, hcounts, _, _ = specs["hockey"]
    display_overrides = hockey_map_display_overrides(
        hregistry, hcounts, old.get("mapDisplayOverrides", {}))
    display_priorities = hockey_map_display_priorities(
        hregistry, hcounts, old.get("mapDisplayPriorities", {}))
    report = {"schemaVersion": 1, "arenas": result, "mapDisplayOverrides": display_overrides,
              "mapDisplayPriorities": display_priorities}
    if not a.dry_run:
        atomic_text(out, json.dumps(report, ensure_ascii=False, indent=2)+"\n")
        if a.review:
            import io
            buffer = io.StringIO(newline="")
            w = csv.writer(buffer, delimiter=";")
            w.writerow(["Sport","Typ","ID","Kommentar"])
            w.writerows(review)
            atomic_text(a.review, buffer.getvalue())
        if a.associations:
            import io
            buffer = io.StringIO(newline="")
            w = csv.writer(buffer, delimiter=";")
            w.writerow(["Sport","Arena","ArenaID","Klubb","KlubbID","Hemmarader","Kopplingstyp"])
            w.writerows(associations)
            atomic_text(a.associations, buffer.getvalue())
        print(f"Saved: {out}")
    for item in review:
        print(" | ".join(item))


if __name__ == "__main__":
    main()

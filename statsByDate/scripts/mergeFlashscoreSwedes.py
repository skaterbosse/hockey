#!/usr/bin/env python3
"""Merge a complete Flashscore candidate snapshot, never replace the SWE register.

Existing identity and match fields are immutable in this step. Only a previously
empty FlashscorePlayerID may be linked; new Swedish identities are appended.
No inferred EP or league IDs, birth dates, or game-based jersey observations.
"""
import argparse
import csv
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from getFlashscoreSwedes import (
    DATA, LEAGUES, LEAGUE_URLS, URL_PATTERN, PLAYER_PATTERN, name_keys,
    norm, player_name,
)
from swedish_registry import FIELDS, canonical_team, pos, birth_date

FS = "FlashscorePlayerID"
IDS = ("NHLPlayerID", "AHLPlayerID", "EliteProspectsPlayerID", FS)
ID_PATTERN = re.compile(r"[A-Za-z0-9]{8}")


def csv_read(path, required, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields) or not set(required) <= set(fields):
            raise ValueError(f"{path.name}: missing or duplicate columns")
        rows = list(reader)
        if any(None in r or None in r.values() for r in rows):
            raise ValueError(f"{path.name}: malformed row")
        return fields, rows


def validate_ids(rows):
    for field in IDS:
        ids = [r.get(field, "") for r in rows if r.get(field)]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate {field}")
        if field == FS and any(not ID_PATTERN.fullmatch(i) for i in ids):
            raise ValueError(f"Invalid {field}")


def flash_url(url, pattern, pid):
    u = urlsplit(url)
    m = pattern.fullmatch(u.path)
    return (u.scheme == "https" and u.netloc == "www.flashscore.se"
            and not u.query and not u.fragment and m and m.groups()[-1] == pid)


def load_snapshot(folder):
    _, links = csv_read(folder / "Flashscore_team_urls.csv", ("League", "Team", "TeamID", "URL"))
    teams, league_links, ids = set(), set(), set()
    for r in links:
        lg, team, tid, url = (r[k] for k in ("League", "Team", "TeamID", "URL"))
        if lg not in LEAGUES:
            raise ValueError("Invalid league in link manifest")
        if not team and not tid and url == LEAGUE_URLS[lg] and lg not in league_links:
            league_links.add(lg)
            continue
        if not team or not flash_url(url, URL_PATTERN, tid) or tid in ids or (lg, team) in teams:
            raise ValueError("Invalid or duplicate team in link manifest")
        ids.add(tid)
        teams.add((lg, team))
    if league_links != set(LEAGUES) or Counter(lg for lg, _ in teams) != {"NHL": 32, "AHL": 32}:
        raise ValueError("Expected complete 32+32 team manifest and both league links")
    players = defaultdict(list)
    seen = set()
    required = (FS, "FlashscoreProfileURL", "FlashscoreName", "Nationality", "Position", "Team", "Age")
    for lg in LEAGUES:
        for kind in ("players", "goalies"):
            _, rows = csv_read(folder / f"{lg}_{kind}_swe_nationality.csv", required)
            if not rows:
                raise ValueError(f"Empty {lg} {kind}")
            for r in rows:
                fid = r[FS]
                identity = (fid, lg, r["Team"])
                if (r["Nationality"] != "SWE" or r["Position"] not in ("D", "F", "G")
                        or (r["Position"] == "G") != (kind == "goalies")
                        or not flash_url(r["FlashscoreProfileURL"], PLAYER_PATTERN, fid)
                        or len(r["FlashscoreName"].split()) < 2
                        or (lg, r["Team"]) not in teams or identity in seen
                        or (r["Age"] and (not r["Age"].isdigit() or not 15 <= int(r["Age"]) <= 65))):
                    raise ValueError(f"Invalid or duplicate player in {lg} {kind}: {fid}")
                seen.add(identity)
                players[fid].append(dict(r, League=lg))
    for fid, records in players.items():
        if len({r["Position"] for r in records}) != 1 or len({r["FlashscoreName"] for r in records}) != 1:
            raise ValueError(f"Conflicting source identity: {fid}")
    return players


def team_identity(league, name):
    # The source omits the mascot for WBS. Hamilton's league code is
    # already present in the permanent register, but not the old team map.
    if league == "AHL" and norm(name) == "wilkesbarrescranton":
        name = "Wilkes-Barre/Scranton Penguins"
    if league == "AHL" and norm(name) == "hamiltonhammers":
        return "Hamilton Hammers", "HAM"
    return canonical_team(league, name, "")


def same_team(row, records):
    for r in records:
        team, code = team_identity(r["League"], r["Team"])
        if r["League"] == row["LastLeague"] and (
            norm(team) == norm(row["LastTeam"])
            or (code and code == row["LastTeamCode"])
        ):
            return True
    return False


def age_matches(row, records, as_of):
    ages = {int(r["Age"]) for r in records if r["Age"]}
    if not ages:
        return True
    dob = birth_date(row["BirthDate"])
    if dob:
        born = date.fromisoformat(dob)
        actual = as_of.year - born.year - ((as_of.month, as_of.day) < (born.month, born.day))
        return actual in ages
    if row["BirthYear"]:
        return any(int(row["BirthYear"]) in (as_of.year - a, as_of.year - a - 1) for a in ages)
    return True


def merge(folder, registry, ep_profiles, as_of, apply=False):
    players = load_snapshot(folder)
    fields, rows = csv_read(registry, FIELDS, ";")
    if not rows or any(r["Nationality"] != "SWE" or not r["Name"] for r in rows):
        raise ValueError("Invalid permanent Swedish register")
    validate_ids(rows)
    _, profiles = csv_read(ep_profiles, ("PlayerName", "Position", "EPPlayerID", "EPProfile"))
    if not profiles or any(not p["EPPlayerID"] or not p["PlayerName"] for p in profiles):
        raise ValueError("Missing or invalid EP reference")
    # Keep every existing value intact. EP is read-only and candidate-only.
    if FS not in fields:
        fields.append(FS)
    for r in rows:
        r.setdefault(FS, "")
    known = {r[FS]: r for r in rows if r[FS]}
    plans, new_plans, reviews = {}, {}, {}
    observed = set()
    for fid, records in sorted(players.items()):
        raw, position = records[0]["FlashscoreName"], records[0]["Position"]
        keys = name_keys(raw)
        name, status, _ = player_name(raw, position, profiles)
        ep_candidates = {p["EPPlayerID"] for p in profiles
                         if pos(p["Position"]) == position and norm(p["PlayerName"]) in keys}
        named = [i for i, r in enumerate(rows) if norm(r["Name"]) in keys]
        compatible = [i for i in named if pos(rows[i]["Position"]) == position]
        if fid in known:
            r = known[fid]
            if norm(r["Name"]) not in keys or pos(r["Position"]) != position:
                reviews[fid] = "existing Flashscore ID disagrees with source name/position"
            else:
                observed.add(fid)
            continue
        if (len(compatible) > 1 or len(ep_candidates) > 1 or status == "AMBIGUOUS"
                or any(not pos(rows[i]["Position"]) for i in named)):
            reviews[fid] = "ambiguous name/position"
            continue
        if compatible:
            i = compatible[0]
            r = rows[i]
            if r[FS]:
                reviews[fid] = "registry identity already has another Flashscore ID"
            elif ep_candidates and r["EliteProspectsPlayerID"] not in ep_candidates:
                reviews[fid] = "EP candidate conflicts with registry (no automatic EP assignment)"
            elif not same_team(r, records):
                reviews[fid] = "no matching last club/league"
            elif not age_matches(r, records, as_of):
                reviews[fid] = f"age differs from registry ({r['BirthDate'] or r['BirthYear']})"
            else:
                plans[fid] = i
        elif named or ep_candidates or status != "FLASHSCORE_NAME_UNVERIFIED":
            reviews[fid] = "name collision or EP candidate absent from registry"
        else:
            # One source identity can be in more than one team/league.
            # Do not turn a roster listing or an age into game history or DOB.
            new_plans[fid] = (name, position, keys)
    # No two source IDs may claim the same registry row (or ambiguous new name).
    counts = Counter(plans.values())
    for fid, i in list(plans.items()):
        if counts[i] > 1:
            reviews[fid] = "multiple Flashscore IDs claim the same registry identity"
            del plans[fid]
    for fid, (name, position, keys) in list(new_plans.items()):
        if any(fid != other and keys & other_keys
               for other, (_, _, other_keys) in new_plans.items()):
            reviews[fid] = "multiple new Flashscore IDs share a name; manual review"
    linked = 0
    for fid, i in plans.items():
        rows[i][FS] = fid
        observed.add(fid)
        linked += 1
    added = 0
    for fid, (name, position, _) in new_plans.items():
        if fid in reviews:
            continue
        r = dict.fromkeys(fields, "")
        r.update(Name=name, Nationality="SWE", Position=position,
                 FlashscorePlayerID=fid, IdentitySource="FLASHSCORE", LastUpdated=as_of.isoformat())
        clubs = {(p["League"], p["Team"]) for p in players[fid]}
        # Even a single roster listing is not a played match. Leave
        # LastLeague/LastTeam empty until the ordinary match pipeline sees it.
        rows.append(r)
        added += 1
        observed.add(fid)
        print(f"NEW: {name} {position} {fid}; EP and league IDs remain empty; clubs={sorted(clubs)}")
    for fid, reason in sorted(reviews.items()):
        print(f"REVIEW: {players[fid][0]['FlashscoreName']} {fid}: {reason}")
    validate_ids(rows)
    print(f"Flashscore: {len(players)} unique players; linked: {linked}; new: {added}; "
          f"previously linked confirmed: {len(observed)-linked-added}; reviews: {len(reviews)}")
    print(f"Registry: {len(rows)} players; removed: 0; not observed/linked: {len(rows)-len(observed)}")
    if not apply:
        print("DRY RUN — registry unchanged")
    elif linked or added:
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8-sig", newline="",
                                             dir=registry.parent, delete=False) as f:
                tmp = Path(f.name)
                writer = csv.DictWriter(f, fieldnames=fields, delimiter=";")
                writer.writeheader()
                writer.writerows(rows)
            os.chmod(tmp, registry.stat().st_mode & 0o777)
            os.replace(tmp, registry)
        finally:
            if tmp and tmp.exists():
                tmp.unlink()
        print("Registry saved")
    else:
        print("No changes to registry")
    return linked, added, len(reviews)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshot-dir", type=Path, required=True)
    p.add_argument("--registry", type=Path, default=DATA / "players" / "SWE_players.csv")
    p.add_argument("--ep-profiles", type=Path, default=DATA / "ep" / "EP_profiles.csv")
    p.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(ZoneInfo("Europe/Stockholm")).date())
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Write the validated merge; default is dry run")
    mode.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    try:
        merge(args.snapshot_dir, args.registry, args.ep_profiles, args.as_of, args.apply)
    except (OSError, ValueError, KeyError) as e:
        print(f"ERROR: {e}; registry unchanged", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

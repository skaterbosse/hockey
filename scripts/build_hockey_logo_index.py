#!/usr/bin/env python3
"""Build a verified club-to-logo map from the actual published logo files."""
import argparse
import csv
import json
import unicodedata
from collections import defaultdict
from pathlib import Path, PurePosixPath

IMAGE_EXTENSIONS = {".png", ".svg", ".webp", ".jpg", ".jpeg", ".gif", ".avif"}

def folded(text):
    return unicodedata.normalize("NFC", text).casefold()

def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold()
                   if c.isalnum())

def stem(name):
    p = PurePosixPath(name.replace("\\", "/"))
    return p.stem if p.suffix.lower() in IMAGE_EXTENSIONS else p.name

def build_index(clubs, logos, logo_map):
    # This file contains the concrete, repository-relative filenames rather
    # than the legacy identifiers from Clubs.txt. It is the primary source.
    explicit = {}
    with logo_map.open(encoding="utf-8-sig", newline="") as fp:
        for i, row in enumerate(csv.reader(fp, delimiter=";"), 1):
            if not row:
                continue
            if len(row) != 2 or not row[0].strip() or not row[1].strip():
                raise ValueError(f"{logo_map}: invalid row {i}")
            club, filename = (x.strip() for x in row)
            key = folded(club)
            if key in explicit and explicit[key] != filename:
                raise ValueError(f"{logo_map}: conflicting logo filenames for {club}")
            explicit[key] = filename
    by_path, by_exact, by_normal = defaultdict(list), defaultdict(list), defaultdict(list)
    for p in sorted(logos.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTENSIONS or p.stat().st_size == 0:
            continue
        rel = p.relative_to(logos).as_posix()
        by_path[folded(rel)].append(rel)
        by_exact[folded(p.stem)].append(rel)
        by_normal[normalized(p.stem)].append(rel)

    def choose(matches):
        matches = list(dict.fromkeys(matches))
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            # Several formats of exactly the same image basename are acceptable.
            # Do not pick among distinct folders or distinct spellings.
            if len({str(PurePosixPath(x).with_suffix("")) for x in matches}) == 1:
                return min(matches, key=lambda x: ([".png", ".svg", ".webp", ".jpg", ".jpeg", ".gif", ".avif"].index(PurePosixPath(x).suffix.lower()), x))
        return None

    result, missing, ambiguous = {}, [], []
    with clubs.open(encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp, delimiter=";")
        if not {"Club_Org", "logo_name"} <= set(reader.fieldnames or []):
            raise ValueError("Clubs.txt lacks Club_Org or logo_name")
        for r in reader:
            name, registered = r["Club_Org"].strip(), r["logo_name"].strip()
            if not name:
                continue
            candidates = []
            preferred = explicit.get(folded(name), "")
            if preferred:
                preferred_path = preferred.replace("\\", "/")
                if preferred_path.startswith("logos/"):
                    preferred_path = preferred_path[6:]
                candidates += [by_path[folded(preferred_path)],
                               by_exact[folded(stem(preferred_path))]]
            if registered:
                path = registered.replace("\\", "/")
                if PurePosixPath(path).suffix.lower() not in IMAGE_EXTENSIONS:
                    path += ".png"
                candidates += [by_path[folded(path)], by_exact[folded(stem(registered))]]
            # Prefer exact club-name matches to lossy normalized matches.
            candidates += [by_exact[folded(name)]]
            if registered:
                candidates += [by_normal[normalized(stem(registered))]]
            candidates += [by_normal[normalized(name)]]
            found = None
            for matches in candidates:
                if not matches:
                    continue
                found = choose(matches)
                if found:
                    break
            if found:
                result[name] = "logos/" + found
            elif any(candidates):
                ambiguous.append(name)
            else:
                missing.append(name)
    return result, missing, ambiguous

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clubs", required=True, type=Path)
    parser.add_argument("--logos", required=True, type=Path)
    parser.add_argument("--logo-map", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    mapped, missing, ambiguous = build_index(args.clubs, args.logos, args.logo_map)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"logos": mapped}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Hockey logos: {len(mapped)}/{len(mapped)+len(missing)+len(ambiguous)} clubs mapped to existing image files")
    print(f"Hockey logos: {len(missing)} missing, {len(ambiguous)} ambiguous")
    if missing:
        print("Missing (first 20): " + ", ".join(missing[:20]))
    if ambiguous:
        print("Ambiguous (first 20): " + ", ".join(ambiguous[:20]))
    for name in ("Brynäs IF", "Frölunda HC", "Färjestad BK", "IF Malmö Redhawks", "Astor IK"):
        print(f"  {name}: {mapped.get(name, 'NOT MAPPED')}")

if __name__ == "__main__":
    main()

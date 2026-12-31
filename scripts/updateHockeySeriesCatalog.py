#!/usr/bin/env python3
"""Extend LocalSport's hockey season catalogue from an enriched getClubs CSV.

ID + exact series name is the identity (one Swehockey ID can cover many groups).
No existing series is removed. V7.1 defaults unspecified youth/senior gender
to boys/men, preserving explicitly classified girls, women and mixed teams.
V7.3: known administering federation determines the competition scope.
Apply the same rule to existing rows and newly discovered series.
Standalone: Python 3.10+, standard library only; no online requests.
"""
import argparse
import collections
import csv
import datetime as dt
import os
from pathlib import Path
import re
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ["SerieId", "SerieLink", "SerieName", "AdminHost", "Scope", "Region",
          "District", "AgeGroup", "AgeRank", "Rank", "Level", "Classification",
          "Matchrader_manadsfiler", "Matchrader_senaste_fonster", "ForstaDatum", "SistaDatum"]
SCOPES = {"Internationell": 4, "Nationell": 3, "Regional": 2, "Distrikt": 1, "Oklassificerat": 0}
UNKNOWN_REGION = "Regionöverskridande / ej fastställd region"
DISTRICTS = {
    "Region Norr": [
        ("JamtlHarjedalen", "Jämtland-Härjedalens", "Jämtland/Härjedalen", "Jämtland"),
        ("Medelpad", "Medelpads", "Medelpad"), ("Norrbotten", "Norrbottens", "Norrbotten"),
        ("Vasterbotten", "Västerbottens", "Västerbotten"), ("Angermanland", "Ångermanlands", "Ångermanland")],
    "Region Syd": [
        ("Blekinge", "Blekinge", "Blekinge"), ("BohuslanDals", "Bohuslän Dals", "Bohuslän/Dal", "Bohuslän Dal"),
        ("Goteborg", "Göteborgs", "Göteborg"), ("Skane", "Skånes", "Skåne"), ("Smaland", "Smålands", "Småland"),
        ("Vastergotland", "Västergötlands", "Västergötland"), ("Ostergotland", "Östergötlands", "Östergötland")],
    "Region Väst": [
        ("Dalarna", "Dalarnas", "Dalarna", "Dalanas"), ("Gastrikland", "Gästriklands", "Gästrikland"),
        ("Halsingland", "Hälsinglands", "Hälsingland"), ("Varmland", "Värmlands", "Värmland"),
        ("Vastmanland", "Västmanlands", "Västmanland"), ("Orebro", "Örebro läns", "Örebro län", "Örebro")],
    "Region Öst": [
        ("Gotland", "Gotlands", "Gotland"), ("Stockholm", "Stockholms", "Stockholm"),
        ("Sodermanland", "Södermanlands", "Södermanland"), ("Uppland", "Upplands", "Uppland")],
}


def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKD", (value or "").casefold())
                   if not unicodedata.combining(c))


ALIASES = {}
CODES = {}
REPRESENTATIVES = {}
for region, districts in DISTRICTS.items():
    for code, official, *names in districts:
        pair = region, official + " Ishockeyförbund"
        CODES[norm(region.split()[-1] + "_" + code)] = pair
        for name in [official, *names]:
            ALIASES[norm(name)] = pair
        for name in names:
            REPRESENTATIVES[norm(name)] = pair
REPRESENTATIVES["aif"] = ALIASES["angermanland"]


def read_csv(path, required):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, delimiter=";")
        if not reader.fieldnames or set(required) - set(reader.fieldnames):
            raise ValueError(f"{path}: saknar kolumner: {set(required) - set(reader.fieldnames or [])}")
        rows = list(reader)
        if any(None in row or any(v is None for v in row.values()) for row in rows):
            raise ValueError(f"{path}: ogiltigt antal CSV-kolumner")
        return rows, list(reader.fieldnames)


def district_hits(value):
    value = norm(value)
    return {pair for alias, pair in ALIASES.items()
            if re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", value)}


def region_of(pairs):
    regions = {p[0] for p in pairs}
    return next(iter(regions)) if len(regions) == 1 else UNKNOWN_REGION


def direction(value):
    n = norm(value)
    found = {region for region, choices in [
        ("Region Norr", "norr|norra"), ("Region Syd", "syd|sodra"),
        ("Region Väst", "vast|vastra"), ("Region Öst", "ost|ostra")]
        if re.search(r"\b(?:" + choices + r")\b", n)}
    return next(iter(found)) if len(found) == 1 else ""


def series_id(link):
    match = re.search(r"/(\d+)$", (link or "").split("?")[0].rstrip("/"))
    return match.group(1) if match else ""


def identity(name, link, host, sid=""):
    clean = (link or "").split("?")[0].rstrip("/")
    sid = sid or series_id(clean)
    return ("id:" + sid if sid else clean or host or "", name)


def row_key(row):
    return identity(row["SerieName"], row["SerieLink"], row["AdminHost"], row["SerieId"])


def representative(value):
    value = norm(value).strip()
    # Full registered district-club names, not prefixes such as "Göteborg HC".
    if value in REPRESENTATIVES:
        return REPRESENTATIVES[value]
    for name in sorted(REPRESENTATIVES, key=len, reverse=True):
        if re.fullmatch(re.escape(name) + r" (?:p|f|bla|gul|vit|rod|svart|tv-puck.*|team \d+.*|u\d+)", value):
            return REPRESENTATIVES[name]
    return None


def age_info(name):
    n = norm(name)
    if re.search(r"rekreation|veteran|(?:^|\s)\+\d{2}\b|\brhl\b", n):
        return "Rekreation", 0
    age = re.search(r"\b[uj]\s*(\d{1,2})(?!\d)", n) or re.search(r"\b[pf]\s*(\d{1,2})\b", n)
    more = re.findall(r"\b[uj]\s*(\d{1,2})(?!\d)|\b[uj]\s*\d{1,2}\s*[-–]\s*(\d{1,2})(?!\d)", n)
    maximum = max([int(age.group(1))] + [int(x) for pair in more for x in pair if x], default=0) if age else 0
    # The upper bound of a written range is the grouping age.
    ranges=re.findall(r"\b[uj]\s*\d{1,2}\s*[-–]\s*(\d{1,2})(?!\d)",n)
    if ranges: maximum=max(maximum,*map(int,ranges))
    if re.search(r"tv[- ]?pucken|tvp forberedande",n):maximum=16
    if re.search(r"\bjvm\b|world junior",n):maximum=20
    female=bool(re.search(r"\b(?:dam(?:er|hockey)?|flick(?:or|a)?|tjejer|women|girls)\b|\b[uj]\s*\d{1,2}\s*[fd]\b|\bf\s*\d{1,2}\b|\b(?:sdhl|ndhl)\b|dam(?:ettan|tvaan|trean|fyran)|lidl hockey games",n))
    male=bool(re.search(r"\b(?:herr(?:ar)?|pojk(?:ar|e)?|men|boys)\b|\b[uj]\s*\d{1,2}\s*[ph]\b|\bp\s*\d{1,2}\b",n))
    if not maximum and not female and re.search(r"\bshl\b|hockeyallsvenskan|hockeyettan|alltrean|hockey(?:tvaan|trean|fyran|femman)|\bchl\b",n):male=True
    mixed=bool(re.search(r"\bmix(?:ad|at|lag)?\b|\b[pf]\s*/\s*[pf]\b",n)) or (female and male)
    sex="mix" if mixed else "pojk" if male else "flick" if female else "ej angivet"
    sexrank={"mix":0,"ej angivet":1,"flick":2,"pojk":3}[sex]
    if maximum:return f"U{maximum} {sex}",10+4*maximum+sexrank
    if re.search(r"\b(?:pojk(?:ar|e)?|flick(?:or|a)?|tjejer|ungdom|junior)\b",n):return "Ungdom "+sex,5+sexrank
    if male or female or "senior" in n:
        return ("Senior mix",198) if mixed else ("Senior herr",200) if male else ("Senior dam",199) if female else ("Senior – ej angivet",198)
    return "Övrigt",1


def apply_default_gender(row, migrating=False):
    """Apply the male default after explicit and sibling classification."""
    old=row["AgeGroup"]
    age=re.fullmatch(r"U(\d{1,2}) ej angivet",old)
    if age:
        group,rank=f"U{age.group(1)} pojk",10+4*int(age.group(1))+3
    elif old=="Ungdom ej angivet":
        group,rank="Ungdom pojk",8
    elif old=="Senior – ej angivet":
        group,rank=("Senior mix",198) if age_info(row["SerieName"])[0]=="Senior mix" else ("Senior herr",200)
    else:
        return False
    row.update(AgeGroup=group,AgeRank=str(rank),
               Rank=str(SCOPES[row["Scope"]]*1000000+rank*100+int(row["Rank"])%100))
    if migrating:
        # Keep the former group for one-time migration of users' V7 settings.
        row["Classification"]+="; V7.1 tidigare åldersgrupp: "+old
    else:
        row["Classification"]+="; V7.1 standard vid ospecificerat kön"
    return True


def league_info(name):
    n=norm(name)
    if re.search(r"traningsmatch|pre\s*[- ]?\s*(?:season|aseason)|forsasong",n):return 0,"Träningsmatch"
    for pattern,rank,level in [
        (r"\bshl\b|\bsdhl\b",95,"Högsta serien"),
        (r"hockeyallsvenskan|\bndhl\b|damettan",85,""),
        (r"hockeyettan",75,""),(r"hockeytvaan|damtvaan",65,""),
        (r"hockeytrean|alltrean|damtrean",55,""),(r"hockeyfyran|damfyran",45,""),(r"hockeyfemman",35,"")]:
        if re.search(pattern,n):return rank,level
    match=re.search(r"\bdiv(?:ision)?\s*([1-9])(?=[a-z]{0,2}\b)",n)
    if match:return 80-8*int(match.group(1)),"Division "+match.group(1)
    if re.search(r"\bnationell\b|\bregional\b|\ballettan\b",n):return 90,""
    return 30,""


# Only actual, known international competitions / national-team play are
# high-priority based on their names, not an adjective in a club cup's invitation.
INTERNATIONAL_RE = re.compile(
    r"\bchl\b|champions hockey league|\bjvm\b|\bu\d{2}[- ]vm\b|(?<!lilla )\bvm\b|"
    r"\biihf\b|world (?:junior|championship)|euro hockey tour|lidl hockey games|"
    r"\blandskamp|\blandslag|\b(?:four|five|4|5)[- ]nations\b|olympiska")
NATIONAL_RE = re.compile(
    r"\b(?:shl|sdhl|ndhl)\b|hockeyallsvenskan|hockeyettan|svenska universitetshockeyligan|\bnationell\b")


def tvp_final(name):
    n=norm(name)
    return bool(re.search(r"tv[- ]?pucken",n)) and "forberedande" not in n


def district_selection_name(name):
    return bool(re.search(r"distriktslag|(?:tvp|tv[- ]?pucken)\s+forberedande",norm(name)))


def known_organiser(name, host):
    """Use a recognized explicit host, or the organizer's name after a comma.
    No inference from participant names, a tournament's abbreviation or ID.
    """
    for value in [host, name.rsplit(",",1)[-1] if "," in name else ""]:
        n=norm(value).strip()
        if n=="svenska ishockeyforbundet":
            return "Nationell","","","Administrerande riksförbund"
        if n in ("iihf","international ice hockey federation","chl","champions hockey league"):
            return "Internationell","","","Administrerande internationell organisation"
        if re.fullmatch(r"region (?:norr|norra|syd|sodra|vast|vastra|ost|ostra)",n):
            return "Regional",direction(n),"","Administrerande region"
        if n.endswith(" ishockeyforbund"):
            pairs=district_hits(n)
            if pairs:
                return "Distrikt",region_of(pairs),(next(iter(pairs))[1] if len(pairs)==1 else "Gemensamma distriktsserier"),"Administrerande distrikt"
    return None


def representative_pairs(rows):
    pairs=set()
    for row in rows:
        for side in ("home","away"):
            clubs=[s.strip() for s in row.get(side+"_club_list","").split(",") if s.strip()]
            for club in clubs or [row.get(side+"_team","")]:
                pair=representative(club)
                if pair:
                    pairs.add(pair)
    return pairs


def authoritative_scope(name, host, *, is_representative=False, rep_region=""):
    """Return a path only when there is positive evidence from the organizer
    or from an explicit representative competition. No series-ID overrides.
    """
    organiser=known_organiser(name,host)
    if tvp_final(name):
        return "Nationell","","","TV-pucken"
    if is_representative or district_selection_name(name):
        region=(organiser[1] if organiser else "") or rep_region or UNKNOWN_REGION
        return "Regional",region,"","Distriktslag i matchunderlaget"
    if organiser:
        # National federations may administer official international events.
        # A district's or region's club competition keeps its organizer level.
        if organiser[0]=="Nationell" and INTERNATIONAL_RE.search(norm(name)):
            return "Internationell","","","Internationellt mästerskap / landslagstävling"
        return organiser
    return None


def classify(name, host, rows, club_geo):
    n=norm(name)
    named_district=district_hits(name)
    named_region=direction(name) if re.search(r"\bregion(?:al)?\b",n) else ""
    reps=representative_pairs(rows)
    geo=set()
    for row in rows:
        for side in ("home","away"):
            clubs=[s.strip() for s in row.get(side+"_club_list","").split(",") if s.strip()]
            geo.update(club_geo[club] for club in (clubs or [row.get(side+"_team","")]) if club in club_geo)
    path=authoritative_scope(name,host,is_representative=bool(reps),
        rep_region=named_region or region_of(reps or named_district or geo))
    region="";district=""
    if path:
        scope,region,district,reason=path
    elif INTERNATIONAL_RE.search(n):
        scope,reason="Internationell","Tävlingsnamn"
    elif NATIONAL_RE.search(n) and not re.search(r"\b(?:till|infor)\b",n):
        scope,reason="Nationell","Nationell serie"
    elif re.search(r"\bregion(?:al)?\b|hockeytvaan|hockeytrean|alltrean|allettan|\b(?:kval|play off)\b.*\bnationell\b|\b[uj]\s*\d{2}.*division [12].*\b(?:vastra|ostra|norr|syd)\b",n):
        scope,region,reason="Regional",named_region or direction(name) or region_of(named_district or geo),"Regionalt serienamn / deltagande klubbar"
    elif named_district or (geo and len({p[0] for p in geo})==1):
        pairs=named_district or geo
        scope,region,reason="Distrikt",region_of(pairs),"Distrikt i serienamn / deltagande klubbar"
        district=next(iter(pairs))[1] if len(pairs)==1 else "Gemensamma distriktsserier"
    else:
        scope,reason="Oklassificerat","Organisation ej fastställd"
    age,age_rank=age_info(name)
    league,level=league_info(name)
    return {"Scope":scope,"Region":region,"District":district,"AgeGroup":age,"AgeRank":str(age_rank),
            "Rank":str(SCOPES[scope]*1000000+age_rank*100+league),"Level":level,
            "Classification":"Automatisk: "+reason}


def stored_representative(row):
    # The full-season source can contain evidence unavailable in today's window.
    return ("Distriktslag i matchunderlaget" in row["Classification"] or
            district_selection_name(row["SerieName"]))


def row_authority(row, rows=()):
    reps=representative_pairs(rows)
    is_rep=stored_representative(row) or bool(reps)
    actual_region=region_of(reps) if reps else ""
    # Preserve previously verified region, including when a district selection
    # has no match rows in the rolling window.
    rep_region=actual_region or row["Region"]
    return authoritative_scope(row["SerieName"],row["AdminHost"],
                              is_representative=is_rep,rep_region=rep_region)


def set_scope(row, path):
    scope,region,district,reason=path
    old=(row["Scope"],row["Region"],row["District"])
    if old==(scope,region,district):
        return False
    row.update(Scope=scope,Region=region,District=district,
               Rank=str(SCOPES[scope]*1000000+int(row["AgeRank"])*100+int(row["Rank"])%100))
    row["Classification"]+="; V7.3 "+reason+" (tidigare "+old[0]+")"
    return True


def strong_name(row):
    n=norm(row["SerieName"])
    return bool(INTERNATIONAL_RE.search(n) or
                (NATIONAL_RE.search(n) and not re.search(r"\b(?:till|infor)\b",n)))


def inherit_authority(entries, observed):
    """For generic groups without their own organizer, inherit only a
    unanimous path among groups with positive organizer evidence. Never
    overwrite a conflicting explicit path or a distinct named competition.
    """
    paths=collections.defaultdict(set)
    for row in entries:
        sid=row["SerieId"]
        path=row_authority(row,observed.get(row_key(row),()))
        if not sid:
            continue
        if path:
            paths[sid].add(path[:3])
        elif strong_name(row):
            # A different clearly named competition sharing an ID is
            # counter-evidence; do not infer a path for unnamed groups.
            scope="Internationell" if INTERNATIONAL_RE.search(norm(row["SerieName"])) else "Nationell"
            paths[sid].add((scope,"",""))
    # Defer ambiguous parent IDs: a shared ID is not independent evidence
    # that the groups have identical classification.
    changes=[]
    for row in entries:
        candidates=paths.get(row["SerieId"],set())
        if len(candidates)!=1 or row_authority(row,observed.get(row_key(row),())) or strong_name(row):
            continue
        scope,region,district=next(iter(candidates))
        if set_scope(row,(scope,region,district,"Entydig administratör för grupper med samma serie-ID")):
            changes.append(row)
    return changes


def valid_date(value):
    try:return dt.date.fromisoformat(value).isoformat()==value
    except (ValueError,TypeError):return False


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", "-gf", type=Path, default=ROOT/"data/hockey_games.csv",help="Berikad matchfil från getClubs.py")
    parser.add_argument("--catalog", type=Path, default=ROOT/"data/HockeySeriesCatalog.csv")
    parser.add_argument("--clubs", type=Path, default=ROOT/"scripts/Clubs.txt")
    parser.add_argument("--dry-run", action="store_true",help="Visa ändringarna utan att skriva")
    args=parser.parse_args()
    required=["SerieId","SerieLink","SerieName","AdminHost","Scope","Region","District","AgeGroup","AgeRank","Rank","Level","Classification"]
    if args.catalog.exists():
        entries,fields=read_csv(args.catalog,required)
    else:
        entries=[];fields=FIELDS[:]
    # Migrate the original snapshot count into the explicit last-window column.
    if "Matchrader_aktuellt_fonster" in fields:
        fields=[f if f!="Matchrader_aktuellt_fonster" else "Matchrader_senaste_fonster" for f in fields]
        for row in entries:row["Matchrader_senaste_fonster"]=row.pop("Matchrader_aktuellt_fonster","")
    fields=list(dict.fromkeys(fields+FIELDS))
    existing={}
    reclassified=0
    scope_changes={}
    for row in entries:
        if not row["SerieName"] or row["Scope"] not in SCOPES or not row["AgeGroup"]:
            raise ValueError("Ogiltig befintlig serie: "+repr(row))
        key=row_key(row)
        if key in existing:raise ValueError(f"Dubblett i befintligt serieregister: {key}")
        existing[key]=row
        reclassified+=int(apply_default_gender(row,migrating=True))
        path=row_authority(row)
        if path:
            old=row["Scope"]
            if set_scope(row,path):scope_changes[key]=(old,row)
        row["Matchrader_senaste_fonster"]="0"
    games,_=read_csv(args.games,["date","series_name","link_to_series","admin_host","home_team","away_team","home_club_list","away_club_list"])
    clubs,_=read_csv(args.clubs,["Club_Org","Home_arena_list"])
    club_geo={r["Club_Org"]:CODES[norm(r["Home_arena_list"])] for r in clubs if norm(r["Home_arena_list"]) in CODES}
    groups=collections.defaultdict(list)
    for game in games:
        if not game["series_name"].strip() or not valid_date(game["date"]):
            raise ValueError(f"Ogiltig matchrad: {game}")
        groups[identity(game["series_name"],game["link_to_series"],game["admin_host"])].append(game)
    # Catalogued no-ID series with unknown organiser can be upgraded without creating a duplicate.
    # For no-ID ambiguity between multiple organisers, preserve separate entries.
    new=[];hosts_added=0
    by_id=collections.defaultdict(list)
    for row in entries:
        if row["SerieId"]:by_id[row["SerieId"]].append(row)

    for key,rows in groups.items():
        name=rows[0]["series_name"];link=rows[0]["link_to_series"]
        hosts=collections.Counter(r["admin_host"] for r in rows if r["admin_host"])
        host=hosts.most_common(1)[0][0] if hosts else ""
        if len(hosts)>1:print(f"GRANSKA: flera administratörer för {name}: {dict(hosts)}")
        item=existing.get(key)
        if item is None and not link and host:
            blank_key=("",name)
            item=existing.get(blank_key)
            if item is not None and not item["AdminHost"]:
                del existing[blank_key];existing[key]=item
            else:item=None
        if item is None:
            item={f:"" for f in fields}
            sid=series_id(link)
            item.update({"SerieId":sid,"SerieLink":link,"SerieName":name,
                         "AdminHost":host,**classify(name,host,rows,club_geo),
                         "Matchrader_manadsfiler":"0"})
            # The same parent ID can contain multiple named groups. Only inherit
            # metadata which all previously catalogued groups agree on.
            siblings=by_id.get(sid,[]) if sid else []
            paths={(r["Scope"],r["Region"],r["District"]) for r in siblings}
            ages={(r["AgeGroup"],r["AgeRank"]) for r in siblings}
            inherited=[]
            if len(paths)==1 and not any(row_authority(r) or strong_name(r) for r in siblings):
                scope,region,district=next(iter(paths))
                if scope!="Oklassificerat" and not row_authority(item,rows) and not strong_name(item):
                    # Same parent competition (e.g. a cup's new playoff group).
                    item.update(Scope=scope,Region=region,District=district)
                    inherited.append("tävlingsnivå")
            if len(ages)==1:
                sibling_age,sibling_rank=next(iter(ages))
                current_age=item["AgeGroup"]
                same_age=current_age.split()[0]==sibling_age.split()[0]
                if (current_age=="Övrigt" or ("ej angivet" in current_age and same_age)) and sibling_age!="Övrigt":
                    item.update(AgeGroup=sibling_age,AgeRank=sibling_rank)
                    inherited.append("ålderskategori")
            if inherited:
                item["Rank"]=str(SCOPES[item["Scope"]]*1000000+int(item["AgeRank"])*100+int(item["Rank"])%100)
                item["Classification"]+="; samma serie-ID: "+", ".join(inherited)
            apply_default_gender(item)
            entries.append(item);existing[key]=item;new.append(item)
        elif not item["AdminHost"] and host:
            item["AdminHost"]=host;hosts_added+=1
        path=row_authority(item,rows)
        if path:
            old=item["Scope"]
            if set_scope(item,path):
                scope_changes.setdefault(row_key(item),(old,item))
        dates=[r["date"] for r in rows]
        oldfirst=item.get("ForstaDatum",""); oldlast=item.get("SistaDatum","")
        item["ForstaDatum"]=min(dates+([oldfirst] if valid_date(oldfirst) else []))
        item["SistaDatum"]=max(dates+([oldlast] if valid_date(oldlast) else []))
        item["Matchrader_senaste_fonster"]=str(len(rows))
    before_inherit={row_key(r):r["Scope"] for r in entries}
    for item in inherit_authority(entries,groups):
        key=row_key(item)
        scope_changes.setdefault(key,(before_inherit[key],item))
    print(f"Administratörsstyrda nivåändringar: {len(scope_changes)}")
    for old,item in scope_changes.values():
        print(f"NIVÅ: {item['SerieName']} | {old} -> {item['Scope']} | {item['Region']} {item['District']}")
    print(f"Matchrader: {len(games)}; aktuella serieposter: {len(groups)}")
    print(f"Nya: {len(new)}; kompletterade administratörer: {hosts_added}; totalt: {len(entries)}")
    print(f"Befintliga inom herr/pojk efter standardklassning: {reclassified}")
    for item in new:
        path=" > ".join(filter(None,[item["Scope"],item["Region"],item["District"],item["AgeGroup"]]))
        print(f"NY: {item['SerieName']} | {item['SerieId'] or 'utan ID'} | {path}")
        if item["Scope"]=="Oklassificerat" or item["Region"]==UNKNOWN_REGION or item["AgeGroup"]=="Övrigt" or "ej angivet" in item["AgeGroup"]:
            print("  GRANSKA:",item["Classification"])
    if args.dry_run:return
    # A missing/empty match window cannot purge or replace the catalogue.
    if not games:
        print("Inga matchrader: befintligt serieregister lämnas oförändrat.");return
    args.catalog.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",newline="",dir=args.catalog.parent,delete=False) as file:
        tmp=Path(file.name)
        try:
            writer=csv.DictWriter(file,fieldnames=fields,delimiter=";",lineterminator="\n")
            writer.writeheader();writer.writerows(entries)
        except Exception:
            tmp.unlink(missing_ok=True);raise
    try:
        # Keep identical bytes and file timestamp on a no-op repeat.
        if args.catalog.exists() and args.catalog.read_bytes()==tmp.read_bytes():
            print("Oförändrat serieregister.");return
        os.chmod(tmp,(args.catalog.stat().st_mode & 0o777) if args.catalog.exists() else 0o644)
        os.replace(tmp,args.catalog)
        print(f"Uppdaterat: {args.catalog}")
    finally:tmp.unlink(missing_ok=True)


if __name__=="__main__":
    main()

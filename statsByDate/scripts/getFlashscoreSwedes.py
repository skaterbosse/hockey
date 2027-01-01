#!/usr/bin/env python3
"""LocalSport Flashscore v2.1: discover league teams and build four candidate CSVs.

Starts from the NHL and AHL league URLs (no static team list).
Defaults to saved, authorized standings and roster HTML; no network access
unless --fetch --permission-confirmed is explicitly selected. The optional
fetch mode renders the public pages with standard Playwright Chromium.
No login, proxy, CAPTCHA or anti-bot bypass. Existing EP/register unchanged.

Offline: pip install lxml
Authorized fetch: pip install lxml playwright; python -m playwright install chromium
Run --help or --self-test. Compatible with Python 3.10+.
"""
import argparse
import csv
import re
import sys
import tempfile
import time
import unicodedata
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from lxml import html

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
BASE_URL = "https://www.flashscore.se"
LEAGUES = ("NHL", "AHL")
LEAGUE_URLS = {lg: BASE_URL + "/ishockey/usa/" + lg.lower() + "/" for lg in LEAGUES}
TEAM_BASE_PATTERN = re.compile(r"/lag/([a-z0-9-]+)/([A-Za-z0-9]{8})/?")
TEAM_FIELDS = ["League", "Team", "TeamID", "URL"]
STANDINGS_ID = "tournament-table-tabs-and-content"
PLAYER_FIELDS = "# Player Team GP G A TP P/GP PIM +/-".split()
GOALIE_FIELDS = "# Player Team GP GAA SV% W L T SO TOI SVS GA".split()
EXTRA_FIELDS = [
    "EPProfileURL", "FlashscorePlayerID", "FlashscoreProfileURL",
    "FlashscoreName", "Nationality", "Position", "JerseyNumber", "Age",
    "NameMatch", "EPProfileCandidate",
]
GROUPS = {"Målvakter": "G", "Försvarare": "D", "Anfallare": "F"}
URL_PATTERN = re.compile(r"/lag/([a-z0-9-]+)/([A-Za-z0-9]{8})/trupp/")
PLAYER_PATTERN = re.compile(r"/spelare/[^/]+/([A-Za-z0-9]{8})/")
MISSING = {"", "-", "–", "—"}


def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if c.isascii() and c.isalnum())


def clean(value):
    return " ".join((value or "").split())


def classes(el):
    return (el.get("class") or "").split()


def by_class(el, cls):
    return el.xpath(".//*[contains(concat(' ', normalize-space(@class), ' '), $c)]",
                    c=" " + cls + " ")


def node_text(el):
    return clean(el.text_content())


def val(el, cls):
    matches = by_class(el, cls)
    return node_text(matches[0]) if matches else ""


def cellvalue(value):
    return "" if value in MISSING else value


def intvalue(value):
    value = cellvalue(value)
    if not value:
        return None
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError(f"Unexpected integer: {value!r}")
    return int(value)


def decimalvalue(value):
    value = cellvalue(value)
    if not value:
        return None
    try:
        n = Decimal(value.replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError(f"Unexpected decimal: {value!r}") from exc
    if not n.is_finite() or n < 0:
        raise ValueError(f"Unexpected decimal: {value!r}")
    return n


def league_identity(doc, league):
    headings = doc.xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' container__heading ')]")
    if len(headings) != 1:
        raise ValueError(f"{league}: missing or ambiguous league header")
    heading = headings[0]
    if val(heading, "heading__name") != league:
        raise ValueError(f"{league}: wrong league page")
    season = val(heading, "heading__info")
    if not re.fullmatch(r"20[0-9]{2}/20[0-9]{2}", season):
        raise ValueError(f"{league}: missing/unexpected season {season!r}")
    a, b = map(int, season.split("/"))
    if b != a + 1:
        raise ValueError(f"{league}: invalid season {season!r}")
    return season


def standings_url(page, league):
    doc = html.fromstring(page)
    league_identity(doc, league)
    links = set()
    for a in doc.xpath("//a[@role='tab'][@href]"):
        if node_text(a) != "Tabell":
            continue
        u = urlsplit(urljoin(LEAGUE_URLS[league], a.get("href")))
        allowed = urlsplit(LEAGUE_URLS[league]).path + "tabellstallning"
        if (u.scheme == "https" and u.netloc == "www.flashscore.se"
                and u.path.rstrip("/") == allowed and not u.query and not u.fragment):
            links.add(u.geturl())
    if len(links) != 1:
        raise ValueError(f"{league}: missing/ambiguous standings link")
    return links.pop()


def parse_standings(page, league):
    doc = html.fromstring(page)
    season = league_identity(doc, league)
    tables = doc.xpath("//*[@id=$id]", id=STANDINGS_ID)
    if len(tables) != 1:
        raise ValueError(f"{league}: standings table not rendered")
    teams = {}
    for a in by_class(tables[0], "tableCellParticipant__name"):
        if a.tag != "a":
            raise ValueError(f"{league}: unexpected team element")
        u = urlsplit(urljoin(BASE_URL, a.get("href", "")))
        m = TEAM_BASE_PATTERN.fullmatch(u.path)
        name = node_text(a)
        if (u.scheme != "https" or u.netloc != "www.flashscore.se" or u.query
                or u.fragment or not m or not name):
            raise ValueError(f"{league}: invalid team link {u.geturl()}")
        pid = m[2]
        row = dict(League=league, Team=name, TeamID=pid,
                   URL=BASE_URL + f"/lag/{m[1]}/{pid}/trupp/")
        if pid in teams and teams[pid] != row:
            raise ValueError(f"{league}: conflicting duplicate team ID {pid}")
        teams[pid] = row
    if len(teams) != 32:
        raise ValueError(f"{league}: expected 32 unique teams, found {len(teams)}")
    if len({norm(r["Team"]) for r in teams.values()}) != 32:
        raise ValueError(f"{league}: duplicate team names")
    return season, sorted(teams.values(), key=lambda r: norm(r["Team"]))


def discover_teams(get_standings):
    teams, seasons = [], set()
    for league in LEAGUES:
        season, rows = parse_standings(get_standings(league), league)
        seasons.add(season)
        teams.extend(rows)
        print(f"{league}: {len(rows)} unique teams, season {season}", flush=True)
    if len(seasons) != 1 or len({r["TeamID"] for r in teams}) != 64:
        raise ValueError("Leagues have different seasons or shared team IDs")
    return teams


def write_team_links(path, teams):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                     dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        writer = csv.DictWriter(f, fieldnames=TEAM_FIELDS)
        writer.writeheader()
        writer.writerows(teams)
        # Blank Team/TeamID identifies a league URL, not a team.
        writer.writerows(dict(League=lg, Team="", TeamID="", URL=LEAGUE_URLS[lg])
                         for lg in LEAGUES)
    tmp.replace(path)


def league_tables(doc, league):
    # The same league table may appear twice (server-rendered and UI copy).
    # Resolve exact league through its labelled tab, never use Totalt,
    # and require the duplicate table copies to agree.
    table_ids = set()
    for tab in by_class(doc, "filter__filter"):
        if node_text(tab) == league:
            table_ids.update(c + "-table" for c in classes(tab) if c.startswith("league-"))
    if not table_ids:
        raise ValueError(f"No {league} competition tab found (not rendered or wrong page)")
    if len(table_ids) != 1:
        raise ValueError(f"Ambiguous {league} competition tabs: {table_ids}")
    tables = [t for t in by_class(doc, "squad-table") if t.get("id") in table_ids]
    if not tables:
        raise ValueError(f"No {league} roster HTML found (JavaScript rendering may be needed)")
    return tables


def parse_table(table):
    rows = []
    found_groups = set()
    seen = set()
    for group in by_class(table, "lineupTable--hockey"):
        heading = val(group, "lineupTable__title")
        if heading == "Tränare":
            continue
        if heading not in GROUPS:
            raise ValueError(f"Unknown roster group: {heading!r}")
        position = GROUPS[heading]
        if position in found_groups:
            raise ValueError(f"Repeated position group: {heading}")
        found_groups.add(position)
        headers = by_class(group, "lineupTable__header")
        if len(headers) != 1:
            raise ValueError(f"Missing/ambiguous header for {heading}")
        labels = [node_text(x) for x in headers[0] if "lineupTable__cell" in classes(x)]
        required = ["#", "Namn", "Ålder", "MS"] + (
            ["Rp%", "MMS", "STR"] if position == "G" else ["M", "A", "P"])
        if any(labels.count(c) != 1 for c in required):
            raise ValueError(f"Unexpected column layout in {heading}: {labels}")
        players = by_class(group, "lineupTable__row")
        if not players:
            raise ValueError(f"Empty roster group: {heading}")
        for row in players:
            cells = [x for x in row if "lineupTable__cell" in classes(x)]
            if len(cells) != len(labels):
                raise ValueError(f"Column count mismatch in {heading}")
            values = dict(zip(labels, map(node_text, cells)))
            links = [a for a in by_class(row, "lineupTable__cell--name") if a.tag == "a"]
            flags = by_class(row, "lineupTable__cell--flag")
            if len(links) != 1 or len(flags) != 1:
                raise ValueError("Missing or ambiguous name/nationality")
            href = urlsplit(urljoin(BASE_URL, links[0].get("href", "")))
            match = PLAYER_PATTERN.fullmatch(href.path)
            if href.netloc != "www.flashscore.se" or href.scheme != "https" or not match:
                raise ValueError(f"Invalid player link: {href.geturl()}")
            player_id = match[1]
            name = node_text(links[0])
            country = clean(flags[0].get("title"))
            if not name or not country:
                raise ValueError(f"Missing name/nationality for {player_id}")
            if player_id in seen:
                raise ValueError(f"Duplicate player within a single team/league: {player_id}")
            seen.add(player_id)
            rows.append(dict(id=player_id, name=name, position=position, country=country,
                             url=BASE_URL + href.path, jersey=cellvalue(values["#"]),
                             age=cellvalue(values["Ålder"]), stats=values))
    if found_groups != set(GROUPS.values()):
        raise ValueError(f"Incomplete roster groups: {sorted(found_groups)}")
    if len(rows) < 3:
        raise ValueError("No complete player roster")
    return sorted(rows, key=lambda x: x["id"])


def parse_roster(page, team):
    doc = html.fromstring(page)
    # Check page identity in canonical URL or rendered heading.
    canonical = []
    for el in doc.xpath("//link[@rel='canonical']"):
        href = urlsplit(urljoin(BASE_URL, el.get("href", "")))
        if href.netloc == "www.flashscore.se":
            canonical.append(href.path)
    headings = [node_text(h) for h in doc.xpath("//h1|//title")]
    slug = URL_PATTERN.fullmatch(urlsplit(team["URL"]).path)[1]
    expected = [norm(team["Team"]), norm(slug)]
    matching_heading = any("trupp" in x.casefold() and any(n in norm(x) for n in expected)
                           for x in headings)
    matching_canonical = any(team["TeamID"] in x.split("/") and x.endswith("/trupp/")
                             for x in canonical)
    if not (matching_heading or matching_canonical):
        raise ValueError(f"Wrong team or page: {headings[:2]}")
    tables = league_tables(doc, team["League"])
    versions = [parse_table(t) for t in tables]
    if any(v != versions[0] for v in versions[1:]):
        raise ValueError("Conflicting copies of league table; no guessing")
    return versions[0]


def name_keys(raw):
    # Flashscore typically writes surname first. Try every rotation against
    # established EP names (e.g. Dower Nilsson Noah -> Noah Dower Nilsson).
    parts = raw.split()
    variants = [parts]
    # Flashscore disambiguates names with a standalone Roman ordinal:
    # "Pettersson II. Elias". Consider a marker-free spelling only for
    # name matching; retain the raw name, IDs, and ambiguity checks.
    markers = [i for i, word in enumerate(parts)
               if re.fullmatch(r"(?:II|III|IV|V|VI|VII|VIII|IX|X)\.", word)]
    if len(parts) >= 3 and len(markers) == 1:
        variants.append([word for i, word in enumerate(parts) if i != markers[0]])
    return {norm(" ".join(v[i:] + v[:i])) for v in variants for i in range(len(v))}


def load_profiles(path):
    if not path or not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def player_name(raw, position, profiles):
    candidates = [p for p in profiles if p.get("Position") == position
                  and norm(p.get("PlayerName", "")) in name_keys(raw)]
    if len(candidates) == 1:
        # Candidate only. Never copy Flashscore ID into EP ID or imply that
        # a name match is an authoritative cross-provider identity.
        p = candidates[0]
        return p["PlayerName"], "EP_NAME_POSITION_CANDIDATE", p.get("EPProfile", "")
    words = raw.split()
    guessed = " ".join(words[-1:] + words[:-1])
    return guessed, "AMBIGUOUS" if candidates else "FLASHSCORE_NAME_UNVERIFIED", ""


def convert(row, team, profiles):
    p = row["position"]
    name, match, candidate = player_name(row["name"], p, profiles)
    stats = row["stats"]
    gp = intvalue(stats["MS"])
    out = {
        "#": "", "Player": name if p == "G" else f"{name} ({p})",
        "Team": team["Team"], "GP": "" if gp is None else str(gp),
        "EPProfileURL": "",  # EP URL requires independent verification
        "FlashscorePlayerID": row["id"], "FlashscoreProfileURL": row["url"],
        "FlashscoreName": row["name"], "Nationality": "SWE", "Position": p,
        "JerseyNumber": row["jersey"], "Age": row["age"],
        "NameMatch": match, "EPProfileCandidate": candidate,
    }
    if p == "G":
        pct = decimalvalue(stats["Rp%"])
        gaa = decimalvalue(stats["MMS"])
        so = intvalue(stats["STR"])
        if pct is not None and pct > 100:
            raise ValueError(f"Invalid save percentage: {pct}")
        out.update({"GAA": "" if gaa is None else str(gaa),
                    "SV%": "" if pct is None else format(pct / 100, ".4f").rstrip("0").rstrip("."),
                    "SO": "" if so is None else str(so)})
    else:
        goals, assists, points = (intvalue(stats[k]) for k in ("M", "A", "P"))
        if all(x is not None for x in (goals, assists, points)) and goals + assists != points:
            raise ValueError(f"Inconsistent points for {row['name']}")
        out.update({"G": "" if goals is None else str(goals),
                    "A": "" if assists is None else str(assists),
                    "TP": "" if points is None else str(points),
                    "P/GP": f"{Decimal(points) / gp:.2f}" if gp and points is not None else ""})
    return out


class RenderedPages:
    """Optional authorized public-page retrieval; no evasion or retries."""
    def __init__(self, browser):
        self.page = browser.new_page(locale="sv-SE")

    def navigate(self, url):
        response = self.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        if response is None or response.status != 200:
            raise ValueError(f"Unexpected HTTP response for {url}")
        actual = urlsplit(self.page.url)
        expected = urlsplit(url)
        if (actual.scheme, actual.netloc, actual.path.rstrip("/")) != (
                expected.scheme, expected.netloc, expected.path.rstrip("/")):
            raise ValueError(f"Unexpected redirect from {url} to {self.page.url}")
        if actual.query or actual.fragment:
            raise ValueError(f"Unexpected URL parameters: {self.page.url}")

    def standings(self, league):
        self.navigate(LEAGUE_URLS[league])
        self.page.get_by_role("tab", name="Tabell", exact=True).wait_for(timeout=20000)
        target = standings_url(self.page.content(), league)
        time.sleep(2)
        self.navigate(target)
        # Wait for the complete rendered table, not a fixed number of raw links.
        self.page.wait_for_function(
            """() => new Set(Array.from(document.querySelectorAll(
              '#tournament-table-tabs-and-content a.tableCellParticipant__name'))
              .map(a => a.getAttribute('href'))).size >= 32""", timeout=20000)
        time.sleep(2)
        return self.page.content()

    def roster(self, team):
        self.navigate(team["URL"])
        self.page.locator(".squad-table .lineupTable--hockey").first.wait_for(
            state="attached", timeout=20000)
        time.sleep(2)
        return self.page.content()


def output_files(out, records, replace):
    names = [(league, kind, f"{league}_{kind}_swe_nationality.csv")
             for league in LEAGUES for kind in ("players", "goalies")]
    if out.resolve().name == "ep":
        raise ValueError("Output must not be the EP directory")
    if out.exists() and not out.is_dir():
        raise ValueError("Output path is not a directory")
    if not replace and any((out / name).exists() for _, _, name in names):
        raise ValueError("One or more output files already exist; use --replace for candidate files")
    out.mkdir(parents=True, exist_ok=True)
    # Generate and validate all four files in a temporary directory first.
    with tempfile.TemporaryDirectory(prefix=".flashscore-", dir=out) as tmp:
        stage = Path(tmp)
        for league, kind, name in names:
            fields = (GOALIE_FIELDS if kind == "goalies" else PLAYER_FIELDS) + EXTRA_FIELDS
            rows = records[(league, kind)]
            rows.sort(key=lambda r: (norm(r["Player"]), r["FlashscorePlayerID"], r["Team"]))
            with (stage / name).open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields, quoting=csv.QUOTE_ALL)
                writer.writeheader()
                for n, row in enumerate(rows, 1):
                    writer.writerow(dict(row, **{"#": f"{n}."}))
        # Only candidate files are replaced; EP and SWE registers untouched.
        for _, _, name in names:
            (stage / name).replace(out / name)


def self_test():
    from html import escape
    from tempfile import TemporaryDirectory
    def cell(text):
        return f'<div class="lineupTable__cell">{escape(text)}</div>'
    def table(group, entries, goalie=False):
        labels = ["#", "Namn", "Ålder", "MS"] + (
            ["Rp%", "MMS", "STR"] if goalie else ["M", "A", "P"])
        header = '<div class="lineupTable__header">' + "".join(map(cell, labels)) + '</div>'
        def row(pid, name, country, number, stats):
            return ('<div class="lineupTable__row">' + cell(number)
                    + '<div class="lineupTable__cell lineupTable__cell--player">'
                    + f'<div class="lineupTable__cell--flag flag" title="{country}"></div>'
                    + f'<a class="lineupTable__cell--name" href="/spelare/x/{pid}/">{name}</a></div>'
                    + cell("21") + "".join(map(cell, stats)) + "</div>")
        return ('<div class="lineupTable lineupTable--hockey">'
                + f'<div class="lineupTable__title">{group}</div>' + header
                + "".join(row(*e) for e in entries) + "</div>")
    def fixture(league, name):
        groups = table("Målvakter", [("goalie01", "Test Erik", "Sverige", "30",
                                      ["10", "90.18", "2.74", "1"])], True)
        groups += table("Försvarare", [("pMie3crc", "Sandin-Pellikka Axel", "Sverige",
                                        "44", ["14", "4", "10", "14"])])
        groups += table("Anfallare", [("forward1", "Other Bob", "Kanada", "23",
                                        ["5", "1", "2", "3"])])
        group = '<div class="squad-table" id="league-test-table">' + groups + "</div>"
        return (f'<html><head><title>Ishockey: {name} - trupp</title></head><body>'
                f'<div class="filter__filter league-test">{league}</div>'
                '<div class="squad-table" id="overall-all-table">Ignored</div>'
                + group + group + '</body></html>')
    def standings_fixture(league, duplicate=False):
        first = ("Detroit Red Wings", "detroit-red-wings", "dnJdmCF0") if league == "NHL" else (
            "Grand Rapids Griffins", "grand-rapids-griffins", "UDgcaeMJ")
        entries = [first] + [(f"{league} Team {i}", f"{league.lower()}-team-{i}",
                              f"{league}{i:05d}") for i in range(1, 32)]
        links = "".join(f'<a class="tableCellParticipant__name" href="/lag/{slug}/{pid}/">{name}</a>'
                        for name, slug, pid in entries)
        return (f'<html><div class="container__heading"><div class="heading__name">{league}</div>'
                '<div class="heading__info">2026/2027</div></div>'
                f'<a role="tab" href="/ishockey/usa/{league.lower()}/tabellstallning">Tabell</a>'
                '<a href="/lag/frolunda/pAG4OqEE/">Unrelated favourite</a>'
                f'<div id="{STANDINGS_ID}">' + links + (links if duplicate else "") + "</div></html>")

    n, a_page = standings_fixture("NHL", True), standings_fixture("AHL")
    teams = discover_teams(lambda lg: n if lg == "NHL" else a_page)
    assert len(teams) == 64 and all(t["URL"].endswith("/trupp/") for t in teams)
    assert standings_url(n, "NHL") == LEAGUE_URLS["NHL"] + "tabellstallning"
    for broken in [n.replace("heading__name\">NHL", "heading__name\">AHL"),
                   n.replace("dnJdmCF0", "bad"),
                   n.replace("tableCellParticipant__name", "other"),
                   n.replace('href="/lag/nhl-team-1/NHL00001/"', 'href="/lag/nhl-team-1/NHL00002/"'),
                   n.replace('class="tableCellParticipant__name" href="/lag/nhl-team-1/NHL00001/"',
                             'class="other" href="/lag/nhl-team-1/NHL00001/"'),
                   n.replace("2026/2027", "2026/2028"),
                   a_page]:
        try:
            parse_standings(broken, "NHL")
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid standings accepted")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "Flashscore_team_urls.csv"
        write_team_links(path, teams)
        with path.open(newline="", encoding="utf-8") as f:
            saved = list(csv.DictReader(f))
        assert saved[:64] == teams and len(saved) == 66
        assert {r["URL"] for r in saved[64:]} == set(LEAGUE_URLS.values())
    print("PASS: dynamic discovery, 32+32, deduplication, wrong/incomplete standings, link CSV")
    det = next(t for t in teams if t["TeamID"] == "dnJdmCF0")
    gr = next(t for t in teams if t["TeamID"] == "UDgcaeMJ")
    a = parse_roster(fixture("NHL", det["Team"]), det)
    b = parse_roster(fixture("AHL", gr["Team"]), gr)
    assert len(a) == len(b) == 3
    assert {x["id"] for x in a if x["country"] == "Sverige"} == {"goalie01", "pMie3crc"}
    assert {x["id"] for x in a} == {x["id"] for x in b}
    print("PASS: NHL/AHL, correct league, duplicate HTML, Swedish filter, shared ID")
    goalie = convert(next(x for x in a if x["position"] == "G"), det, [])
    assert goalie["SV%"] == "0.9018" and goalie["GAA"] == "2.74"
    skater = convert(next(x for x in a if x["position"] == "D"), det, [])
    assert skater["P/GP"] == "1.00" and skater["Player"] == "Axel Sandin-Pellikka (D)"
    assert not skater["EPProfileURL"]
    print("PASS: goalie units, player names, P/GP, no unverified EP ID")
    # R5: real provider spellings/IDs from Vancouver, distinct EP candidates.
    ep_f = "https://www.eliteprospects.com/player/266336/elias-pettersson"
    ep_d = "https://www.eliteprospects.com/player/641020/elias-pettersson"
    ep = [dict(PlayerName="Elias Pettersson", Position="F", EPProfile=ep_f),
          dict(PlayerName="Elias Pettersson", Position="D", EPProfile=ep_d)]
    assert player_name("Pettersson Elias", "F", ep) == (
        "Elias Pettersson", "EP_NAME_POSITION_CANDIDATE", ep_f)
    assert player_name("Pettersson II. Elias", "D", ep) == (
        "Elias Pettersson", "EP_NAME_POSITION_CANDIDATE", ep_d)
    converted = []
    for raw, pos, pid, ref in [("Pettersson Elias", "F", "drys5cYA", ep_f),
                               ("Pettersson II. Elias", "D", "KOg07F90", ep_d)]:
        row = dict(id=pid, name=raw, position=pos, country="Sverige",
                   url=BASE_URL + "/spelare/pettersson-elias/" + pid + "/",
                   jersey="", age="", stats={"MS":"2","M":"0","A":"1","P":"1"})
        result = convert(row, {"Team":"Vancouver Canucks"}, ep)
        assert result["FlashscoreName"] == raw and result["Player"] == f"Elias Pettersson ({pos})"
        assert result["EPProfileCandidate"] == ref and not result["EPProfileURL"]
        converted.append(result)
    assert len({r["FlashscorePlayerID"] for r in converted}) == 2
    assert len({r["EPProfileCandidate"] for r in converted}) == 2
    # Never disambiguate by removing the marker if multiple candidates survive.
    assert player_name("Pettersson II. Elias", "D", ep + [
        dict(PlayerName="Elias Pettersson II.", Position="D", EPProfile="other")
    ])[1:] == ("AMBIGUOUS", "")
    assert player_name("Pettersson II. Elias", "D", [ep[0]])[1:] == (
        "FLASHSCORE_NAME_UNVERIFIED", "")
    assert player_name("Pettersson II. Elias", "D", [])[0] == "Elias Pettersson II."
    print("PASS: Vancouver same-name players, Roman marker, separate IDs and ambiguous names rejected")
    for broken in [fixture("AHL", det["Team"]), fixture("NHL", "Wrong team"),
                   fixture("NHL", det["Team"]).replace('title="Sverige"', 'title=""'),
                   fixture("NHL", det["Team"]).replace('>14</div>', '>99</div>')]:
        try:
            rows = parse_roster(broken, det)
            for x in rows:
                if x["country"] == "Sverige":
                    convert(x, det, [])
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid input accepted")
    print("PASS: rejects wrong league/team, missing nationality, inconsistent stats")
    with TemporaryDirectory() as tmp:
        records = defaultdict(list, {("NHL", "goalies"): [goalie], ("NHL", "players"): [skater]})
        out = Path(tmp) / "flashscore"
        output_files(out, records, False)
        assert len(list(out.glob("*.csv"))) == 4
        with (out / "NHL_players_swe_nationality.csv").open(newline="", encoding="utf-8") as f:
            r = csv.DictReader(f)
            assert r.fieldnames[:len(PLAYER_FIELDS)] == PLAYER_FIELDS
            assert next(r)["FlashscorePlayerID"] == "pMie3crc"
        try:
            output_files(out, records, False)
        except ValueError:
            pass
        else:
            raise AssertionError("Overwrote files without --replace")
    print("PASS: four compatible CSV schemas and overwrite protection")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html-dir", type=Path, default=DATA / "flashscore" / "html",
                        help="Saved HTML: NHL_standings.html, AHL_standings.html and LEAGUE_<TeamID>.html")
    parser.add_argument("--out-dir", type=Path, default=DATA / "flashscore",
                        help="Candidate files only; never use the EP directory")
    parser.add_argument("--ep-profiles", type=Path, default=DATA / "ep" / "EP_profiles.csv",
                        help="Optional existing EP names for unverified matching candidates")
    parser.add_argument("--fetch", action="store_true", help="Render public pages with Chromium, only with permission")
    parser.add_argument("--permission-confirmed", action="store_true",
                        help="Confirm explicit permission from Flashscore for automated retrieval")
    parser.add_argument("--team-id", action="append", help="Restrict pilot to exact TeamID; requires --dry-run")
    parser.add_argument("--dry-run", action="store_true", help="Parse/test only; write no outputs")
    parser.add_argument("--replace", action="store_true", help="Replace previous candidate outputs")
    parser.add_argument("--discover-only", action="store_true",
                        help="Find 32+32 teams only; skip player pages")
    parser.add_argument("--self-test", action="store_true", help="Run offline fixtures and exit")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.fetch and not args.permission_confirmed:
        parser.error("--fetch requires --permission-confirmed (Flashscore authorization)")
    if args.team_id and args.discover_only:
        parser.error("--discover-only cannot be combined with --team-id")
    if args.team_id and not args.dry_run:
        parser.error("Partial team selection requires --dry-run")
    if args.out_dir.resolve() == args.ep_profiles.resolve().parent or args.out_dir.resolve().name == "ep":
        parser.error("Output must be separate from existing EP data")
    playwright = browser = None
    try:
        if args.fetch:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError as exc:
                raise ValueError("Install playwright and Chromium for authorized --fetch") from exc
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch()
            pages = RenderedPages(browser)
            get_standings, get_roster = pages.standings, pages.roster
        else:
            def get_standings(lg):
                return (args.html_dir / f"{lg}_standings.html").read_text(encoding="utf-8-sig")
            def get_roster(t):
                return (args.html_dir / f"{t['League']}_{t['TeamID']}.html").read_text(encoding="utf-8-sig")
        teams = discover_teams(get_standings)
        team_path = args.out_dir / "Flashscore_team_urls.csv"
        if not args.dry_run and team_path.exists() and not args.replace:
            raise ValueError("Team link CSV already exists; use --replace for candidate files")
        if args.discover_only:
            for t in teams:
                print(t["League"], t["Team"], t["URL"])
            if args.dry_run:
                print("DRY RUN — no files written")
            else:
                write_team_links(team_path, teams)
                print("Team links written to", team_path)
            return 0
        if args.team_id:
            teams = [t for t in teams if t["TeamID"] in args.team_id]
            if {t["TeamID"] for t in teams} != set(args.team_id):
                raise ValueError("Unknown --team-id")
        profiles = load_profiles(args.ep_profiles)
        print(f"Teams: {len(teams)}; EP reference names: {len(profiles)}")
        records = defaultdict(list)
        nationalities = defaultdict(set)
        positions = defaultdict(set)
        appearances = defaultdict(set)
        for t in teams:
            try:
                page = get_roster(t)
                rows = parse_roster(page, t)
                swedes = [r for r in rows if r["country"].casefold() == "sverige"]
                for r in rows:
                    nationalities[r["id"]].add(r["country"].casefold())
                    positions[r["id"]].add(r["position"])
                for row in swedes:
                    kind = "goalies" if row["position"] == "G" else "players"
                    records[(t["League"], kind)].append(convert(row, t, profiles))
                    appearances[row["id"]].add((t["League"], t["Team"]))
                print(f"{t['League']} {t['Team']}: {len(swedes)} SWE / {len(rows)} players", flush=True)
            except (OSError, ValueError, KeyError) as exc:
                raise ValueError(f"{t['League']} {t['Team']}: {exc}") from exc
        conflicts = [pid for pid, cs in nationalities.items() if len(cs) != 1]
        conflicts += [pid for pid, ps in positions.items() if len(ps) != 1]
        if conflicts:
            raise ValueError(f"Conflicting cross-team nationalities/positions: {sorted(set(conflicts))}")
        for league in LEAGUES:
            for kind in ("players", "goalies"):
                data = records[(league, kind)]
                print(f"{league}_{kind}: {len(data)} team rows / {len({r['FlashscorePlayerID'] for r in data})} unique IDs")
        print("Unique Swedish Flashscore IDs:", len(appearances))
        print("Both leagues:", sum(len({lg for lg, team in s}) == 2 for s in appearances.values()))
        print("Multiple teams in same league:", sum(any(sum(lg == x for lg, _ in s) > 1 for x in LEAGUES) for s in appearances.values()))
        if args.dry_run:
            print("DRY RUN — no files written")
        else:
            if not appearances or any(not records[(lg, kind)] for lg in LEAGUES for kind in ("players", "goalies")):
                raise ValueError("Unexpected empty Swedish output group")
            output_files(args.out_dir, records, args.replace)
            write_team_links(team_path, teams)
            print("Four candidate files and current team links written to", args.out_dir)
    except Exception as exc:
        # Includes browser timeouts and navigation errors; no automatic retry.
        print(f"ERROR: {exc}; no production files changed", file=sys.stderr)
        return 2
    finally:
        if browser is not None:
            browser.close()
        if playwright is not None:
            playwright.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

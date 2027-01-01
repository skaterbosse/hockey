"""Offline R7: complete snapshots, persistent identities and daily integration."""
import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from mergeFlashscoreSwedes import merge, load_snapshot, FS
from getFlashscoreSwedes import LEAGUES, LEAGUE_URLS
from swedish_registry import FIELDS, Registry, read
import getGamePlayerStats as stats

AS_OF = date(2027, 1, 2)
HERE = Path(__file__).resolve().parent
PLAYER_FIELDS = [FS, "FlashscoreProfileURL", "FlashscoreName", "Nationality", "Position", "Team", "Age"]
EP_FIELDS = ["PlayerName", "Position", "EPPlayerID", "EPProfile"]


def write(path, fields, rows, delimiter=","):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def roster(fid, name, position, team, age="24"):
    return {FS: fid, "FlashscoreProfileURL": f"https://www.flashscore.se/spelare/player/{fid}/",
            "FlashscoreName": name, "Nationality": "SWE", "Position": position, "Team": team, "Age": age}


def registered(name, ep, position, league, team, **kw):
    r = dict.fromkeys(FIELDS, "")
    r.update(Name=name, Nationality="SWE", EliteProspectsPlayerID=ep, Position=position,
             LastLeague=league, LastTeam=team, LastTeamSource="GAME", LastGameDate="2026-12-30",
             LastGameID="1234", LastUpdated="2026-12-31", IdentitySource="EXISTING_REGISTER_ID")
    r.update(kw)
    return r


class DailyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snapshot = self.root / "snapshot"
        self.snapshot.mkdir()
        self.registry = self.root / "SWE_players.csv"
        self.ep = self.root / "EP_profiles.csv"
        self.team = {"NHL": "Vancouver Canucks", "AHL": "Grand Rapids Griffins"}
        self.links = []
        for lg in LEAGUES:
            for n in range(32):
                tid = f"{lg}{n:05}"
                self.links.append(dict(League=lg, Team=self.team[lg] if n == 0 else f"{lg} Team {n}",
                                       TeamID=tid, URL=f"https://www.flashscore.se/lag/test-{n}/{tid}/trupp/"))
            self.links.append(dict(League=lg, Team="", TeamID="", URL=LEAGUE_URLS[lg]))
        write(self.snapshot / "Flashscore_team_urls.csv", ["League", "Team", "TeamID", "URL"], self.links)
        self.records = {
            ("NHL", "players"): [roster("drys5cYA", "Pettersson Elias", "F", self.team["NHL"]),
                                 roster("KOg07F90", "Pettersson II. Elias", "D", self.team["NHL"])],
            ("NHL", "goalies"): [roster("goalie01", "Goaltender Erik", "G", self.team["NHL"])],
            ("AHL", "players"): [roster("player01", "Skater Erik", "F", self.team["AHL"])],
            ("AHL", "goalies"): [roster("goalie02", "Goaltender Lars", "G", self.team["AHL"])],
        }
        self.rows = [
            registered("Elias Pettersson", "266336", "F", "NHL", self.team["NHL"], NHLPlayerID="1",
                       NHLJerseyNumber="40", NHLJerseyDate="2026-12-30"),
            registered("Elias Pettersson", "641020", "D", "NHL", self.team["NHL"], NHLPlayerID="2"),
            registered("Erik Goaltender", "3", "G", "NHL", self.team["NHL"]),
            registered("Erik Skater", "4", "F", "AHL", self.team["AHL"]),
            registered("Lars Goaltender", "5", "G", "AHL", self.team["AHL"]),
            registered("Absent Swede", "6", "D", "AHL", self.team["AHL"]),
        ]
        self.profiles = [dict(PlayerName=r["Name"], Position=r["Position"], EPPlayerID=r["EliteProspectsPlayerID"],
                              EPProfile=f"https://www.eliteprospects.com/player/{r['EliteProspectsPlayerID']}/test")
                         for r in self.rows]
        write(self.ep, EP_FIELDS, self.profiles)
        write(self.registry, FIELDS, self.rows, ";")
        self.save_snapshot()

    def save_snapshot(self):
        for (lg, kind), rows in self.records.items():
            write(self.snapshot / f"{lg}_{kind}_swe_nationality.csv", PLAYER_FIELDS, rows)

    def run_merge(self, apply=True):
        return merge(self.snapshot, self.registry, self.ep, AS_OF, apply)

    def test_existing_fields_and_same_name_and_idempotence(self):
        before = self.registry.read_bytes()
        self.assertEqual(self.run_merge(False), (5, 0, 0))
        self.assertEqual(before, self.registry.read_bytes())
        self.assertEqual(self.run_merge(), (5, 0, 0))
        rows = read(self.registry)
        self.assertEqual([{k: r[k] for k in FIELDS} for r in rows], self.rows)
        self.assertEqual([r[FS] for r in rows], ["drys5cYA", "KOg07F90", "goalie01", "player01", "goalie02", ""])
        after = self.registry.read_bytes()
        self.assertEqual(self.run_merge(), (0, 0, 0))
        self.assertEqual(after, self.registry.read_bytes())

    def test_new_without_ep_and_dual_league(self):
        self.records["NHL", "players"].append(roster("new00001", "Newman Nils", "F", self.team["NHL"]))
        self.records["AHL", "players"].append(roster("new00002", "Newman Sven", "D", self.team["AHL"]))
        self.records["NHL", "players"].append(roster("new00002", "Newman Sven", "D", self.team["NHL"]))
        self.save_snapshot()
        self.assertEqual(self.run_merge(), (5, 2, 0))
        rows = {r[FS]: r for r in read(self.registry) if r[FS]}
        for fid in ("new00001", "new00002"):
            for field in ("EliteProspectsPlayerID", "NHLPlayerID", "AHLPlayerID", "BirthDate", "BirthYear",
                          "LastGameDate", "LastGameID", "NHLJerseyNumber", "AHLJerseyNumber"):
                self.assertEqual(rows[fid][field], "")
        self.assertEqual(rows["new00001"]["LastTeamSource"], "")
        self.assertEqual(rows["new00001"]["LastLeague"], "")
        self.assertEqual(rows["new00001"]["LastTeam"], "")
        self.assertEqual(rows["new00002"]["LastLeague"], "")
        self.assertEqual(rows["new00002"]["LastTeam"], "")
        # A first official NHL match binds the already-existing new identity.
        reg = Registry(self.registry)
        row = dict(League="NHL", PlayerID="99", Name="Nils Newman", Position="F",
                   Role="skater", Date="2027-01-03", GameID="100", Team=self.team["NHL"],
                   TeamCode="VAN", JerseyNumber="24", TimeOnIce="13:22")
        profile = dict(playerId=99, firstName={"default":"Nils"}, lastName={"default":"Newman"},
                       birthCountry="SWE", birthDate="2002-05-01", position="C")
        with patch.object(stats, "fetch", return_value=profile):
            match = stats.observe_identity(reg, row, ({}, {}, {}), True, {})
        self.assertIsNotNone(match)
        self.assertEqual(match[FS], "new00001")
        self.assertEqual(match["NHLPlayerID"], "99")
        self.assertEqual(match["EliteProspectsPlayerID"], "")
        self.assertEqual(row["Nationality"], "SWE")
        self.assertEqual(match["LastLeague"], "NHL")
        self.assertEqual(match["LastTeam"], self.team["NHL"])
        self.assertEqual(match["LastTeamSource"], "GAME")
        reg.save()
        self.assertEqual(next(r for r in read(self.registry) if r[FS]=="new00001")["NHLJerseyNumber"], "24")

    def test_age_and_team_conflict(self):
        self.rows[0]["BirthDate"] = "1995-01-01"
        self.rows[3]["LastTeam"] = "Other Club"
        write(self.registry, FIELDS, self.rows, ";")
        self.assertEqual(self.run_merge(), (3, 0, 2))
        rows = read(self.registry)
        self.assertFalse(rows[0][FS])
        self.assertFalse(rows[3][FS])

    def test_partial_or_malformed_never_writes(self):
        before = self.registry.read_bytes()
        write(self.snapshot / "Flashscore_team_urls.csv", ["League", "Team", "TeamID", "URL"], self.links[:-1])
        with self.assertRaises(ValueError):
            self.run_merge()
        self.assertEqual(before, self.registry.read_bytes())

    def test_missing_group_never_writes(self):
        before = self.registry.read_bytes()
        (self.snapshot / "AHL_goalies_swe_nationality.csv").unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_merge()
        self.assertEqual(before, self.registry.read_bytes())

    def test_duplicate_source_ids_for_same_person(self):
        self.records["NHL", "players"].append(roster("copy0001", "Pettersson Elias", "F", self.team["NHL"]))
        self.save_snapshot()
        self.assertEqual(self.run_merge(), (4, 0, 2))
        self.assertFalse(read(self.registry)[0][FS])

    def test_duplicate_new_name_or_existing_name_never_added(self):
        self.records["NHL", "players"].extend([
            roster("new00001", "Newman Erik", "D", self.team["NHL"]),
            roster("new00002", "Newman Erik", "F", self.team["NHL"]),
            roster("new00003", "Goaltender Lars", "F", self.team["NHL"]),
        ])
        self.save_snapshot()
        self.assertEqual(self.run_merge(), (5, 0, 3))
        self.assertEqual(len(read(self.registry)), len(self.rows))

    def test_known_id_not_reassigned(self):
        self.run_merge()
        self.records["NHL", "players"][0] = roster("copy0001", "Pettersson Elias", "F", self.team["NHL"])
        self.save_snapshot()
        before = self.registry.read_bytes()
        self.assertEqual(self.run_merge(), (0, 0, 1))
        self.assertEqual(before, self.registry.read_bytes())

    def test_roster_transfer_and_disappearance_preserve_permanent_register(self):
        self.run_merge()
        before = self.registry.read_bytes()
        # The forward now only appears in AHL and the defenceman is absent.
        # Keep some other NHL skater in the complete candidate group.
        self.records["NHL", "players"] = [
            roster("player01", "Skater Erik", "F", self.team["NHL"])]
        self.records["AHL", "players"].append(
            roster("drys5cYA", "Pettersson Elias", "F", self.team["AHL"]))
        self.save_snapshot()
        self.assertEqual(self.run_merge(), (0, 0, 0))
        self.assertEqual(before, self.registry.read_bytes())
        rows = read(self.registry)
        self.assertEqual(rows[0]["LastLeague"], "NHL")
        self.assertEqual(rows[0]["Nationality"], "SWE")
        self.assertEqual(rows[1][FS], "KOg07F90")

    def test_duplicate_flashscore_id_in_register_rejected(self):
        self.run_merge()
        rows = read(self.registry)
        rows[1][FS] = rows[0][FS]
        write(self.registry, FIELDS + [FS], rows, ";")
        before = self.registry.read_bytes()
        with self.assertRaises(ValueError):
            self.run_merge()
        with self.assertRaises(ValueError):
            Registry(self.registry)
        self.assertEqual(before, self.registry.read_bytes())

    def test_later_ep_seed_does_not_duplicate_source_only_player(self):
        self.records["NHL", "players"].append(roster("new00001", "Newman Nils", "F", self.team["NHL"]))
        self.save_snapshot()
        self.run_merge()
        self.profiles.append(dict(PlayerName="Nils Newman", Position="F", EPPlayerID="9898",
                                  EPProfile="https://www.eliteprospects.com/player/9898/test"))
        write(self.ep, EP_FIELDS, self.profiles)
        for lg in LEAGUES:
            for kind in ("players", "goalies"):
                write(self.root / f"{lg}_{kind}_swe_nationality.csv", ["EPProfileURL", "Team"], [])
        r = Registry(self.registry)
        n = len(r.rows)
        r.seed(self.root)
        self.assertEqual(len(r.rows), n)
        self.assertFalse(next(x for x in r.rows if x[FS]=="new00001")["EliteProspectsPlayerID"])

    def test_workflow_daily_only_preserves_publish(self):
        workflow = (HERE.parents[1] / ".github/workflows/StatsByDate.yml").read_text()
        refresh = workflow.split("- name: Refresh Swedish players from Flashscore", 1)[1].split("- name:", 1)[0]
        self.assertIn("steps.schedule.outputs.mode == 'daily' && vars.FLASHSCORE_DAILY_ENABLED == 'true'", refresh)
        self.assertIn("continue-on-error: true", refresh)
        self.assertIn("set -euo pipefail", refresh)
        self.assertIn('timeout 600s', refresh)
        self.assertLess(refresh.index("getFlashscoreSwedes.py"), refresh.index("mergeFlashscoreSwedes.py"))
        self.assertIn("--apply", refresh)
        self.assertLess(workflow.index("Revalidate quality after recovery"), workflow.index("Refresh Swedish players"))
        self.assertLess(workflow.index("Refresh Swedish players"), workflow.index("Commit and push rolling data"))
        self.assertIn('group: statsbydate-publish', workflow)
        self.assertIn("SWE_players.csv", (HERE / "publishStatsByDate.py").read_text())


if __name__ == "__main__":
    unittest.main()

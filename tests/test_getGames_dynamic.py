#!/usr/bin/env python3
"""Offline regression tests for dynamic and hybrid getGames. No HTTP traffic."""
import csv
import html
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/getGames.py"
spec = importlib.util.spec_from_file_location("getGames_dynamic", SCRIPT)
gg = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gg
spec.loader.exec_module(gg)

DATE = "2026-12-30"
def game(name, sid, n, host="", result_link=""):
    return gg.Game(DATE, "19:00", name, f"{gg.BASE_URL}/ScheduleAndResults/Overview/{sid}",
                   host, f"Home {n}", f"Away {n}", "", result_link, "Arena")

def row(name, sid, admin="", scope="", region="", district="", volume=0):
    return {"SerieName": name, "SerieLink": f"{gg.BASE_URL}/ScheduleAndResults/Schedule/{sid}",
            "SerieId": str(sid), "AdminHost": admin, "Scope": scope,
            "Region": region, "District": district, "Matchrader_manadsfiler": str(volume)}

def make_html(games):
    groups = {}
    for g in games:
        groups.setdefault((g.series_name, g.series_link), []).append(g)
    parts = ["<table>"]
    for (name, link), group in groups.items():
        parts.append(f'<tr><td class="tdNormal" colspan="5"><a href="{html.escape(link)}">{html.escape(name)}</a></td></tr>')
        for g in group:
            result_html = html.escape(g.result)
            if g.result_link:
                result_html = f'<a onclick="openonlinewindow(\'{html.escape(g.result_link)}\')">{result_html}</a>'
            parts.append(f'<tr><td>{html.escape(g.time)}</td><td>{html.escape(g.home_team)} - {html.escape(g.away_team)}</td>'
                         f'<td>{result_html}</td><td>{html.escape(g.arena)}</td><td></td></tr>')
    parts.append("</table>")
    return "".join(parts)

def run_fill(master, pages, planner):
    visited = []
    def fetch(date, code, test_dir, offline_only, debug):
        visited.append(code)
        return make_html(pages.get(code, []))
    with patch.object(gg, "load_html", side_effect=fetch), redirect_stderr(io.StringIO()):
        gg.fill_admin_hosts_for_date(DATE, master, None, False, False, planner)
    return visited

class DeepOrderTest(unittest.TestCase):
    def test_exact_identity_and_aliases(self):
        p = gg.DeepOrderPlanner([
            row("SHL", 1, gg.ADMIN_HOSTS["90"], volume=100),
            row("A", 2, scope="Distrikt", district="Dalarnas Ishockeyförbund", volume=10),
            row("B", 3, scope="Regional", region="Region Öst"),
            row("C", 4, scope="Nationell"),
            row("Group 1", 5, gg.ADMIN_HOSTS["93"]),
            row("Group 2", 5, gg.ADMIN_HOSTS["96"]),
        ])
        self.assertEqual(p.predict("SHL", "/ScheduleAndResults/Overview/1?x=y"), "90")
        self.assertEqual(p.predict("A", "/ScheduleAndResults/Overview/2"), "3")
        self.assertEqual(p.predict("B", "/ScheduleAndResults/Overview/3"), "95")
        self.assertEqual(p.predict("C", "/ScheduleAndResults/Overview/4"), "90")
        self.assertEqual(p.predict("New, Skånes Ishockeyförbund", ""), "13")
        self.assertEqual(p.predict("Group 1", "/ScheduleAndResults/Overview/5"), "93")
        self.assertEqual(p.predict("Group 2", "/ScheduleAndResults/Overview/5"), "96")
        self.assertEqual(p.predict("Group 3", "/ScheduleAndResults/Overview/5"), "")

    def test_daily_sort_and_all_hosts_kept(self):
        p = gg.DeepOrderPlanner([row("SHL", 1, gg.ADMIN_HOSTS["90"], volume=10)])
        games = [game("SHL", 1, 0), game("SHL", 1, 1),
                 game("Region Norr", 2, 2), game("Unknown", 3, 3)]
        order, counts = p.plan(games)
        codes = [code for _, code in order]
        self.assertEqual(codes[:2], ["90", "96"])
        self.assertEqual(counts[""], 1)
        self.assertEqual(len(codes), 28)
        self.assertEqual(set(codes), set(gg.ADMIN_HOSTS))
        self.assertTrue(all(not g.admin_host for g in games))

    def test_early_stop_and_legacy_compatibility(self):
        a = game("SHL", 1, 0)
        b = game("Region Norr", 2, 1)
        c = game("SHL", 1, 2)
        p = gg.DeepOrderPlanner([row("SHL", 1, gg.ADMIN_HOSTS["90"])])
        pages = {"90":[a,c], "96":[b]}
        new = [replace(g) for g in (a,b,c)]
        old = [replace(g) for g in (a,b,c)]
        self.assertEqual(run_fill(new, pages, p), ["90","96"])
        self.assertEqual(run_fill(old, pages, None), [code for _,code in gg.ADMIN_FETCH_ORDER[:12]])
        self.assertEqual([g.admin_host for g in new], [g.admin_host for g in old])
        self.assertTrue(all(g.iterations_total == 2 for g in new))
        self.assertTrue(all(len(g.to_line().split(";")) == 13 for g in new))
        self.assertTrue(all(g.iterations_total == 12 for g in old))

    def test_wrong_prediction_cannot_assign_host(self):
        a = game("SHL", 1, 0)
        p = gg.DeepOrderPlanner([row("SHL", 1, gg.ADMIN_HOSTS["90"])])
        games = [replace(a)]
        visited = run_fill(games, {"7":[a]}, p)
        self.assertEqual(visited[0], "90")
        self.assertIn("7", visited)
        self.assertEqual(games[0].admin_host, gg.ADMIN_HOSTS["7"])
        self.assertEqual(len(visited), len(set(visited)))

    def test_unmatched_and_empty_day(self):
        a = game("Unknown", 3, 0)
        p = gg.DeepOrderPlanner()
        games = [replace(a)]
        self.assertEqual(len(run_fill(games, {}, p)), 28)
        self.assertFalse(games[0].admin_host)
        self.assertEqual(len(games), 1)
        self.assertEqual(run_fill([], {}, p), [])

    def test_same_teams_time_arena_different_series(self):
        a = game("A, Stockholms Ishockeyförbund", 1, 0)
        b = replace(a, series_name="B, Region Norr", series_link="/ScheduleAndResults/Overview/2")
        games = [replace(a), replace(b)]
        p = gg.DeepOrderPlanner()
        run_fill(games, {"15":[a],"96":[b]}, p)
        self.assertEqual([g.admin_host for g in games], [gg.ADMIN_HOSTS["15"], gg.ADMIN_HOSTS["96"]])
        self.assertFalse(gg.dynamic_match(a, b))

    def test_match_id_conflicts_and_endpoint_variants(self):
        a = game("A", 1, 0, result_link="/Game/Events/123")
        b = replace(a, result_link="/Game/Events/124")
        c = replace(a, result_link="/Game/Live/123?foo=bar", time="")
        self.assertFalse(gg.dynamic_match(a,b))
        self.assertTrue(gg.dynamic_match(a,c))

    def test_missing_and_malformed_catalog(self):
        with tempfile.TemporaryDirectory() as d, redirect_stderr(io.StringIO()):
            path = Path(d)/"catalog.csv"
            p = gg.DeepOrderPlanner.load(path)
            self.assertEqual(p.predict("U16, Region Syd", ""), "93")
            path.write_text("invalid;column\n1;2\n")
            p = gg.DeepOrderPlanner.load(path)
            self.assertEqual(p.predict("U16, Region Syd", ""), "93")

    def test_shallow_and_single_admin_do_not_use_planner(self):
        a = game("SHL", 1, 0)
        with tempfile.TemporaryDirectory() as d, redirect_stderr(io.StringIO()):
            out = Path(d)/"out.csv"
            with patch.object(gg, "init_logger"), patch.object(gg, "load_html", return_value=make_html([a])) as fetch, patch.object(gg.DeepOrderPlanner,"load",side_effect=AssertionError("unexpected planner use")):
                args = ["-sd",DATE,"-f",str(out),"--deep-order","dynamic"]
                self.assertEqual(gg.main(args + ["-sh"]), 0)
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual(out.read_text().split(";")[4], "")
                fetch.reset_mock()
                self.assertEqual(gg.main(args + ["-ah","90"]), 0)
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual(out.read_text().split(";")[4], gg.ADMIN_HOSTS["90"])

    def test_hybrid_reuses_only_confirmed_catalogue_hosts(self):
        p = gg.DeepOrderPlanner([
            row("SHL", 1, gg.ADMIN_HOSTS["90"]),
            row("Unverified, Region Norr", 2, scope="Regional", region="Region Norr"),
            row("Group A", 3, gg.ADMIN_HOSTS["93"]),
        ])
        known = replace(game("SHL",1,0), date="2026-12-29")
        unknown = replace(game("Unverified, Region Norr",2,1), date="2026-12-29")
        sibling = replace(game("Group B",3,2), date="2026-12-29")
        with redirect_stderr(io.StringIO()):
            gg.reuse_confirmed_hosts({"2026-12-29":[known,unknown,sibling]}, DATE,p)
        self.assertEqual(known.admin_host,gg.ADMIN_HOSTS["90"])
        self.assertEqual(p.predict(unknown.series_name,unknown.series_link),"96")
        self.assertEqual(p.predict(sibling.series_name,sibling.series_link),"93")
        self.assertFalse(unknown.admin_host)
        self.assertFalse(sibling.admin_host)
        self.assertIsNone(known.iteration_fetched)
        self.assertIsNone(known.iterations_total)
        self.assertEqual(len(known.to_line().split(";")),13)

    def test_hybrid_uses_fresh_verified_host_for_past_and_future(self):
        verified = game("New series",4,0,gg.ADMIN_HOSTS["13"])
        unresolved_today = game("Unresolved today",6,2)
        past = replace(verified,date="2026-12-29",admin_host="")
        future = replace(verified,date="2026-12-31",admin_host="")
        unknown = replace(unresolved_today,date="2026-12-31")
        p = gg.DeepOrderPlanner([row("Unresolved today",6,gg.ADMIN_HOSTS["90"])])
        with redirect_stderr(io.StringIO()):
            gg.reuse_confirmed_hosts({DATE:[verified,unresolved_today],
                          past.date:[past],future.date:[future,unknown]},DATE,p)
        self.assertEqual(past.admin_host,verified.admin_host)
        self.assertEqual(future.admin_host,verified.admin_host)
        self.assertFalse(unresolved_today.admin_host)
        self.assertEqual(unknown.admin_host,gg.ADMIN_HOSTS["90"])

    def test_hybrid_conflict_does_not_guess(self):
        p=gg.DeepOrderPlanner([row("Series",1,gg.ADMIN_HOSTS["90"])])
        verified=game("Series",1,0,gg.ADMIN_HOSTS["93"])
        future=replace(verified,date="2026-12-31",admin_host="")
        with redirect_stderr(io.StringIO()) as logs:
            gg.reuse_confirmed_hosts({DATE:[verified],future.date:[future]},DATE,p)
        self.assertFalse(future.admin_host)
        self.assertIn("reason=conflict",logs.getvalue())
        self.assertEqual(verified.admin_host,gg.ADMIN_HOSTS["93"])

    def test_linkless_exact_unique_and_ambiguous_names(self):
        a=row("Unique",0,gg.ADMIN_HOSTS["15"])
        b=row("Ambiguous",0,gg.ADMIN_HOSTS["13"])
        c=row("Ambiguous",0,gg.ADMIN_HOSTS["17"])
        d=row("Newly verified",0)
        for r in (a,b,c,d):
            r.update(SerieLink="",SerieId="")
        linked=row("Linked only",8,gg.ADMIN_HOSTS["90"])
        p=gg.DeepOrderPlanner([a,b,c,d,linked])
        today=replace(game("Newly verified",0,0,gg.ADMIN_HOSTS["93"]),series_link="")
        future=[replace(game(name,0,i),date="2026-12-31",series_link="")
                for i,name in enumerate(("Unique","Ambiguous","Newly verified","Linked only"))]
        with redirect_stderr(io.StringIO()):
            gg.reuse_confirmed_hosts({DATE:[today],"2026-12-31":future},DATE,p)
        self.assertEqual([g.admin_host for g in future],
                         [gg.ADMIN_HOSTS["15"],"",gg.ADMIN_HOSTS["93"],""])

    def test_hybrid_cli_only_requests_deep_date(self):
        days=("2026-12-29",DATE,"2026-12-31")
        new=game("New, Region Norr",4,0)
        known=game("SHL",1,1)
        unresolved=game("Unverified, Region Syd",5,2)
        visits=[]
        def fetch(day,code,*args):
            visits.append((day,code))
            if code=="null":
                return make_html([replace(g,date=day) for g in (new,known,unresolved)])
            if code=="96": return make_html([replace(new,date=day)])
            if code=="90": return make_html([replace(known,date=day)])
            if code=="93": return make_html([replace(unresolved,date=day)])
            return make_html([])
        p=gg.DeepOrderPlanner([row("SHL",1,gg.ADMIN_HOSTS["90"])])
        with tempfile.TemporaryDirectory() as d, redirect_stderr(io.StringIO()):
            out=Path(d)/"out.csv"
            with patch.object(gg,"init_logger"),patch.object(gg,"load_html",side_effect=fetch),patch.object(gg.DeepOrderPlanner,"load",return_value=p):
                rc=gg.main(["-sd",days[0],"-ed",days[-1],"-f",str(out),"--deep-order","dynamic","--deep-date",DATE])
                self.assertEqual(rc,0)
            rows=list(csv.reader(out.read_text().splitlines(),delimiter=";"))
        self.assertEqual(len(rows),9)
        self.assertEqual([d for d,c in visits if c=="null"],list(days))
        self.assertTrue(all(d==DATE for d,c in visits if c!="null"))
        self.assertEqual(len(visits),6)
        self.assertTrue(all(r[4] for r in rows))
        self.assertTrue(all((r[10] and r[11]) if r[0]==DATE else (not r[10] and not r[11]) for r in rows))

    def test_hybrid_deep_date_outside_window(self):
        a=game("SHL",1,0)
        p=gg.DeepOrderPlanner([row("SHL",1,gg.ADMIN_HOSTS["90"])])
        with tempfile.TemporaryDirectory() as d, redirect_stderr(io.StringIO()):
            out=Path(d)/"out.csv"
            with patch.object(gg,"init_logger"),patch.object(gg,"load_html",return_value=make_html([a])) as fetch,patch.object(gg.DeepOrderPlanner,"load",return_value=p):
                self.assertEqual(gg.main(["-sd",DATE,"-f",str(out),"--deep-date","2026-12-31"]),0)
                self.assertEqual(fetch.call_count,1)
            self.assertEqual(out.read_text().split(";")[4],gg.ADMIN_HOSTS["90"])

    def test_actual_http_attempt_counter(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def read(self): return b"html"
        gg.FETCH_STATS.clear()
        fake_certifi = types.SimpleNamespace(where=lambda: "unused")
        with patch.dict(sys.modules, {"certifi":fake_certifi}), patch("ssl.create_default_context"), patch.object(gg.urllib.request, "urlopen", side_effect=[OSError("temporary"),Response()]), redirect_stderr(io.StringIO()):
            self.assertEqual(gg.fetch_online_html(DATE, "90"), "html")
        self.assertEqual(gg.FETCH_STATS, {"attempts":2, "success":1, "failed":1})

if __name__ == "__main__":
    unittest.main(verbosity=2)

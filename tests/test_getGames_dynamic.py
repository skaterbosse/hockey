#!/usr/bin/env python3
"""Offline regression tests for dynamic getGames deep order. No HTTP traffic."""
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

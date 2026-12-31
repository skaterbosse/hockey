"""Organizer precedence; no competition ID or cup name exemption."""
import csv
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0,str(SCRIPTS))
from updateHockeySeriesCatalog import (
    classify, row_authority, set_scope, inherit_authority, FIELDS
)


def item(sid="987654", name="Internationell U16 Cup, Göteborgs Ishockeyförbund",
         host="", scope="Internationell", region="", district="", reason="Tävlingsnamn"):
    return {**dict.fromkeys(FIELDS,""),"SerieId":sid,
        "SerieLink":f"https://stats.swehockey.se/ScheduleAndResults/Overview/{sid}",
        "SerieName":name,"AdminHost":host,"Scope":scope,"Region":region,"District":district,
        "AgeGroup":"U16 flick","AgeRank":"76","Rank":str(
            {"Internationell":4,"Nationell":3,"Regional":2,"Distrikt":1,"Oklassificerat":0}[scope]*1000000+7630),
        "Classification":reason,"Matchrader_manadsfiler":"9","Matchrader_senaste_fonster":"9",
        "ForstaDatum":"2027-01-02","SistaDatum":"2027-01-03"}


def write_csv(path, fields, rows):
    with path.open("w",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=fields,delimiter=";")
        writer.writeheader()
        writer.writerows(rows)


class Tests(unittest.TestCase):
    def assert_scope(self,name,host,scope,rows=()):
        result=classify(name,host,rows,{})
        self.assertEqual(result["Scope"],scope,(name,host,result))
        return result

    def test_new_cup_uses_any_district_organiser(self):
        for host,region in [("Göteborgs Ishockeyförbund","Region Syd"),
                            ("Dalanas Ishockeyförbund","Region Väst"),
                            ("Upplands Ishockeyförbund","Region Öst"),
                            ("Norrbottens Ishockeyförbund","Region Norr")]:
            for name in ("International U16 Cup","Nationell U16 Cup","Grupp 1"):
                with self.subTest(host=host,name=name):
                    self.assertEqual(self.assert_scope(name,host,"Distrikt")["Region"],region)
        foreign=[{"home_team":"Vålerenga","away_team":"Frölunda HC"}]
        self.assert_scope("Internationell U16 Cup, Göteborgs Ishockeyförbund","","Distrikt",foreign)

    def test_host_precedes_name_suffix(self):
        self.assert_scope("Cup, Göteborgs Ishockeyförbund","Region Syd","Regional")
        self.assert_scope("Cup, Region Syd","Svenska Ishockeyförbundet","Nationell")
        self.assert_scope("Cup, Svenska Ishockeyförbundet","Göteborgs Ishockeyförbund","Distrikt")

    def test_real_international_and_national(self):
        self.assert_scope("JVM","Svenska Ishockeyförbundet","Internationell")
        self.assert_scope("U20 5-Nations","","Internationell")
        self.assert_scope("Lidl Hockey Games","","Internationell")
        self.assert_scope("SHL","","Nationell")
        self.assert_scope("International Youth Cup","","Oklassificerat")

    def test_district_representatives_and_tvp(self):
        reps=[{"home_club_list":"Småland","away_club_list":"Göteborg"}]
        result=self.assert_scope("Distriktslag U16","Göteborgs Ishockeyförbund","Regional",reps)
        self.assertEqual(result["Region"],"Region Syd")
        self.assert_scope("TVP Förberedande Grupp A","Göteborgs Ishockeyförbund","Regional",reps)
        self.assert_scope("TV-pucken Slutspel","Göteborgs Ishockeyförbund","Nationell",reps)
        row=item(name="Preseason U16 F, Göteborgs Ishockeyförbund",scope="Regional",
                 region="Region Syd",reason="Distriktslag i matchunderlaget")
        before=row.copy()
        self.assertFalse(set_scope(row,row_authority(row)))
        self.assertEqual(row,before)

    def test_existing_migration_preserves_age_and_counts(self):
        row=item()
        old=row.copy()
        self.assertTrue(set_scope(row,row_authority(row)))
        self.assertEqual((row["Scope"],row["Region"],row["District"],row["Rank"]),
            ("Distrikt","Region Syd","Göteborgs Ishockeyförbund","1007630"))
        for k in FIELDS:
            if k not in ("Scope","Region","District","Rank","Classification"):
                self.assertEqual(row[k],old[k],k)
        corrected=row.copy()
        self.assertFalse(set_scope(row,row_authority(row)))
        self.assertEqual(row,corrected)

    def test_shared_id_requires_unambiguous_and_does_not_override(self):
        first=item()
        set_scope(first,row_authority(first))
        generic=item(name="Pl. 1-4")
        strong=item(name="SHL",scope="Nationell")
        self.assertEqual(inherit_authority([first,generic],{}),[generic])
        self.assertEqual(generic["Scope"],"Distrikt")
        conflicting=item(name="Kvartsfinal",scope="Oklassificerat")
        self.assertEqual(inherit_authority([first,conflicting,strong],{}),[])
        self.assertEqual(conflicting["Scope"],"Oklassificerat")
        self.assertEqual(strong["Scope"],"Nationell")
        other=item(name="Cup Region Syd",host="Region Syd",scope="Regional",region="Region Syd")
        ambiguous=item(name="Semifinal",scope="Oklassificerat")
        self.assertEqual(inherit_authority([first,other,ambiguous],{}),[])
        self.assertEqual(ambiguous["Scope"],"Oklassificerat")

    def test_new_admin_and_generic_playoff_and_dry_run(self):
        fields=["date","series_name","link_to_series","admin_host","home_team","away_team",
                "home_club_list","away_club_list"]
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            games,clubs,catalog=(root/f for f in ("games.csv","clubs.csv","catalog.csv"))
            old=item(name="International Cup")  # no organizer in older snapshot
            write_csv(catalog,FIELDS,[old])
            write_csv(clubs,["Club_Org","Home_arena_list"],[])
            vals={**dict.fromkeys(fields,""),"date":"2027-01-04","link_to_series":old["SerieLink"],
                  "home_team":"A","away_team":"B"}
            write_csv(games,fields,[dict(vals,series_name="International Cup",admin_host="Smålands Ishockeyförbund"),
                                   dict(vals,series_name="Pl. 1-4")])
            cmd=[sys.executable,str(SCRIPTS/"updateHockeySeriesCatalog.py"),
                 "--games",str(games),"--clubs",str(clubs),"--catalog",str(catalog)]
            before=catalog.read_bytes()
            p=subprocess.run(cmd+["--dry-run"],check=True,capture_output=True,text=True)
            self.assertIn("Administratörsstyrda nivåändringar:",p.stdout)
            self.assertEqual(catalog.read_bytes(),before)
            subprocess.run(cmd,check=True,capture_output=True,text=True)
            with catalog.open(encoding="utf-8",newline="") as f:
                rows=list(csv.DictReader(f,delimiter=";"))
            self.assertEqual(len(rows),2)
            for r in rows:
                self.assertEqual((r["Scope"],r["Region"],r["District"]),
                    ("Distrikt","Region Syd","Smålands Ishockeyförbund"))
            after=catalog.read_bytes()
            subprocess.run(cmd,check=True,capture_output=True,text=True)
            self.assertEqual(catalog.read_bytes(),after)

if __name__=="__main__":
    unittest.main()

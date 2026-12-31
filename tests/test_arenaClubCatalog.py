import sys
import unittest
from pathlib import Path
from collections import Counter
import tempfile
import csv

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import updateArenaClubCatalog as ac


class CatalogTests(unittest.TestCase):
    def test_primary_coverage_and_no_guess(self):
        names={"a":"A","b":"B","missing":"Missing"}
        reg={"x":"X","y":"Y","z":"Z"}
        counts={"a":Counter(x=9,y=3),"b":Counter(x=7,y=2)}
        result, review=ac.allocate("hockey",reg,names,counts,{})
        self.assertEqual({c["id"] for c in result["x"]},{"a","b"})
        self.assertEqual([(c["id"],c["kind"]) for c in result["y"]],[("a","coverage")])
        self.assertNotIn("z",result)
        self.assertIn(("hockey","unmapped_club","missing","Missing"),review)

    def test_fill_does_not_move_primary(self):
        reg={"x":"X","y":"Y","z":"Z"}
        names={"a":"A","b":"B"}
        p={"x":[{"id":"a","name":"A","homeMatches":9,"kind":"primary"}]}
        counts={"a":Counter(y=10),"b":Counter(z=2)}
        r,_=ac.allocate("hockey",reg,names,counts,{},p)
        self.assertEqual(r["x"],p["x"])
        self.assertEqual(r["y"][0]["kind"],"coverage")
        self.assertEqual(r["z"][0]["kind"],"primary")
        self.assertNotEqual(r["y"][0]["kind"],"primary")

    def test_registry_evidence_has_zero_matches(self):
        r,_=ac.allocate("football",{"x":"X"},{"123":"A"},{},{"x":["123"]})
        self.assertEqual(r["x"][0]["homeMatches"],0)
        self.assertEqual(r["x"][0]["kind"],"registry")
        self.assertEqual(r["x"][0]["logo"],"https://staticcdn.svenskfotboll.se/img/teamssm/123.png")

    def test_display_overrides_keep_counts_and_original_links(self):
        registry = {"hockey:cluster:54":"Scandinavium", "hockey:arena:111":"Avicii Arena",
                    "hockey:arena:175":"Hovet", "hockey:arena:18":"Another arena"}
        counts = {"Frölunda HC":Counter({"hockey:cluster:54":126}),
                  "Djurgårdens IF":Counter({"hockey:arena:111":4,"hockey:arena:175":61}),
                  "AIK":Counter({"hockey:arena:175":21,"hockey:arena:18":158}),
                  "Other":Counter({"hockey:cluster:54":200})}
        original = {club: dict(c) for club,c in counts.items()}
        result = ac.hockey_map_display_overrides(registry, counts)
        self.assertNotIn("hockey:cluster:54",result)
        self.assertEqual([(c["id"],c["homeMatches"]) for c in result["hockey:arena:111"]],
                         [("Djurgårdens IF",4),("AIK",0)])
        self.assertEqual([(c["id"],c["homeMatches"]) for c in result["hockey:arena:175"]],
                         [("Djurgårdens IF",61),("AIK",21)])
        self.assertNotIn("hockey:arena:18",result)
        self.assertEqual(counts,original)
        # Fill runs use only a rolling window: never reset seasonal counts.
        self.assertEqual(ac.hockey_map_display_overrides(registry, {}, result),result)
        rebuilt=ac.hockey_map_display_overrides(registry, {"AIK":Counter({"hockey:arena:175":100})})
        self.assertEqual(rebuilt["hockey:arena:175"][0]["id"],"AIK")

    def test_frolundaborg_display_priority(self):
        key="hockey:cluster:46"
        registry={key:"Frölundaborg"}
        counts={"Frölunda HC":Counter({key:89}),"Järnbrotts HK":Counter({key:43})}
        priorities=ac.hockey_map_display_priorities(registry,counts)
        self.assertEqual(priorities,{key:[{"id":"Frölunda HC","name":"Frölunda HC",
                                            "homeMatches":89,"kind":"display_priority"}]})
        self.assertEqual(ac.hockey_map_display_priorities(registry,{},priorities),priorities)
        self.assertEqual(ac.hockey_map_display_priorities({},counts),{})
        self.assertEqual(ac.hockey_map_display_overrides(registry,counts),{})
        # Scandinavium is also a pin, never a replacement of other clubs.
        sc="hockey:cluster:54"
        sc_counts={"Frölunda HC":Counter({sc:126}),"Chalmers Blue Mcrangers":Counter({sc:6})}
        self.assertEqual(ac.hockey_map_display_priorities({sc:"Scandinavium"},sc_counts),
                         {sc:[{"id":"Frölunda HC","name":"Frölunda HC","homeMatches":126,"kind":"display_priority"}]})
        self.assertEqual(ac.hockey_map_display_overrides({sc:"Scandinavium"},sc_counts),{})

    def test_same_name_in_same_district_and_futsal(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            clusters=d/"clusters.csv"; matches=d/"matches.csv"
            clusters.write_text("AssId;ArenaKluster;Koordinater;Adress;Planer;Hemmalag\n21;Björkvallen;58.0, 12.0;;Björkvallen;\n21;Björkvallen;59.0, 13.0;;Björkvallen;\n",encoding="utf-8")
            headers="MatchId Datum Klockslag SerieId SerieNamn HemmalagNamn HemmalagLogoUrl HemmalagAssId BortalagNamn BortalagLogoUrl BortalagAssId ArenaNamn ArenaKluster LS_Lat LS_Long SäkerMapping".split()
            with matches.open("w",encoding="utf-8",newline="") as f:
                w=csv.writer(f,delimiter=";");w.writerow(headers)
                for mid,lat,lon,name,logo,series in [(1,58,12,"A","100","Senior"),(2,59,13,"B","200","Senior"),(3,59,13,"C","300","Futsal")]:
                    w.writerow([mid,"2026-09-01","12:00",1,series,name,f"https://staticcdn.svenskfotboll.se/img/teamssm/{logo}.png",21,"Away","",21,"Björkvallen","Björkvallen",lat,lon,"Y"])
            reg,names,counts,fb,_=ac.football_data(clusters,[matches])
            self.assertEqual(len(reg),2)
            self.assertEqual(set(counts),{"100","200"})
            self.assertNotEqual(next(iter(counts["100"])),next(iter(counts["200"])))
            data,_=ac.allocate("football",reg,names,counts,fb)
            self.assertEqual(len(data),2)

if __name__=="__main__":
    unittest.main()

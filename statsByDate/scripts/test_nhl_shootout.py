"""Offline regression for NHL failed-shot-attempt (real game 2026020550)."""
import copy
import csv
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import getGamePlayerStats as stats
import game_quality as quality

DAY='2026-12-16'
GID='2026020550'
FIXTURE=Path(__file__).parent/'test_fixtures/nhl_shootout.zip'
EXPECTED=[('VGK','8476448','Missed'),('SJS','8484801','Scored'),
          ('VGK','8484803','Missed'),('SJS','8486103','Scored')]


def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f,delimiter=';'))


class ShootoutTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        with zipfile.ZipFile(FIXTURE) as z:z.extractall(self.root)
        self.rawdir=self.root/'raw/games'
        self.game_raw=self.rawdir/'NHL'/GID
        self.game=next(r for r in read(self.root/'games'/f'Games_{DAY}.csv') if r['GameID']==GID)
        self.pbp=self.raw('play-by-play')
        self.original={name:read(self.csvpath(name)) for name in ('PlayerStats','Goals','Shootout')}

    def raw(self,endpoint):
        return json.loads((self.game_raw/f'{endpoint}.json').read_text())

    def csvpath(self,name):
        return self.root/'playerstats'/f'{name}_{DAY}.csv'

    def selected(self,rows):
        return [r for r in rows if r['GameID']==GID and r['League']=='NHL']

    def parsed(self):
        rows=stats.nhl_shootout(self.game,self.pbp)
        # Quality reports use CSV string values.
        return [{k:str(v) for k,v in row.items()} for row in rows]

    def validate(self,shots):
        # Recap and condensed IDs are supplied to isolate match data quality.
        return quality.validate(self.game,self.selected(self.original['PlayerStats']),
              self.selected(self.original['Goals']),shots,self.rawdir,{GID},{GID})

    def test_real_four_attempts_in_chronological_order(self):
        rows=self.parsed()
        self.assertEqual([(r['TeamCode'],r['PlayerID'],r['Result']) for r in rows],EXPECTED)
        self.assertEqual([r['Attempt'] for r in rows],['1','2','3','4'])
        failed=next(e for e in self.pbp['plays'] if e.get('typeDescKey')=='failed-shot-attempt' and e['periodDescriptor']['periodType']=='SO')
        self.assertEqual(failed['details']['shootingPlayerId'],8476448)
        self.assertEqual(failed['typeCode'],537)
        self.assertEqual(len([r for r in self.selected(self.original['Shootout'])]),3)

    def test_regular_period_failed_shot_is_not_shootout(self):
        e=copy.deepcopy(next(e for e in self.pbp['plays'] if e.get('typeDescKey')=='failed-shot-attempt' and e['periodDescriptor']['periodType']=='SO'))
        for typ,num in [('REG',1),('OT',4)]:
            e['periodDescriptor']={'number':num,'periodType':typ}
            self.assertEqual(stats.nhl_shootout(self.game,dict(self.pbp,plays=[e])),[])

    def test_existing_shot_types_and_non_attempt_events(self):
        example=next(e for e in self.pbp['plays'] if e.get('typeDescKey')=='failed-shot-attempt' and e['periodDescriptor']['periodType']=='SO')
        results={'goal':'Scored','shot-on-goal':'Missed','missed-shot':'Missed','blocked-shot':'Missed','failed-shot-attempt':'Missed'}
        for kind,outcome in results.items():
            event=copy.deepcopy(example)
            event['typeDescKey']=kind
            event['details']['scoringPlayerId']=8476448
            rows=stats.nhl_shootout(self.game,dict(self.pbp,plays=[event]))
            self.assertEqual([r['Result'] for r in rows],[outcome])
        for kind in ('period-start','shootout-complete','period-end','game-end'):
            event=dict(example,typeDescKey=kind)
            self.assertEqual(stats.nhl_shootout(self.game,dict(self.pbp,plays=[event])),[])

    def test_original_csv_now_rejected(self):
        report=self.validate(self.selected(self.original['Shootout']))
        self.assertEqual(report['qualityStatus'],'INCOMPLETE')
        self.assertEqual(report['checks']['shootout'],'FAIL')
        self.assertEqual(report['checks']['shootoutLanding'],'FAIL')
        self.assertIn('FETCH_MATCH_DATA',report['requiredActions'])
        self.assertEqual(report['details']['shootoutLanding'],{'csvAttempts':3,'landingAttempts':4})

    def test_independent_landing_detects_shared_omission(self):
        # Simulate both PBP and CSV missing the same attempt, so the regular
        # comparison alone (the original bug) says PASS.
        self.pbp['plays']=[e for e in self.pbp['plays'] if not
                          (e.get('typeDescKey')=='failed-shot-attempt' and e.get('periodDescriptor',{}).get('periodType')=='SO')]
        (self.game_raw/'play-by-play.json').write_text(json.dumps(self.pbp))
        report=self.validate(self.selected(self.original['Shootout']))
        self.assertEqual(report['checks']['shootout'],'PASS')
        self.assertEqual(report['checks']['shootoutLanding'],'FAIL')
        self.assertIn('SHOOTOUT_LANDING_MISMATCH',report['reasons'])
        self.assertIn('FETCH_MATCH_DATA',report['requiredActions'])

    def test_fixed_csv_quality_passes(self):
        report=self.validate(self.parsed())
        self.assertEqual(report['checks']['shootout'],'PASS')
        self.assertEqual(report['checks']['shootoutLanding'],'PASS')
        self.assertEqual(report['qualityStatus'],'COMPLETE')

    def test_same_count_wrong_shooter_or_order_rejected(self):
        for field,value in [('PlayerID','123'),('Attempt','2'),('Result','Scored')]:
            with self.subTest(field=field):
                rows=self.parsed()
                rows[0][field]=value
                self.assertEqual(self.validate(rows)['checks']['shootoutLanding'],'FAIL')

    def test_optional_landing_missing_or_stale_does_not_break_quality(self):
        landing=self.raw('landing')
        path=self.game_raw/'landing.json'
        path.unlink()
        self.assertEqual(self.validate(self.parsed())['checks']['shootoutLanding'],'NA')
        for change in ({'id':0},{'gameState':'LIVE'}):
            path.write_text(json.dumps(dict(landing,**change)))
            report=self.validate(self.parsed())
            self.assertEqual(report['checks']['shootoutLanding'],'NA')
            self.assertEqual(report['checks']['shootout'],'PASS')
            self.assertEqual(report['qualityStatus'],'COMPLETE')

    def test_invalid_final_landing_sequence_is_flagged(self):
        landing=self.raw('landing')
        landing['summary']['shootout']['events'][1]['sequence']=1
        (self.game_raw/'landing.json').write_text(json.dumps(landing))
        report=self.validate(self.parsed())
        self.assertEqual(report['checks']['shootoutLanding'],'FAIL')
        self.assertIn('SHOOTOUT_LANDING_INVALID',report['reasons'])

    def test_landing_miss_and_unknown_result(self):
        landing=self.raw('landing')
        landing['summary']['shootout']['events'][0]['result']='miss'
        self.assertEqual(quality.nhl_landing_shootout(self.game,landing)[0]['Result'],'Missed')
        landing['summary']['shootout']['events'][0]['result']='unknown'
        with self.assertRaises(ValueError):quality.nhl_landing_shootout(self.game,landing)

    def test_targeted_fetch_merges_only_target_game_and_preserves_match_facts(self):
        args=['getGamePlayerStats.py','-d',DAY,'-l','NHL','--game-id',GID,'--strict',
              '--data-dir',str(self.root),
              '--nhl-players',str(self.root/'players/NHL_players_nationality_EP.csv'),
              '--ahl-players',str(self.root/'players/AHL_players_nationality_v4_3.csv'),
              '--ep-overrides',str(self.root/'players/EP_player_overrides.csv')]
        calls=[]
        def fetch(url,params=None):
            calls.append(url)
            self.assertIn('/gamecenter/'+GID+'/',url)
            return self.raw(url.rsplit('/',1)[1])
        with patch.object(stats,'fetch',side_effect=fetch),patch.object(sys,'argv',args):
            self.assertEqual(stats.main(),0)
        self.assertEqual(len(calls),3)
        for name,old in self.original.items():
            new=read(self.csvpath(name))
            unrelated=lambda rows:[r for r in rows if (r['League'],r['GameID'])!=('NHL',GID)]
            self.assertEqual(unrelated(old),unrelated(new),name)
            if name!='Shootout':
                # PlayerIdentity v1 may improve names, not match facts.
                ignore={'Name','Nationality','NationalitySource'} if name=='PlayerStats' else {'Scorer','Assist1','Assist2'}
                strip=lambda rows:[{k:v for k,v in r.items() if k not in ignore} for r in self.selected(rows)]
                self.assertEqual(strip(old),strip(new),name)
        attempts=self.selected(read(self.csvpath('Shootout')))
        self.assertEqual([(r['TeamCode'],r['PlayerID'],r['Result']) for r in attempts],EXPECTED)
        self.assertEqual((attempts[0]['Player'],attempts[0]['JerseyNumber']),('William Karlsson','71'))
        self.assertEqual(self.validate(attempts)['qualityStatus'],'COMPLETE')


if __name__=='__main__':unittest.main()

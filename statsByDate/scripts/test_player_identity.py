"""Offline regression: three real NHL games, two AHL games, no production writes."""
import csv
import copy
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import getGamePlayerStats as stats
import swedish_registry as registry_module
from swedish_registry import Registry, read

FIXTURE = Path(__file__).parent / 'test_fixtures/player_identity.zip'
NHL = [('2026-12-11','2026020510'),('2026-12-15','2026020538'),('2026-12-17','2026020555')]
AHL = [('2026-11-17','1029329'),('2026-11-18','1029341')]
PID = '8482762'


class IdentityTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        with zipfile.ZipFile(FIXTURE) as z:z.extractall(self.root)
        self.path=self.root/'players/SWE_players.csv'
        self.profile=json.loads((self.root/'profiles'/f'{PID}.json').read_text())
        self.calls=[]

    def lookup(self):
        return stats.load_nationalities(
            {lg:self.root/'players'/f for lg,f in [
                ('NHL','NHL_players_nationality_EP.csv'),('AHL','AHL_players_nationality_v4_3.csv')]},
            self.root/'players/EP_player_overrides.csv',self.path)

    def game(self,day,gid):
        return next(r for r in read(self.root/'games'/f'Games_{day}.csv') if r['GameID']==gid)

    def raw(self,lg,gid,name):
        return json.loads((self.root/'raw/games'/lg/gid/f'{name}.json').read_text())

    def net(self,url,params=None):
        self.calls.append(url)
        if url==f'https://api-web.nhle.com/v1/player/{PID}/landing':return copy.deepcopy(self.profile)
        if '/gamecenter/' in url:
            gid,endpoint=url.split('/')[-2:]
            return self.raw('NHL',gid,endpoint)
        raise AssertionError(f'Unexpected network request: {url}')

    def run_game(self,lg,day,gid):
        args=['getGamePlayerStats.py','-d',day,'-l',lg,'--game-id',gid,'--strict',
              '--data-dir',str(self.root),'--nhl-players',str(self.root/'players/NHL_players_nationality_EP.csv'),
              '--ahl-players',str(self.root/'players/AHL_players_nationality_v4_3.csv'),
              '--ep-overrides',str(self.root/'players/EP_player_overrides.csv')]
        with patch.object(sys,'argv',args),patch.object(stats,'fetch',side_effect=self.net):
            self.assertEqual(stats.main(),0)

    def ed(self,r):
        return next(x for x in r.rows if x['EliteProspectsPlayerID']=='394730')

    def edrow(self):
        day,gid=NHL[-1]
        rows=stats.nhl_players(self.game(day,gid),self.raw('NHL',gid,'boxscore'),
                               self.lookup(),self.raw('NHL',gid,'play-by-play'))
        return next(r for r in rows if r['PlayerID']==PID)

    def test_three_real_nhl_games_and_historical_no_rollback(self):
        before=read(self.path)
        # Newest first, then the two older games, then repeat newest.
        for day,gid in (NHL[-1],NHL[0],NHL[1],NHL[-1]):
            originals={n:read(self.root/'playerstats'/f'{n}_{day}.csv') for n in ('PlayerStats','Goals','Shootout')}
            self.run_game('NHL',day,gid)
            for n,old in originals.items():
                new=read(self.root/'playerstats'/f'{n}_{day}.csv')
                self.assertEqual([x for x in old if x['GameID']!=gid],
                                 [x for x in new if x['GameID']!=gid])
                selected=lambda rows:[x for x in rows if x['GameID']==gid]
                old,new=selected(old),selected(new)
                self.assertEqual(len(old),len(new))
                # Name and nationality enrichment may change; all match facts must be unchanged.
                ignore={'Name','Nationality','NationalitySource'} if n=='PlayerStats' else {'Scorer','Assist1','Assist2'} if n=='Goals' else {'Player'}
                strip=lambda rows:[{k:v for k,v in x.items() if k not in ignore} for x in rows]
                self.assertEqual(strip(old),strip(new),n)
            players=read(self.root/'playerstats'/f'PlayerStats_{day}.csv')
            ed=next(x for x in players if x['GameID']==gid and x['PlayerID']==PID)
            self.assertEqual((ed['Name'],ed['Nationality'],ed['NationalitySource'],ed['JerseyNumber']),
                             ('Simon Edvinsson','SWE','SWE_REGISTER_ID','77'))
            for goal in read(self.root/'playerstats'/f'Goals_{day}.csv'):
                if goal['GameID']==gid:
                    for k in ('Scorer','Assist1','Assist2'):
                        if goal[k+'ID']==PID:self.assertEqual(goal[k],'Simon Edvinsson')
        r=Registry(self.path);ed=self.ed(r)
        self.assertEqual(len(r.rows),len(before));r.validate()
        by_ep={x['EliteProspectsPlayerID']:x for x in r.rows}
        self.assertEqual(set(by_ep),{x['EliteProspectsPlayerID'] for x in before})
        for prior in before:
            current=by_ep[prior['EliteProspectsPlayerID']]
            for field in ('NHLPlayerID','AHLPlayerID','BirthDate','BirthYear'):
                if prior[field]:self.assertEqual(prior[field],current[field])
            self.assertGreaterEqual(current['LastGameDate'],prior['LastGameDate'])
            for lg in ('NHL','AHL'):
                self.assertGreaterEqual(current[lg+'JerseyDate'],prior[lg+'JerseyDate'])
        self.assertEqual((ed['NHLPlayerID'],ed['BirthDate'],ed['BirthYear'],ed['LastTeam'],ed['NHLJerseyNumber'],
                          ed['LastGameDate'],ed['LastGameID'],ed['NHLJerseyDate'],ed['IdentitySource']),
                         (PID,'2003-02-05','2003','Detroit Red Wings','77','2026-12-17','2026020555','2026-12-17','PROFILE_ID_VERIFIED'))
        self.assertEqual(sum('/player/' in url for url in self.calls),1)
        old=self.path.read_bytes()
        self.run_game('NHL',*NHL[-1])
        self.assertEqual(old,self.path.read_bytes())

    def test_roster_fallback_and_canonical_priority(self):
        day,gid=NHL[-1];g=self.game(day,gid)
        b=self.raw('NHL',gid,'boxscore');pbp=self.raw('NHL',gid,'play-by-play')
        def name(roster,lookups=({}, {}, {})):
            return next(x['Name'] for x in stats.nhl_players(g,b,lookups,roster) if x['PlayerID']==PID)
        self.assertEqual(name(pbp),'Simon Edvinsson')
        self.assertEqual(name({}),'S. Edvinsson')
        self.assertEqual(name(pbp,({}, {}, {('NHL',PID):'Preferred Full Name'})),'Preferred Full Name')
        spot=next(x for x in pbp['rosterSpots'] if str(x['playerId'])==PID)
        self.assertEqual(name({'rosterSpots':[spot,spot]}),'S. Edvinsson')
        self.assertEqual(name({'rosterSpots':[dict(spot,teamId=-1)]}),'S. Edvinsson')

    def test_nhl_profile_conflicts_and_unavailable(self):
        for changes in ({'playerId':0},{'firstName':{'default':'Other'}},{'position':'G'},
                        {'birthCountry':'CAN'},{'birthDate':'2003-02-30'}):
            with self.subTest(changes=changes):
                r=Registry(self.path);l=self.lookup()
                with patch.object(stats,'fetch',return_value=dict(self.profile,**changes)):
                    self.assertIsNone(stats.observe_identity(r,self.edrow(),l,True,{}))
                self.assertFalse(self.ed(r)['NHLPlayerID'])
        r=Registry(self.path);l=self.lookup();cache={}
        with patch.object(stats,'fetch',side_effect=OSError('offline')) as f:
            for _ in range(2):self.assertIsNone(stats.observe_identity(r,self.edrow(),l,True,cache))
        self.assertEqual(f.call_count,1)
        self.assertFalse(self.ed(r)['NHLPlayerID'])

    def test_known_foreign_id_never_reclassified(self):
        r=Registry(self.path);l=self.lookup();l[0][('NHL',PID)]=('CAN','OFFICIAL')
        with patch.object(stats,'fetch') as f:
            self.assertIsNone(stats.observe_identity(r,self.edrow(),l,True,{}))
            f.assert_not_called()
        self.assertFalse(self.ed(r)['NHLPlayerID'])

    def test_nhl_birth_country_is_not_nationality(self):
        r=Registry(self.path);l=self.lookup();self.ed(r)['BirthDate']='2003-02-05'
        with patch.object(stats,'fetch',return_value=dict(self.profile,birthCountry='CAN')):
            self.assertIsNotNone(stats.observe_identity(r,self.edrow(),l,True,{}))

    def test_no_matching_candidate_means_no_player_profile_request(self):
        r=Registry(self.path);l=self.lookup();row=dict(self.edrow(),Name='Other Player')
        with patch.object(stats,'fetch') as f:
            self.assertIsNone(stats.observe_identity(r,row,l,True,{}))
            f.assert_not_called()

    def test_real_ahl_match_facts_and_zero_network(self):
        for day,gid in AHL:
            self.run_game('AHL',day,gid)
            baseline=json.loads((self.root/'expected_AHL'/f'{gid}.json').read_text())
            for name,key,fields,ignore in [
                ('PlayerStats','players',stats.PLAYER_FIELDS,{'Name','Nationality','NationalitySource'}),
                ('Goals','goals',stats.GOAL_FIELDS,{'Scorer','Assist1','Assist2'}),
                ('Shootout','shootouts',stats.SHOOTOUT_FIELDS,{'Player'})]:
                actual=read(self.root/'playerstats'/f'{name}_{day}.csv')
                def normalize(rows):
                    return [{k:str(x.get(k)) if x.get(k) is not None else '' for k in fields if k not in ignore} for x in rows]
                self.assertEqual(normalize(baseline[key]),normalize(actual),name)
        self.assertEqual(self.calls,[])
        Registry(self.path).validate()

    def test_ahl_full_name_and_birth_metadata(self):
        day,gid=AHL[0];g=self.game(day,gid);raw=self.raw('AHL',gid,'gameSummary')
        info=stats.ahl_root(raw)['homeTeam']['skaters'][0]['info']
        info['name']='D. D\'Amato'
        row=next(x for x in stats.ahl_players(g,raw,({}, {}, {})) if x['PlayerID']==str(info['id']))
        self.assertEqual(row['Name'],"Daniel D'Amato")
        self.assertEqual(row['BirthDate'],'2001-04-08')
        self.assertNotIn('BirthDate',stats.PLAYER_FIELDS)

    def test_ahl_birth_conflict_and_verified_id(self):
        r=Registry(self.path);p=next(x for x in r.rows if x['Name']=='William Strömgren')
        day,gid=AHL[0]
        row=dict(League='AHL',PlayerID=p['AHLPlayerID'],Name=p['Name'],Position='F',Role='skater',
                 Date=day,GameID=gid,BirthDate='2002-12-07',JerseyNumber='11',Team='Calgary Wranglers',TeamCode='CGY')
        old=(p['BirthDate'],p['BirthYear'],p['IdentitySource'])
        self.assertIs(r.observe(row),p)
        self.assertEqual((p['BirthDate'],p['BirthYear'],p['IdentitySource']),old)
        p['AHLPlayerID']=''
        self.assertIsNone(r.observe(row))
        self.assertFalse(p['AHLPlayerID'])
        row['BirthDate']='2003-06-07'
        self.assertIs(r.observe(row),p)
        self.assertEqual(p['AHLPlayerID'],'9669')

    def test_ahl_birth_fill_with_known_year_and_invalid_date(self):
        r=Registry(self.path);p=next(x for x in r.rows if x['Name']=='William Strömgren')
        p['BirthDate']=''
        row=dict(League='AHL',PlayerID=p['AHLPlayerID'],Name=p['Name'],Position='F',Role='skater',
                 BirthDate='2003-02-30')
        self.assertIs(r.observe(row,played=False),p);self.assertEqual(p['BirthDate'],'')
        row['BirthDate']='2003-06-07'
        self.assertIs(r.observe(row,played=False),p);self.assertEqual(p['BirthDate'],'2003-06-07')
        self.assertEqual(p['BirthYear'],'2003')

    def test_ahl_actual_new_identity_and_birth_data(self):
        r=Registry(self.path);l=self.lookup()
        p=next(x for x in r.rows if x['Name']=='Samuel Jonsson')
        p['AHLPlayerID']=p['BirthDate']=p['BirthYear']=''
        day,gid=AHL[0]
        self.assertEqual(p['Name'],'Samuel Jonsson')
        row=next(x for x in stats.ahl_players(self.game(day,gid),self.raw('AHL',gid,'gameSummary'),l)
                 if x['PlayerID']=='10872')
        with patch.object(stats,'fetch') as f:
            self.assertIs(stats.observe_identity(r,row,l,True,{}),p)
            f.assert_not_called()
        self.assertEqual((p['AHLPlayerID'],p['BirthDate'],p['BirthYear']),('10872','2003-12-15','2003'))

    def test_offline_rebuild_cannot_bypass_missing_nhl_verification(self):
        day,gid=NHL[-1]
        path=self.root/'playerstats'/f'PlayerStats_{day}.csv'
        rows=read(path)
        row=next(x for x in rows if x['PlayerID']==PID and x['GameID']==gid)
        row['Name']='Simon Edvinsson'
        self.assertFalse(row['Nationality'])
        stats.save_csv(path,stats.PLAYER_FIELDS,rows)
        # Input archive intentionally does not include EP league CSV exports.
        # Isolate the offline historical replay from EP seeding.
        with patch.object(Registry,'seed'),patch.object(sys,'argv',
                ['swedish_registry.py','--data-dir',str(self.root)]):
            registry_module.main()
        self.assertFalse(self.ed(Registry(self.path))['NHLPlayerID'])

    def test_same_name_and_position_ambiguity_still_blocks(self):
        r=Registry(self.path);p=self.ed(r)
        r.rows.append(dict(p,EliteProspectsPlayerID='99999999'))
        with patch.object(stats,'fetch') as f:
            self.assertIsNone(stats.observe_identity(r,self.edrow(),self.lookup(),True,{}))
            f.assert_not_called()


if __name__=='__main__':unittest.main()

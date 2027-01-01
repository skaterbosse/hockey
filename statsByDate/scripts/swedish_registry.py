"""Accumulate Swedish identities and last observed club without replacing IDs."""
import csv, re, unicodedata, argparse, os, tempfile
from pathlib import Path
from datetime import date

def key(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',str(s or '').casefold()) if c.isascii() and c.isalnum())
def pos(s):
    p=set(re.split(r'[/|,;\s]+',str(s or '').upper()))
    for k,values in [('G',{'G','GOALIE','GOALTENDER'}),('D',{'D','LD','RD','DEFENSEMAN'}),('F',{'F','C','L','R','LW','RW','W','FORWARD'})]:
        if p & values:return k
    return ''
def birth_date(value):
    """Only accept actual ISO calendar dates, never partial or malformed dates."""
    value=str(value or '').strip()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):return ''
    try:return date.fromisoformat(value).isoformat()
    except ValueError:return ''

def birth_conflict(r,dob):
    return bool(dob and ((r.get('BirthDate') and r['BirthDate']!=dob) or
                         (r.get('BirthYear') and r['BirthYear']!=dob[:4])))

def read(p,delimiter=';'):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f,delimiter=delimiter))
FIELDS='Name Nationality BirthDate BirthYear NHLPlayerID AHLPlayerID EliteProspectsPlayerID Position LastTeam LastTeamCode LastLeague LastGameDate LastGameID LastTeamSource LastUpdated IdentitySource NHLJerseyNumber AHLJerseyNumber NHLJerseyDate AHLJerseyDate'.split()
TEAMS = {'NHL': {'Anaheim Ducks': 'ANA', 'Boston Bruins': 'BOS', 'Buffalo Sabres': 'BUF', 'Calgary Flames': 'CGY', 'Carolina Hurricanes': 'CAR', 'Chicago Blackhawks': 'CHI', 'Colorado Avalanche': 'COL', 'Columbus Blue Jackets': 'CBJ', 'Dallas Stars': 'DAL', 'Detroit Red Wings': 'DET', 'Edmonton Oilers': 'EDM', 'Florida Panthers': 'FLA', 'Los Angeles Kings': 'LAK', 'Minnesota Wild': 'MIN', 'Montréal Canadiens': 'MTL', 'Montreal Canadiens': 'MTL', 'Nashville Predators': 'NSH', 'New Jersey Devils': 'NJD', 'New York Islanders': 'NYI', 'New York Rangers': 'NYR', 'Ottawa Senators': 'OTT', 'Philadelphia Flyers': 'PHI', 'Pittsburgh Penguins': 'PIT', 'San Jose Sharks': 'SJS', 'Seattle Kraken': 'SEA', 'St. Louis Blues': 'STL', 'St Louis Blues': 'STL', 'Tampa Bay Lightning': 'TBL', 'Toronto Maple Leafs': 'TOR', 'Utah Mammoth': 'UTA', 'Utah Hockey Club': 'UTA', 'Vancouver Canucks': 'VAN', 'Vegas Golden Knights': 'VGK', 'Washington Capitals': 'WSH', 'Winnipeg Jets': 'WPG'}, 'AHL': {'Rockford IceHogs': 'RFD', 'Ontario Reign': 'ONT', 'Toronto Marlies': 'TOR', 'Calgary Wranglers': 'CGY', 'Colorado Eagles': 'COL', 'Cleveland Monsters': 'CLE', 'San Jose Barracuda': 'SJ', 'Henderson Silver Knights': 'HSK', 'Coachella Valley Firebirds': 'CV', 'Rochester Americans': 'ROC', 'Milwaukee Admirals': 'MIL', 'Bakersfield Condors': 'BAK', 'Springfield Thunderbirds': 'SPR', 'Lehigh Valley Phantoms': 'LV', 'Chicago Wolves': 'CHI', 'Laval Rocket': 'LAV', 'Grand Rapids Griffins': 'GR', 'Charlotte Checkers': 'CLT', 'Providence Bruins': 'PRO', 'Hershey Bears': 'HER', 'Manitoba Moose': 'MB', 'Abbotsford Canucks': 'ABB', 'Hartford Wolf Pack': 'HFD', 'Utica Comets': 'UTC', 'San Diego Gulls': 'SD', 'Texas Stars': 'TEX', 'Tucson Roadrunners': 'TUC', 'Wilkes-Barre/Scranton Penguins': 'WBS', 'Iowa Wild': 'IA', 'Belleville Senators': 'BEL', 'Syracuse Crunch': 'SYR'}}
def canonical_team(league,team,code):
    if not team:return team,code
    options=TEAMS.get(league,{})
    if team in options:return team,options[team]
    matches=[(n,c) for n,c in options.items() if code and c==code]
    if matches:return matches[0]
    matches=[(n,c) for n,c in options.items() if key(n)==key(team)]
    return matches[0] if len(matches)==1 else (team,code)
class Registry:
    def __init__(self,path):
        self.path=path; self.rows=read(path); self.before=[dict(r) for r in self.rows]; self.fields=list(dict.fromkeys(list(self.rows[0] if self.rows else FIELDS)+FIELDS))
        for r in self.rows:
            for f in self.fields:r.setdefault(f,'')
        self.validate()
        self.correct_identities()
        self.normalize_teams()
    def correct_identities(self):
        # Explicit correction approved for these exact IDs, never name-only.
        rows=[r for r in self.rows if r['NHLPlayerID']=='8482766' or r['AHLPlayerID']=='9669' or r['EliteProspectsPlayerID']=='486944']
        for eid,name,position,pid in [('212732','filipgustavsson','G','8479406'),('265570','isaclundestrom','F','8480806'),('16629','mattiasjanmark','F','8477406'),('289453','rasmussandin','D','8480873')]:
            for r in self.rows:
                if r['EliteProspectsPlayerID']!=eid:continue
                if key(r['Name'])!=name or r['Position']!=position or r['NHLPlayerID'] not in ('',pid) or any(x is not r and x['NHLPlayerID']==pid for x in self.rows):
                    print('IDENTITY REVIEW verified NHL mapping conflict',eid,pid);continue
                if not r['NHLPlayerID']:self.change(r,NHLPlayerID=pid,IdentitySource='PROFILE_ID_VERIFIED')
        if not rows:return
        expected={'NHLPlayerID':'8482766','AHLPlayerID':'9669','EliteProspectsPlayerID':'486944'}
        if any(key(r['Name'])!='williamstromgren' or any(r[k] and r[k]!=v for k,v in expected.items()) for r in rows):raise ValueError('Strömgren identity conflict')
        if not all(any(r[k]==v for r in rows) for k,v in expected.items()):return
        if len({r.get('FlashscorePlayerID') for r in rows if r.get('FlashscorePlayerID')})>1:
            raise ValueError('Strömgren Flashscore identity conflict')
        target=max(rows,key=lambda r:(r['LastTeamSource']=='GAME',r['LastGameDate']))
        for r in rows:
            if r is not target:
                for k in self.fields:
                    if k.endswith(('JerseyNumber','JerseyDate')):continue
                    if not target[k] and k not in ('LastTeam','LastTeamCode','LastLeague','LastGameDate','LastGameID','LastTeamSource'):target[k]=r[k]
                for lg in ('NHL','AHL'):
                    nf,df=lg+'JerseyNumber',lg+'JerseyDate'
                    if r[nf] and (not target[nf] or r[df]>target[df]):
                        target[nf],target[df]=r[nf],r[df]
                self.rows.remove(r)
        self.change(target,**expected,BirthDate='2003-06-07',BirthYear='2003',Position='F',IdentitySource='MANUAL_VERIFIED')
    def normalize_teams(self):
        for r in self.rows:
            league=r['LastLeague']; team=r['LastTeam']; code=r['LastTeamCode']
            name,code=canonical_team(league,team,code)
            self.change(r,LastTeam=name,LastTeamCode=code)
            if not r['IdentitySource']:
                self.change(r,IdentitySource='EXISTING_REGISTER_ID' if r['NHLPlayerID'] or r['AHLPlayerID'] else 'EP')
    def validate(self):
        for field in ('NHLPlayerID','AHLPlayerID','EliteProspectsPlayerID','FlashscorePlayerID'):
            ids=[r[field] for r in self.rows if r.get(field)]
            if len(ids)!=len(set(ids)):raise ValueError('Duplicate '+field)
    def change(self,r,**values):
        if any(r.get(k)!=v for k,v in values.items()):r.update(values);r['LastUpdated']=date.today().isoformat()
    def seed(self,folder):
        profiles=read(folder/'EP_profiles.csv',','); byid={r['EliteProspectsPlayerID']:r for r in self.rows if r['EliteProspectsPlayerID']}; clubs={}
        for p in profiles:
            eid=p['EPPlayerID']; r=byid.get(eid)
            if r is None:
                # A later EP refresh must not create a duplicate of a Flashscore-only
                # identity. A name match alone is not enough to assign an EP ID.
                if any(x.get('FlashscorePlayerID') and not x['EliteProspectsPlayerID']
                       and key(x['Name'])==key(p['PlayerName'])
                       and (not pos(p['Position']) or not pos(x['Position']) or pos(x['Position'])==pos(p['Position']))
                       for x in self.rows):
                    print('IDENTITY REVIEW possible EP link to Flashscore identity',eid,p['PlayerName']);continue
                r=dict.fromkeys(self.fields,'');r.update(Name=p['PlayerName'],Nationality='SWE',EliteProspectsPlayerID=eid,IdentitySource='EP');self.rows.append(r);byid[eid]=r
            if pos(p['Position']) and not r['Position']:self.change(r,Position=pos(p['Position']))
        for league in ('NHL','AHL'):
            for kind in ('players','goalies'):
                previous=''
                for p in read(folder/f'{league}_{kind}_swe_nationality.csv',','):
                    m=re.search(r'/player/(\d+)/',p.get('EPProfileURL','')); team=p.get('Team','').strip()
                    if m:previous=m[1]
                    elif p.get('#') or p.get('Player')!=team:previous=''
                    if not previous or not team or team.lower()=='totals':continue
                    clubs.setdefault(previous,[]).append((league,team))
        for eid,options in clubs.items():
            r=byid.get(eid)
            if not r or r['LastTeamSource']=='GAME':continue
            options=list(dict.fromkeys(options)); league,team=options[0]
            team,code=canonical_team(league,team,'')
            self.change(r,LastTeam=team,LastTeamCode=code,LastLeague=league,LastTeamSource='EP_SINGLE' if len(options)==1 else 'EP_FALLBACK')
        self.correct_identities();self.validate()
    def candidate(self,league,pid,name,position,official=''):
        """Find a unique unlinked full-name/position candidate without changing it."""
        if league not in ('NHL','AHL') or not pid or official not in ('','SWE'):return None
        field=league+'PlayerID'
        if any(r[field]==pid for r in self.rows):return None
        p=pos(position)
        candidates=[r for r in self.rows if key(r['Name'])==key(name)]
        compatible=[r for r in candidates if p and r['Position']==p and not r[field]]
        if len(compatible)==1 and all(r['Position'] and (r is compatible[0] or r['Position']!=p) for r in candidates):
            return compatible[0]
        if candidates:print(f'IDENTITY REVIEW {league} {pid} {name} {position}')
        return None
    def match(self,league,pid,name,position,official='',dob=''):
        if league not in ('NHL','AHL') or not pid:return None
        if official not in ('','SWE'):
            if any(r[league+'PlayerID']==pid for r in self.rows):
                print(f'IDENTITY REVIEW nationality conflict {league} {pid} {name}: {official}')
            return None
        field=league+'PlayerID'; exact=[r for r in self.rows if r[field]==pid]
        if exact:return exact[0]
        r=self.candidate(league,pid,name,position,official)
        if r:
            if birth_conflict(r,dob):
                print(f'IDENTITY REVIEW birth date conflict {league} {pid} {name}: {dob}')
                return None
            self.change(r,**{field:pid,'IdentitySource':'MATCH_NAME_POSITION'})
        return r
    def observe(self,p,played=True,official=''):
        dob=birth_date(p.get('BirthDate'))
        r=self.match(p['League'],str(p['PlayerID']),p['Name'],p.get('Position') or p.get('Role'),official,dob)
        if not r:return None
        if dob:
            if birth_conflict(r,dob):
                print(f'IDENTITY REVIEW birth date conflict {p["League"]} {p["PlayerID"]} {r["Name"]}: {dob}; keeping registry')
            else:
                self.change(r,BirthDate=r['BirthDate'] or dob,BirthYear=r['BirthYear'] or dob[:4])
        if not r['Position'] and pos(p.get('Position') or p.get('Role')):self.change(r,Position=pos(p.get('Position') or p.get('Role')))
        toi=str(p.get('TimeOnIce') or '').strip(); positive=bool(re.search(r'[1-9]',toi))
        # AHL skater TOI is not supplied; game-summary skater rows are participation evidence.
        if not played or not (positive or (p['League']=='AHL' and pos(p.get('Position') or p.get('Role'))!='G' and str(p.get('Role','')).lower()=='skater')):return r
        day=p['Date'];team,code=canonical_team(p['League'],p.get('Team',''),p.get('TeamCode',''));gid=str(p['GameID'])
        # Keep independent dated observations for each league, only from played games.
        lg=p['League']; number=str(p.get('JerseyNumber') if p.get('JerseyNumber') is not None else '').strip()
        nf,df=lg+'JerseyNumber',lg+'JerseyDate'
        if re.fullmatch(r'[0-9]{1,2}',number) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',day):
            if day>r[df] or (day==r[df] and not r[nf]):
                self.change(r,**{nf:number,df:day})
            elif day==r[df] and r[nf]!=number:
                print('JERSEY SAME DAY REVIEW',r['Name'],lg,day,r[nf],number)
        if team and (r['LastTeamSource']!='GAME' or day>r['LastGameDate']):self.change(r,LastTeam=team,LastTeamCode=code,LastLeague=p['League'],LastGameDate=day,LastGameID=gid,LastTeamSource='GAME')
        elif day==r['LastGameDate'] and (r['LastLeague'],r['LastGameID'])!=(p['League'],gid):print('SAME DAY REVIEW',r['Name'],day)
        return r
    def save(self):
        self.validate()
        if self.rows==self.before:return False
        with tempfile.NamedTemporaryFile('w',encoding='utf-8-sig',newline='',dir=self.path.parent,delete=False) as f:
            w=csv.DictWriter(f,fieldnames=self.fields,delimiter=';');w.writeheader();w.writerows(self.rows);tmp=f.name
        os.replace(tmp,self.path);self.before=[dict(r) for r in self.rows];return True

def main():
    p=argparse.ArgumentParser();p.add_argument('--data-dir',type=Path,required=True);p.add_argument('--dry-run',action='store_true');a=p.parse_args();r=Registry(a.data_dir/'players/SWE_players.csv');r.seed(a.data_dir/'ep')
    for f in sorted((a.data_dir/'playerstats').glob('PlayerStats_*.csv'),reverse=True):
        schedule=a.data_dir/'games'/f.name.replace('PlayerStats_','Games_')
        completed={(g['League'],g['GameID']) for g in read(schedule) if g.get('Status','').upper() in ('FINAL','OFF')} if schedule.exists() else set()
        for row in read(f):
            official=row.get('Nationality','') if 'NAME' not in row.get('NationalitySource','') else ''
            # Offline CSV replay must not bypass live NHL profile verification
            # when the snapshot has no ID-based nationality evidence.
            if row['League']=='NHL' and not official and not any(x['NHLPlayerID']==row['PlayerID'] for x in r.rows):
                continue
            r.observe(row,played=(row['League'],row['GameID']) in completed,official=official)
        if not schedule.exists():print('No schedule: club verification skipped for',f.name)
    print('Players:',len(r.rows),'GAME:',sum(x['LastTeamSource']=='GAME' for x in r.rows),'EP:',sum(x['LastTeamSource'].startswith('EP') for x in r.rows))
    for lg in ('NHL','AHL'):
        print(lg,'jersey numbers:',sum(bool(x[lg+'JerseyNumber']) for x in r.rows),'missing in current league:',sum(x['LastLeague']==lg and not x[lg+'JerseyNumber'] for x in r.rows))
    if not a.dry_run:r.save()
if __name__=='__main__':main()

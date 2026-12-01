#!/usr/bin/env python3
"""Accumulate Swedish identities, preserving match history and existing IDs."""
import argparse
from pathlib import Path
from swedish_registry import Registry, read, key, pos, FIELDS
import re
BASE=Path(__file__).resolve().parent.parent/'data'/'players'
def swe(s):return 'SWE' in re.split(r'[^A-Z]+',(s or '').upper())
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg,name in [('nhl','NHL_players_nationality_EP.csv'),('ahl','AHL_players_nationality_v4_3.csv'),('ep','EP_player_overrides.csv'),('out','SWE_players.csv')]:p.add_argument('--'+arg,type=Path,default=BASE/name)
    p.add_argument('--ep-dir',type=Path);p.add_argument('--dry-run',action='store_true');a=p.parse_args()
    if a.out.resolve() in [x.resolve() for x in (a.nhl,a.ahl,a.ep)]:p.error('Output must not overwrite source')
    r=Registry(a.out); folder=a.ep_dir or a.out.parent.parent/'ep'
    r.seed(folder)
    for path,league in [(a.nhl,'NHL'),(a.ahl,'AHL'),(a.ep,'')]:
        for v in read(path):
            if not any(swe(v.get(k)) for k in ('Nationality','EP_Nationalities')):continue
            lg=league or v.get('League'); name=v.get('Name',''); pid=v.get(lg+'PlayerID') or v.get('PlayerID',''); eid=v.get('EliteProspectsPlayerID','')
            if lg not in ('NHL','AHL') or not name or not pid:raise ValueError('Invalid source row '+str(v))
            if (lg,pid) in [('NHL','8482766'),('AHL','9669')]:v=dict(v,BirthDate='2003-06-07',BirthYear='2003');eid='486944'
            field=lg+'PlayerID'; position=pos(v.get('Position') or v.get('EP_Position') or v.get('Role'))
            exact=[x for x in r.rows if x[field]==pid or (eid and x['EliteProspectsPlayerID']==eid)]
            if len(exact)>1:print('IDENTITY REVIEW conflicting IDs',lg,pid,name);continue
            x=exact[0] if exact else None
            if x is None:
                x=r.match(lg,pid,name,position,'SWE')
            if x is None:
                if any(key(y['Name'])==key(name) for y in r.rows):print('IDENTITY REVIEW unresolved',lg,pid,name);continue
                x=dict.fromkeys(r.fields,'');x.update(Name=name,Nationality='SWE',IdentitySource='LEAGUE_REGISTER');r.rows.append(x)
            values={field:pid,'EliteProspectsPlayerID':eid,'Position':position,'BirthDate':v.get('BirthDate',''),'BirthYear':v.get('BirthYear','') or v.get('BirthDate','')[:4]}
            if any(val and x[k] and x[k]!=val for k,val in values.items()):print('IDENTITY REVIEW incompatible fields',lg,pid,name);continue
            r.change(x,**{k:val for k,val in values.items() if val and not x[k]})
    r.correct_identities();r.normalize_teams();r.validate();print('Players:',len(r.rows))
    if not a.dry_run:r.save()
if __name__=='__main__':main()

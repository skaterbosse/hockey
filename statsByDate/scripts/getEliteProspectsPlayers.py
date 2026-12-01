#!/usr/bin/env python3
"""Maintain EP profiles by EP ID; match exports by name and position."""
import argparse, csv, re, shutil
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from bs4 import BeautifulSoup
from importEpPlayerData import norm, split_ep_player, pos_class
HEADERS=['NameKey','PlayerName','EPPlayerID','EPProfile','League','Position']
PROFILE=re.compile(r'^/player/(\d+)/([a-z0-9-]+)(?:[/?#].*)?$',re.I)
def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        r=csv.DictReader(f); return list(r),r.fieldnames

def write(path,rows,fields):
    tmp=path.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
    tmp.replace(path)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dir',type=Path,default=Path('data/ep'));p.add_argument('--dry-run',action='store_true');a=p.parse_args()
    root=a.dir; registry=root/'EP_profiles.csv'; old,fields=read(registry) if registry.exists() else ([],HEADERS)
    records={r['EPPlayerID']:r for r in old}; previous=set(records)
    if len(records)!=len(old): p.error('Duplicate existing EP ID')
    exports=[]; current=set(); errors=[]
    for league in ('NHL','AHL'):
        for kind in ('players','goalies'):
            path=root/f'{league}_{kind}_swe_nationality.csv'; rows,cols=read(path)
            soup=BeautifulSoup((root/f'league_{league.lower()}_{kind}.html').read_text(encoding='utf-8'),'html.parser')
            index=defaultdict(dict)
            for link in soup.select('a[href^="/player/"]'):
                m=PROFILE.fullmatch(link.get('href','')); name,pos=split_ep_player(link.get_text(' ',strip=True)); pos=pos_class(pos) or ('G' if kind=='goalies' else '')
                if m and name: index[norm(name),pos][m[1]]=(name,m[2])
            matched=0; teams=0; last=''
            for row in rows:
                row['EPProfileURL']=''
                if not row['#'].strip() and row['Player'].strip()==row['Team'].strip():
                    teams+=1; continue
                name,pos=split_ep_player(row['Player']); pos=pos_class(pos) or ('G' if kind=='goalies' else '')
                options=index[norm(name),pos]
                if len(options)!=1:
                    errors.append(f'{path.name}: {row["Player"]}: {list(options)}');continue
                pid,(htmlname,slug)=next(iter(options.items())); current.add(pid)
                url=f'https://www.eliteprospects.com/player/{pid}/{slug}'
                if pid in records:
                    r=records[pid]
                    if norm(r['PlayerName'])!=norm(name) or (pos_class(r['Position']) and pos_class(r['Position'])!=pos):
                        errors.append(f'Existing identity conflict {pid}: {name}');continue
                    r['League']='|'.join(sorted(set(r['League'].split('|'))|{league}));r['Position']=pos
                else:
                    records[pid]=dict(NameKey=norm(name),PlayerName=htmlname,EPPlayerID=pid,EPProfile=url,League=league,Position=pos);print('NEW',name,pos,pid)
                row['EPProfileURL']=records[pid]['EPProfile'];matched+=1
            exports.append((path,rows,[c for c in cols if c!='EPProfileURL']+['EPProfileURL']))
            print(f'{path.name}: {matched}/{len(rows)-teams} player rows; {teams} team rows')
    groups=defaultdict(list)
    for r in records.values(): groups[norm(r['PlayerName'])].append(r)
    for k,group in groups.items():
        if len(group)>1:
            for r in group: r['NameKey']=f'{k}_{r["Position"].lower()}_{r["EPPlayerID"]}'
    print(f'Previous: {len(previous)}; new: {len(set(records)-previous)}; total: {len(records)}; lost: {len(previous-set(records))}; retained absent: {len(previous-current)}')
    for e in errors: print('UNMATCHED',e)
    if errors: p.error('Unresolved identities; no files written')
    if a.dry_run: print('DRY RUN: no files written');return
    backup=root/'.ep_backups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f');backup.mkdir(parents=True)
    for path in [registry]+[x[0] for x in exports]:
        if path.exists(): shutil.copy2(path,backup/path.name)
    write(registry,sorted(records.values(),key=lambda r:r['NameKey']),fields)
    for path,rows,cols in exports: write(path,rows,cols)
    print('Backup:',backup)
if __name__=='__main__':main()

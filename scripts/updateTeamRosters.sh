#!/bin/bash
set -eu
# v1.5: dry-run, isolated publication rehearsal, production.
if [[ $# != 2 || ( "$1" != --dry-run && "$1" != --publish && "$1" != --publish-test ) ]]; then
  echo 'Användning: updateTeamRosters.sh {--dry-run|--publish-test|--publish} INSAMLINGSKATALOG' >&2
  exit 2
fi
export TZ=Europe/Stockholm
python3 - "$2" "$1" <<'PY'
import datetime, json, os, re, shutil, subprocess, sys, tempfile, unicodedata, runpy, html as html_lib
from pathlib import Path
import hashlib, time, urllib.request, fcntl
from html.parser import HTMLParser
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

def require(ok, msg):
    if not ok: raise RuntimeError(msg)

def norm(s): return unicodedata.normalize('NFC', s)
def run(*args): subprocess.run([str(x) for x in args], check=True, cwd=root)
work = None
mode = sys.argv[2]
production = mode == '--publish'
rehearsal = mode == '--publish-test'
phase = 'preflight'
def git(*args):
    return subprocess.check_output(['git', *args], cwd=root, text=True).strip()
def clean():
    require(not git('status','--porcelain','--untracked-files=no'), 'Spårade ändringar finns. Commit eller hantera dem först.')
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def publication_extras():
    paths=('ep_rosters/output','SeriesAndTeams.html')
    def listing(*flags):
        raw=subprocess.check_output(['git','ls-files','-z','--others',*flags,'--',*paths],cwd=root)
        return {os.fsdecode(x) for x in raw.split(b'\0') if x}
    ignored=listing('--ignored','--exclude-standard')
    extras=listing()
    allowed={x for x in ignored if re.fullmatch(r'ep_rosters/output/(?:alla_spelare|lag_summering)_\d{4}-\d{4}_diff_\d{8}(?:_\d{6})?\.txt',x) and (root/x).is_file() and not (root/x).is_symlink()}
    require(not extras-allowed,'Oväntade ospårade filer i publiceringsområdet: '+', '.join(sorted(extras-allowed)))
    return {x:digest(root/x) for x in allowed}

try:
    root = Path(subprocess.check_output(['git','rev-parse','--show-toplevel'], text=True).strip()).resolve()
    source = Path(sys.argv[1]).expanduser().resolve(strict=True)
    original_root = root
    if production or rehearsal:
        require(not source.is_relative_to(root), 'Insamlingen måste ligga utanför repot')
        clean()
        require(git('branch','--show-current')=='main', 'Kräver main')
        require(git('rev-parse','--abbrev-ref','@{upstream}')=='origin/main', 'Kräver origin/main')
        if production:
            require(shutil.which('gh'), 'GitHub CLI saknas')
            run('gh','auth','status')
            require(git('remote','get-url','origin').rstrip('/').endswith('skaterbosse/hockey.git') or git('remote','get-url','origin').rstrip('/').endswith('skaterbosse/hockey'), 'Fel origin')
            lock=open(Path(git('rev-parse','--absolute-git-dir'))/'teamroster.lock','a')
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            phase='rebase'
            run('git','pull','--rebase','origin','main')
            clean()
            require(git('rev-parse','HEAD')==git('rev-parse','origin/main'), 'Lokala commits finns; hantera dem först')
        else:
            local_history=publication_extras()
            # Clone only committed local content; no remote contact.
            sandbox=Path(tempfile.mkdtemp(prefix='TeamRoster_publish_test_'))
            run('git','clone','--no-local','--branch','main',root,sandbox/'repo')
            root=sandbox/'repo'
            run('git','config','user.name','TeamRoster test')
            run('git','config','user.email','test@example.invalid')
            for x,h in local_history.items():
                require(digest(original_root/x)==h,'Historik ändrad: '+x)
                (root/x).parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(original_root/x,root/x)
            print('Isolerat testrepo:',root,flush=True)
        base_sha=git('rev-parse','HEAD')
        protected=publication_extras()
        print(f'[OK] {len(protected)} ignorerade historikfiler skyddas',flush=True)
    phase='update'
    season = '2026-2027' 
    teamfile = root/'ep_rosters/lag_2026_2027.txt'
    seriesfile = root/'ep_rosters/serier_logos.txt'
    for p in [teamfile, seriesfile, root/'scripts/getTeamRosters.py',root/'scripts/makeTeamCatalog.py']:
        require(p.is_file(), f'Saknas: {p}')
    data = json.loads((source/'collection.json').read_text(encoding='utf-8'))
    started = datetime.datetime.fromisoformat(data['started'].replace('Z','+00:00')).astimezone(ZoneInfo('Europe/Stockholm'))
    allow_empty = (4, 1) <= (started.month, started.day) <= (8, 15)
    require(bool(data.get('completed')), 'Insamlingen är inte slutförd. Komplettera och exportera igen.')
    expected = {}
    for line in teamfile.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith('#'): continue
        parts = [p.strip() for p in line.split(';')]
        require(len(parts)>=6 and parts[0] not in expected, 'Ogiltig eller duplicerad lagrad: '+line)
        expected[parts[0]]=parts
    teams=data['teams']; urls=[t['url'] for t in teams]
    require(bool(urls) and len(set(urls))==len(urls), 'Tom laglista eller dubbletter i loggen')
    require(set(data['saved'])==set(urls), 'Sparade lag matchar inte insamlingslistan')
    mapping={}
    for line in (source/'offline.txt').read_text(encoding='utf-8').splitlines():
        if not line.strip(): continue
        url,path=line.split(';',1)
        require(url not in mapping, 'Dubblett i offline.txt: '+url)
        mapping[url]=path
    require(set(mapping)==set(urls), 'offline.txt matchar inte collection.json')
    if production or rehearsal: require(set(urls)==set(expected), 'Produktionsläge kräver exakt hela aktuella laglistan')
    work=Path(tempfile.mkdtemp(prefix='TeamRoster_dry_run_'))
    require(not work.is_relative_to(root), 'Testkatalog får inte ligga i repot')
    print(mode+' – '+('produktion' if production else 'ingen extern publicering'),flush=True)
    print('Testkatalog:',work,flush=True)
    print('Insamling:',started.strftime('%Y-%m-%d %H:%M:%S'),flush=True)
    html_dir=work/'html'; html_dir.mkdir(); output=work/'output'; output.mkdir()
    parser=runpy.run_path(str(root/'scripts/getTeamRosters.py'))['parse_roster_from_html']
    def plain(v): return ' '.join(html_lib.unescape(re.sub(r'<[^>]*>','',v)).split())
    class PageIdentity(HTMLParser):
        def __init__(self):
            super().__init__(); self.canonicals=[]
        def handle_starttag(self, tag, attrs):
            a=dict(attrs)
            if tag=='link' and 'canonical' in (a.get('rel') or '').lower().split():
                self.canonicals.append(a.get('href') or '')
    def team_path(url):
        u=urlsplit(url)
        if u.scheme!='https' or u.netloc!='www.eliteprospects.com' or u.query or u.fragment: return None
        m=re.fullmatch(r'/team/(\d+)/([^/]+)(?:/(\d{4}-\d{4}))?/?',u.path)
        if not m or (m.group(3) and m.group(3)!=season): return None
        return m.group(1,2)
    def validate_candidate(p, url):
        if p.stat().st_size==0: return 'HTML-fil är tom (0 byte)'
        raw=p.read_text(encoding='utf-8')
        title=re.search(r'<title\b[^>]*>(.*?)</title>',raw,re.I|re.S)
        title_text=plain(title.group(1)) if title else ''
        if re.search(r'just a moment|vänta|quick check at the blue line',title_text,re.I) or re.search(r'<h1\b[^>]*>\s*Quick check at the blue line',raw,re.I): return 'Cloudflare-felsida'
        identity=PageIdentity(); identity.feed(raw)
        expected_path=team_path(url)
        if not expected_path or not identity.canonicals: return 'Lagets canonical URL saknas eller är ogiltig'
        if any(team_path(v)!=expected_path for v in identity.canonicals):
            return 'Canonical URL avviker: förväntad '+url+'; hittad '+', '.join(identity.canonicals)
        if parser(raw,season,False): return None
        if not allow_empty: return '0 spelare utanför tillåten period (1 april–15 augusti)'
        headings=re.findall(r'<h2\b[^>]*>(.*?)</h2>',raw,re.I|re.S)
        if any(season in plain(h) and 'Roster' in plain(h) for h in headings) and re.search(r'Roster</h2>.{0,2500}?No Data Found',raw,re.S|re.I): return None
        return '0 spelare utan verifierad tom roster'
    rows=[]; offline=[]; originals={}; names=set(); duplicates=0; validation_errors=[]
    for t in teams:
        url=t['url']; require(url in expected, 'Okänt lag: '+url)
        parts=expected[url]; name=norm(parts[1]); require(name==norm(t['file']) and Path(name).name==name and name.endswith('.txt'), 'Fel filnamn: '+name)
        require(name not in names, 'Duplicerat filnamn: '+name); names.add(name)
        require(mapping[url]==data['saved'][url]['path'], 'Sökvägar skiljer sig: '+url)
        base=name[:-4]; pattern=re.compile(re.escape(base)+r'(?: ?\(\d+\))?\.html$')
        candidates=[p for p in source.iterdir() if pattern.fullmatch(norm(p.name)) and p.is_file() and not p.is_symlink()]
        if not candidates:
            validation_errors.append('HTML-fil saknas: '+base+'.html'); continue
        candidates.sort(key=lambda p:(-p.stat().st_size,norm(p.name)!=base+'.html',p.name))
        duplicates+=len(candidates)-1
        chosen=None; errors=[]
        for candidate in candidates:
            if chosen is not None:
                print(f'[DUBBLETT] Väljer bort {candidate.name}: mindre fil eller likvärdig storlek',flush=True)
                continue
            try: reason=validate_candidate(candidate,url)
            except Exception as e: reason=str(e)
            if reason:
                errors.append(f'{candidate.name}: {reason}')
                print(f'[VARNING] {errors[-1]}',flush=True)
            else: chosen=candidate
        if chosen is None:
            validation_errors.append('Ingen giltig HTML-fil för '+base+'.html: '+'; '.join(errors)); continue
        target=html_dir/(base+'.html'); shutil.copy2(chosen,target)
        originals[chosen]=digest(target)
        rows.append(';'.join(parts)); offline.append(url+';'+str(target))
        print(f'[OK] {t["name"]}: {chosen.name} ({chosen.stat().st_size} byte)',flush=True)
    if validation_errors:
        for error in validation_errors: print('[FEL] '+error,flush=True)
        raise RuntimeError(f'{len(validation_errors)} lag underkända av {len(teams)}. Ingen extrahering startad.')
    (work/'teams.txt').write_text('\n'.join(rows)+'\n',encoding='utf-8')
    (work/'offline.txt').write_text('\n'.join(offline)+'\n',encoding='utf-8')
    # Full rehearsals retain history; subset rehearsals deliberately use fresh aggregates.
    if set(urls)==set(expected) and (root/'ep_rosters/output').is_dir():
        shutil.copytree(root/'ep_rosters/output',output,dirs_exist_ok=True)
    previous_diffs={p.name:digest(p) for p in output.glob('*_diff_*.txt') if p.is_file()}
    print(f'[OK] {len(teams)} lag, {duplicates} extra dubbletter (original orörda)',flush=True)
    run(sys.executable,root/'scripts/getTeamRosters.py','-tf',work/'teams.txt','-of',work/'offline.txt','-od',output,'-s',season,'-dbg')
    new_diffs=[p.name for p in output.glob('*_diff_*.txt') if p.name not in previous_diffs]
    if production or rehearsal:
        for name,h in previous_diffs.items():
            require((output/name).is_file() and digest(output/name)==h,'Befintlig diff ändrades: '+name)
        require(len(new_diffs)==2 and all(re.fullmatch(r'(?:alla_spelare|lag_summering)_'+season+r'_diff_\d{8}_\d{6}\.txt',n) for n in new_diffs),'Oväntade nya diff-filer: '+str(new_diffs))
    total=0; aggregate=[]
    for row in rows:
        name=norm(row.split(';')[1]); lines=(output/name).read_text(encoding='utf-8').splitlines()
        if not lines:
            require(allow_empty, '0 spelare utanför tillåten period (1 april–15 augusti): '+name)
            raw=(html_dir/(name[:-4]+'.html')).read_text(encoding='utf-8')
            reason=validate_candidate(html_dir/(name[:-4]+'.html'),row.split(';')[0])
            require(reason is None, 'Tom roster: '+str(reason)+': '+name)
            print('[VARNING] 0 spelare accepteras under sommarperioden: '+name,flush=True)
        seen=set()
        for line in lines:
            p=line.split(';'); require(len(p)==4 and p[0].startswith('https://www.eliteprospects.com/player/') and bool(p[1].strip()) and re.fullmatch(r'(?:G|D|LD|RD|C|F|W|LW|RW)(?:/(?:G|D|LD|RD|C|F|W|LW|RW))*',p[2]) and re.fullmatch(r'\d{4}',p[3]), 'Ogiltig spelarrad: '+name)
            require(p[0] not in seen,'Duplicerad spelare: '+name); seen.add(p[0]); aggregate.append(name+';'+line)
        total+=len(lines)
    require([norm(x) for x in (output/f'alla_spelare_{season}.txt').read_text(encoding='utf-8').splitlines()]==[norm(x) for x in aggregate],'Spelaraggregatet stämmer inte')
    print(f'[OK] {total} spelarrader i {len(teams)} lag',flush=True)
    if (root/'logos').is_dir(): (work/'logos').symlink_to(root/'logos',target_is_directory=True)
    run(sys.executable,root/'scripts/makeTeamCatalog.py','-o',work/'SeriesAndTeams.html','-tf',work/'teams.txt','-if',output,'-s',season,'-sf',seriesfile,'-lp','./logos/','-lp_script',root/'logos','-hs','2026-04-11 01:00')
    require((work/'SeriesAndTeams.html').stat().st_size>0,'Tom HTML-katalog')
    print('[OK] HTML-katalog skapad')
    print('Planerat commit: TeamRoster; '+started.strftime('%Y-%m-%d %H:%M:%S'))
    if not (production or rehearsal):
        print('[SKIP] Rebase, commit, push och radering av original')
        print('DRY-RUN slutförd:',work)
    else:
        phase='install'
        clean()
        require(git('rev-parse','HEAD')==base_sha,'HEAD ändrades under bearbetningen')
        dest=root/'ep_rosters/output'
        # Never overwrite untracked files or symlinks in publication paths.
        require(publication_extras()==protected,'Ignorerad historik ändrades under bearbetningen')
        for x,h in protected.items():
            p=output/Path(x).name
            require(p.is_file() and digest(p)==h,'Historik skulle ändras: '+x)
        require(not dest.is_symlink() and not (root/'SeriesAndTeams.html').is_symlink(), 'Symbolisk länk i publiceringsområdet')
        for p in output.rglob('*'):
            require(not p.is_symlink(), 'Symbolisk länk i arbetsresultat')
            q=dest/p.relative_to(output)
            require(not q.is_symlink(), 'Symbolisk länk i produktionsresultat')
        protected_names={Path(x).name for x in protected}
        shutil.copytree(output,dest,dirs_exist_ok=True,ignore=lambda directory,names: protected_names.intersection(names) if Path(directory)==output else set())
        shutil.copy2(work/'SeriesAndTeams.html',root/'SeriesAndTeams.html')
        run('git','add','--','ep_rosters/output','SeriesAndTeams.html')
        for name in sorted(new_diffs):
            run('git','add','-f','--','ep_rosters/output/'+name)
            print('[OK] Ny diff inkluderad i Git: '+name,flush=True)
        require(publication_extras()==protected,'Skyddad historik ändrades vid installation')
        phase='commit'
        require(bool(git('diff','--cached','--name-only')), 'Inga ändringar att publicera')
        run('git','commit','-m','TeamRoster; '+started.strftime('%Y-%m-%d %H:%M:%S'))
        sha=git('rev-parse','HEAD')
        if rehearsal:
            print('[OK] Lokal testcommit:',sha)
            print('[SKIP] Extern push, Pages och radering')
        else:
            phase='push'
            run('git','push','origin','HEAD:main')
            phase='Pages'
            # Manual workflow checks out current main. Match the exact run via dispatch response.
            repo='skaterbosse/hockey'
            result=subprocess.check_output(['gh','api','--method','POST',f'repos/{repo}/actions/workflows/DeployPagesOnly.yml/dispatches','-f','ref=main','-F','return_run_details=true'],cwd=root,text=True)
            details=json.loads(result)
            run_id=details.get('workflow_run_id') or details.get('id')
            require(run_id,'Ingen entydig workflow-run returnerades; kontrollera Actions manuellt')
            run('gh','run','watch',str(run_id),'--repo',repo,'--exit-status')
            phase='verify'
            wanted=digest(work/'SeriesAndTeams.html')
            for attempt in range(12):
                try:
                    req=urllib.request.Request('https://www.localsport.se/SeriesAndTeams.html?teamroster='+sha+'&attempt='+str(attempt),headers={'Cache-Control':'no-cache'})
                    with urllib.request.urlopen(req,timeout=20) as response: actual=hashlib.sha256(response.read()).hexdigest()
                    if actual==wanted: break
                except Exception as e: print('Verifiering:',e,flush=True)
                time.sleep(10)
            else: raise RuntimeError('Publicerad HTML matchar inte; original behålls')
            print('[OK] Publicerad HTML verifierad med SHA-256',flush=True)
            phase='cleanup'
            # Only selected, unchanged originals; leave duplicates and unrelated HTML intact.
            for p,h in originals.items():
                require(p.is_file() and not p.is_symlink() and digest(p)==h,'Original ändrat: '+str(p))
            for p in originals: p.unlink()
            print('[OK] Validerade HTML-original raderade; metadata och övriga filer kvar')
        print('Slutförd:',work)
except Exception as e:
    print('FEL:',e,file=sys.stderr)
    if work: print('Arbetskopior kvar:',work,file=sys.stderr)
    print('Avbrutet i steg:',phase,file=sys.stderr)
    print('Kontrollera git status och arbetskopior innan omkörning. Ingen automatisk återställning.',file=sys.stderr)
    sys.exit(1)
PY

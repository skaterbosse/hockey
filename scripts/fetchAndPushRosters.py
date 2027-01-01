#!/usr/bin/env python3
"""Collect rendered team rosters via installed Chrome extension; use existing publisher."""
import argparse
import datetime as dt
import hashlib
import hmac
import fcntl
import json
import os
import re
import runpy
import secrets
import subprocess
import sys
import tempfile
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo
from html.parser import HTMLParser

SEASON = "2026-2027"  # Same season as updateTeamRosters.sh v1.5
TZ = ZoneInfo("Europe/Stockholm")
HOST = "127.0.0.1"
PORT = 8765
MAX_BODY = 72_000_000
MAX_RESUME_AGE = dt.timedelta(hours=24)
TEAM_URL = re.compile(r"https://www\.eliteprospects\.com/team/(\d+)/([\w-]+)/(\d{4}-\d{4})/?")
POSITION = re.compile(r"(?:G|D|LD|RD|C|F|W|LW|RW)(?:/(?:G|D|LD|RD|C|F|W|LW|RW))*")
PLAYER_URL = re.compile(r"https://www\.eliteprospects\.com/player/(\d+)(?:/[^\s;]*)?")
BLOCKED = re.compile(r"just a moment|vänta|quick check at the blue line|access denied|too many requests|verify you are human|attention required|request blocked", re.I)


def now():
    return dt.datetime.now(TZ)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write_atomic(path, text):
    fd, filename = tempfile.mkstemp(prefix="."+path.name+".", dir=path.parent)
    temp = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def load_teams(path, season=SEASON):
    teams, urls, names = [], set(), set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = [p.strip() for p in line.split(";")]
        require(len(parts) >= 6, f"Fel lagrad {lineno}: minst sex fält krävs")
        url, file, _, _, name, *_ = parts
        m = TEAM_URL.fullmatch(url)
        require(m and m[3] == season, f"Ogiltig lagadress eller säsong på rad {lineno}: {url}")
        file = unicodedata.normalize("NFC", file)
        require(file.endswith(".txt") and Path(file).name == file and "\\" not in file and bool(name),
                f"Ogiltigt namn eller filnamn på rad {lineno}")
        require(url not in urls and file not in names, f"Dubblett på rad {lineno}")
        urls.add(url)
        names.add(file)
        teams.append({"url": url, "file": file, "name": name, "slug": m[2]})
    require(teams, "Laglistan är tom.")
    return teams


class Identity(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonicals = []
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "link" and "canonical" in (values.get("rel") or "").lower().split():
            self.canonicals.append(values.get("href") or "")
        if tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def team_key(url):
    m = re.fullmatch(r"https://www\.eliteprospects\.com/team/(\d+)/([\w-]+)(?:/(\d{4}-\d{4}))?/?", url)
    return (m[1], m[2]) if m and m[3] in (None, SEASON) else None


def validate_snapshot(data, team, parser, allow_empty):
    html = data.get("html")
    ids = data.get("player_ids")
    require(isinstance(html, str) and html and isinstance(ids, list), "HTML eller spelarlista saknas")
    require(len(ids) == len(set(ids)) and all(isinstance(x, str) and x.isdigit() for x in ids), "Ogiltiga spelar-ID")
    identity = Identity()
    identity.feed(html)
    require(not BLOCKED.search(identity.title), "Åtkomstkontroll eller blockering")
    key = team_key(team["url"])
    require(key and identity.canonicals and all(team_key(x) == key for x in identity.canonicals),
            "Canonical URL matchar inte laget")
    rows = parser(html, SEASON, False)
    parsed_ids = set()
    for row in rows:
        parts = row.split(";")
        require(len(parts) == 4 and bool(parts[1].strip()) and POSITION.fullmatch(parts[2])
                and re.fullmatch(r"\d{4}", parts[3]), "Ogiltig spelarrad i originalparser")
        m = PLAYER_URL.fullmatch(parts[0])
        require(m and m[1] not in parsed_ids, "Ogiltigt eller duplicerat spelar-ID i originalparser")
        parsed_ids.add(m[1])
    if not ids:
        require(allow_empty and data.get("empty") is True and not rows and
                re.search(r"Roster</h2>.{0,2500}?No Data Found", html, re.I | re.S),
                "Tom roster utan verifierad sommarroster")
    else:
        require(set(ids) == parsed_ids,
                f"Originalparser hittade {len(parsed_ids)} spelare, Chrome hittade {len(ids)} – avbryter för kontroll")
    return len(rows)


class Collection:
    def __init__(self, source, teams, parser, resume=False):
        self.source = source
        self.parser = parser
        self.teams = teams
        self.started = now()
        self.allow_empty = (4, 1) <= (self.started.month, self.started.day) <= (8, 15)
        self.token = secrets.token_urlsafe(32)
        self.data = {"started": self.started.isoformat(), "completed": False, "teams": teams,
                     "saved": {}, "errors": []}
        self.index = 0
        self.active = False
        self.claimed = False
        self.finished = False
        self.last = time.monotonic()
        if resume:
            self.restore()
        self.save()

    def restore(self):
        manifest = self.source / "collection.json"
        require(manifest.is_file() and not manifest.is_symlink(), "collection.json saknas")
        old = json.loads(manifest.read_text(encoding="utf-8"))
        require(old.get("completed") is False, "Endast en avbruten insamling kan återupptas")
        require(old.get("teams") == self.teams, "Laglistan avviker från den tidigare insamlingen")
        earlier = dt.datetime.fromisoformat(old["started"].replace("Z", "+00:00"))
        require(earlier.tzinfo is not None, "Tidzon saknas i tidigare insamling")
        require(dt.timedelta(0) <= now() - earlier <= MAX_RESUME_AGE,
                "Insamlingen är mer än 24 timmar gammal eller har en ogiltig tidsstämpel")
        require(old.get("last_error_kind") != "access_control" and not any(
            re.search(r"åtkomstkontroll|åtkomst nekad|åtkomst.*begränsad|blockering|too many requests|access denied|HTTP (401|403|429)", str(e), re.I)
            for e in old.get("errors", [])), "Tidigare åtkomstblockering: återuppta inte insamlingen. Kontrollera tillståndet hos EP.")
        saved = old.get("saved")
        require(isinstance(saved, dict), "Sparade poster saknas")
        index = len(saved)
        require(0 <= index <= len(self.teams), "Ogiltigt antal sparade lag")
        require(set(saved) == {t["url"] for t in self.teams[:index]},
                "Tidigare sparade lag måste vara en obruten följd i originalets lagordning")
        allow_empty = (4, 1) <= (earlier.astimezone(TZ).month, earlier.astimezone(TZ).day) <= (8, 15)
        for t in self.teams[:index]:
            entry = saved[t["url"]]
            expected = self.source / (t["file"][:-4] + ".html")
            require(expected.is_file() and not expected.is_symlink() and Path(entry["path"]).resolve() == expected.resolve(),
                    "Saknad eller felaktig HTML-fil: " + t["file"])
            raw = expected.read_bytes()
            if "sha256" in entry:
                require(hashlib.sha256(raw).hexdigest() == entry["sha256"], "HTML har förändrats: " + t["file"])
            html = raw.decode("utf-8")
            # v0.4 tracked the validated player count rather than the independent DOM IDs.
            if "player_ids" in entry:
                ids = entry["player_ids"]
            else:
                ids = []
                for row in self.parser(html, SEASON, False):
                    match = PLAYER_URL.fullmatch(row.split(";")[0])
                    require(match, "Ogiltigt spelar-ID i sparad HTML")
                    ids.append(match[1])
            count = validate_snapshot({"html": html, "player_ids": ids, "empty": not ids}, t, self.parser, allow_empty)
            require(count == entry["players"], "Spelarantalet i sparad HTML avviker: " + t["file"])
            entry["sha256"] = hashlib.sha256(raw).hexdigest()
        offline = self.source / "offline.txt"
        require(offline.is_file() and not offline.is_symlink(), "offline.txt saknas")
        expected_map = "".join(f"{t['url']};{saved[t['url']]['path']}\n" for t in self.teams[:index])
        require(offline.read_text(encoding="utf-8") == expected_map, "offline.txt matchar inte den tidigare insamlingen")
        old.setdefault("attempt_history", []).append({
            "resumed_at": now().isoformat(),
            "saved_before_resume": index,
            "previous_errors": old.get("errors", []),
            "previous_error_kind": old.get("last_error_kind"),
            "previous_diagnostic": old.get("last_diagnostic")})
        old["errors"] = []
        old.pop("last_error_kind", None)
        old.pop("last_diagnostic", None)
        self.started, self.allow_empty, self.index, self.data = earlier, allow_empty, index, old

    def log(self, message):
        print(message, flush=True)
        with (self.source / "collection.log").open("a", encoding="utf-8") as f:
            f.write(f"{now():%Y-%m-%d %H:%M:%S} {message}\n")

    def save(self):
        write_atomic(self.source / "collection.json", json.dumps(self.data, ensure_ascii=False, indent=2) + "\n")
        write_atomic(self.source / "offline.txt", "".join(
            f"{team['url']};{self.data['saved'][team['url']]['path']}\n"
            for team in self.teams if team["url"] in self.data["saved"]))

    def fail(self, reason, kind="local_error", diagnostic=None, fragment=None):
        if self.finished:
            return
        reason = str(reason)[:2000]
        self.data["errors"].append(reason)
        self.data["completed"] = False
        self.data["last_error_kind"] = kind
        team = self.teams[self.index] if self.index < len(self.teams) else None
        meta = diagnostic.copy() if isinstance(diagnostic, dict) else {}
        raw = meta.pop("raw_html", None)
        stamp = now().strftime("%Y%m%d_%H%M%S_%f")
        folder = self.source / "errors" / (f"{stamp}_{self.index+1:03d}_" + (team["slug"] if team else "terminal"))
        try:
            folder.mkdir(parents=True, mode=0o700, exist_ok=False)
            raw_path = folder / "last_raw.html"
            if isinstance(raw, str) and raw:
                write_atomic(raw_path, raw)
                meta["raw_html_file"] = raw_path.name
                meta["raw_html_bytes"] = raw_path.stat().st_size
            else:
                meta["raw_html_file"] = None
                meta.setdefault("capture_error", "Ingen rå HTML tillgänglig från Chrome.")
            if isinstance(fragment, str) and fragment:
                write_atomic(folder / "roster_fragment.html", fragment)
            meta.update({"reason": reason, "error_kind": kind,
                         "team": team, "index": self.index+1, "total": len(self.teams),
                         "failed_at": now().isoformat(),
                         "html_type": "Rendered DOM snapshot (not original HTTP response body)"})
            write_atomic(folder / "error.json", json.dumps(meta, ensure_ascii=False, indent=2)+"\n")
            self.data["last_diagnostic"] = str(folder / "error.json")
        except Exception as e:
            self.log("[VARNING] Kunde inte spara all feldiagnostik: " + str(e))
        self.save()
        self.finished = True
        self.log("[FEL] " + reason)
        if self.data.get("last_diagnostic"):
            self.log("  Feldiagnostik: " + self.data["last_diagnostic"])
            if meta.get("raw_html_file"):
                self.log("  Sista HTML: " + str(folder / meta["raw_html_file"]))
            else:
                self.log("  HTML saknas: " + str(meta.get("capture_error") or "Ej tillgänglig"))

    def post(self, path, body):
        require(not self.finished, "Jobbet är redan avslutat")
        if path == "/failure":
            self.fail(body.get("error", "Okänt fel"), body.get("error_kind", "terminal_error"),
                      body.get("diagnostic"))
            return
        if path == "/start":
            require(self.claimed and self.index < len(self.teams) and not self.active and
                    body.get("index") == self.index, "Fel lagordning")
            self.active = True
            self.log(f"{self.index+1}/{len(self.teams)} {self.teams[self.index]['slug']}")
        elif path == "/team":
            require(self.active and self.index < len(self.teams) and body.get("index") == self.index,
                    "Fel lagordning")
            team = self.teams[self.index]
            count = validate_snapshot(body, team, self.parser, self.allow_empty)
            path = self.source / (team["file"][:-4] + ".html")
            write_atomic(path, body["html"])
            self.data["saved"][team["url"]] = {"path": str(path), "players": count,
                                                "fetched_at": now().isoformat(),
                                                "player_ids": body["player_ids"],
                                                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            self.save()
            self.log(f"  OK: {count} spelare")
            self.index += 1
            self.active = False
        elif path == "/finish":
            require(self.index == len(self.teams) and not self.active, "Insamlingen är inte komplett")
            self.data["completed"] = True
            self.data["finished"] = now().isoformat()
            self.save()
            self.finished = True
        else:
            raise ValueError("Okänd endpoint")
        self.last = time.monotonic()


def make_handler(job):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, code, body, content_type="application/json; charset=utf-8"):
            raw = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            token = parse_qs(urlsplit(self.path).query).get("token", [""])[0]
            return self.headers.get("Host") == f"{HOST}:{PORT}" and hmac.compare_digest(token, job.token)

        def do_GET(self):
            if not self.authorized():
                return self.send(403, "Forbidden", "text/plain")
            path = urlsplit(self.path).path
            if path == "/run":
                return self.send(200, '<!doctype html><meta charset="utf-8"><title>LocalSport rosterinsamling</title>'
                                 '<h2>LocalSport rosterinsamling</h2><pre id="status">Väntar på tillägg v0.5…</pre>',
                                 "text/html; charset=utf-8")
            if path == "/job" and parse_qs(urlsplit(self.path).query).get("protocol") == ["5"] and not job.claimed and not job.finished:
                job.claimed = True
                job.last = time.monotonic()
                return self.send(200, json.dumps({"protocol": 5, "start_index": job.index, "teams": [
                    {**t, "allow_empty": job.allow_empty} for t in job.teams]}))
            return self.send(409, "Jobbet saknas eller har redan startats", "text/plain")

        def do_POST(self):
            if not self.authorized() or parse_qs(urlsplit(self.path).query).get("protocol") != ["5"]:
                return self.send(403, "Forbidden", "text/plain")
            body = {}
            try:
                n = int(self.headers.get("Content-Length", "0"))
                require(0 < n <= MAX_BODY, "Fel datastorlek")
                body = json.loads(self.rfile.read(n))
                require(isinstance(body, dict), "Fel dataformat")
                job.post(urlsplit(self.path).path, body)
            except Exception as e:
                details = body if isinstance(body, dict) else {}
                kind = "access_control" if re.search(r"Åtkomstkontroll eller blockering", str(e), re.I) else "validation"
                job.fail(str(e), kind, details.get("diagnostic"), details.get("html"))
                return self.send(400, str(e), "text/plain; charset=utf-8")
            self.send(200, '{"ok":true}')

    return Handler


PIPELINE = "pipeline.json"

def marker(source, root, phase, complete=False, reason=None):
    data = {"schema": 1, "source": str(source), "repo_root": str(root),
            "phase": phase, "complete": complete, "updated_at": now().isoformat()}
    if reason:
        data["reason"] = reason
    write_atomic(source / PIPELINE, json.dumps(data, ensure_ascii=False, indent=2)+"\n")

def latest_pipeline(base, root):
    if not base.is_dir():
        return None
    for p in sorted(base.glob("*/"+PIPELINE), key=lambda x:x.parent.name, reverse=True):
        if not p.is_file() or p.is_symlink() or p.parent.is_symlink():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("repo_root") != str(root):
            continue
        require(data.get("schema")==1 and data.get("source")==str(p.parent.resolve()), "Ogiltig pipeline-status")
        return p.parent.resolve(), data
    return None

def has_access_block(data):
    return data.get("last_error_kind")=="access_control" or any(
        re.search(r"åtkomstkontroll|åtkomst nekad|åtkomst.*begränsad|blockering|too many requests|access denied|HTTP (401|403|429)", str(e), re.I)
        for e in data.get("errors", []))

def choose_production(base, root):
    """One explicit invocation resumes the latest incomplete production job, never a dry-run."""
    last = latest_pipeline(base,root)
    if not last or last[1].get("complete"):
        return "new",None
    source,_ = last
    pub=source/"publication.json"
    if pub.exists():
        state=json.loads(pub.read_text(encoding="utf-8"))
        if state.get("stage")=="complete":
            marker(source,root,"complete",True)
            return "new",None
        return "pages",source
    manifest=source/"collection.json"
    require(manifest.is_file() and not manifest.is_symlink(),"Tidigare insamling saknar collection.json; kontrollera katalogen: "+str(source))
    old=json.loads(manifest.read_text(encoding="utf-8"))
    require(not has_access_block(old),
            "Föregående insamling stoppades av åtkomstkontroll/begränsning. Ingen automatisk återupptagning. Kontrollera tillståndet hos EP.")
    started=dt.datetime.fromisoformat(old["started"].replace("Z","+00:00"))
    require(started.tzinfo is not None and now()>=started,"Ogiltig tidigare insamlingstid")
    if now()-started>MAX_RESUME_AGE:
        print("Föregående insamling är mer än 24 timmar gammal. Behålls, ny aktuell insamling startas.",flush=True)
        marker(source,root,"expired",True,"Maximal ålder 24 timmar")
        return "new",None
    return ("publish" if old.get("completed") is True else "collect"),source

def call_publisher(root, source, publisher, mode):
    if mode=="--publish":
        marker(source,root,"publish")
    result=subprocess.run(["bash",str(publisher),mode,str(source)],cwd=root,
                          env={**os.environ,"TZ":"Europe/Stockholm"})
    if mode=="--publish" and result.returncode==0:
        state=json.loads((source/"publication.json").read_text(encoding="utf-8"))
        require(state.get("stage")=="complete","Publiceringsstatus saknar verifierad avslutning")
        marker(source,root,"complete",True)
    return result.returncode


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_const", const="--dry-run", dest="mode")
    modes.add_argument("--publish-test", action="store_const", const="--publish-test", dest="mode")
    modes.add_argument("--publish", action="store_const", const="--publish", dest="mode")
    p.set_defaults(mode="--dry-run")
    p.add_argument("--limit", type=int, help="Enbart de första N lagen (bara dry-run)")
    p.add_argument("--resume", type=Path, help="Återuppta avbruten insamling från angiven katalog (bara dry-run)")
    p.add_argument("--collect-only", action="store_true", help="Spara HTML utan att köra originalscriptet (bara dry-run)")
    p.add_argument("--collection-root", type=Path, default=Path.home() / "LocalSport" / "ep_collections")
    p.add_argument("--timeout", type=int, default=75, help="Maximal tid utan nytt livstecken, sekunder")
    args = p.parse_args()
    if args.limit is not None and (args.limit < 1 or args.mode != "--dry-run"):
        p.error("--limit kräver minst 1 och --dry-run")
    if args.resume is not None and (args.mode != "--dry-run" or args.limit is not None):
        p.error("--resume kräver --dry-run utan --limit")
    if args.collect_only and args.mode != "--dry-run":
        p.error("--collect-only är bara tillåtet med --dry-run")
    if args.timeout < 35:
        p.error("--timeout måste vara minst 35 sekunder")
    root = Path(__file__).resolve().parent.parent
    teamfile = root / "ep_rosters" / "lag_2026_2027.txt"
    original = root / "scripts" / "getTeamRosters.py"
    publisher = root / "scripts" / "updateTeamRosters.sh"
    for path in (teamfile, original, publisher):
        require(path.is_file(), f"Saknas: {path}")
    base = args.collection_root.expanduser().resolve()
    require(not base.is_relative_to(root), "Insamlingskatalogen måste ligga utanför repot")
    action, previous = "new",None
    if args.mode == "--publish":
        helper=root/"scripts/teamRosterPages.py"
        require(helper.is_file(), "Saknas: scripts/teamRosterPages.py (v0.7)")
        gitdir=Path(subprocess.check_output(["git","rev-parse","--absolute-git-dir"],cwd=root,text=True).strip())
        # This separate lock covers collection and post-push recovery across manual invocations.
        pipeline_lock=(gitdir/"teamroster-pipeline.lock").open("a")
        try:
            fcntl.flock(pipeline_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("En annan TeamRoster-produktionskörning pågår")
        action,previous=choose_production(base,root)
        if action=="pages":
            print("Återupptar tidigare publicering: "+str(previous),flush=True)
            result=subprocess.run([sys.executable,str(helper),"--resume",str(previous)],cwd=root)
            if result.returncode==0:
                state=json.loads((previous/"publication.json").read_text(encoding="utf-8"))
                require(state.get("stage")=="complete","Publiceringen är inte verifierad")
                marker(previous,root,"complete",True)
            return result.returncode
    if args.mode != "--dry-run":
        # Fail before consuming website resources when a known preflight would reject publication.
        git = lambda *a: subprocess.check_output(["git", *a], cwd=root, text=True).strip()
        require(git("branch", "--show-current") == "main", "Publiceringsläge kräver branch main")
        require(git("rev-parse", "--abbrev-ref", "@{upstream}") == "origin/main", "Kräver origin/main")
        require(not git("status", "--porcelain", "--untracked-files=no"), "Spårade ändringar måste hanteras före publicering")
    if action=="publish":
        print("Återupptar bearbetning/publicering av färdig insamling: "+str(previous),flush=True)
        return call_publisher(root,previous,publisher,args.mode)
    if action=="collect":
        print("Återupptar tidigare avbruten insamling: "+str(previous),flush=True)
        args.resume=previous
    teams = load_teams(teamfile)
    if args.limit is not None:
        teams = teams[:args.limit]
    parser = runpy.run_path(str(original))["parse_roster_from_html"]
    if args.resume:
        source = args.resume.expanduser().resolve(strict=True)
        require(source.is_dir() and not source.is_relative_to(root), "Insamlingskatalogen måste ligga utanför repot")
        job = Collection(source, teams, parser, resume=True)
        job.log(f"Återupptar: {job.index}/{len(teams)} tidigare lag återvaliderade")
    else:
        base.mkdir(parents=True, exist_ok=True)
        source = base / now().strftime("%Y%m%d_%H%M%S")
        source.mkdir(mode=0o700)
        job = Collection(source, teams, parser)
    if args.mode=="--publish":
        marker(source,root,"collect")
    job.log(f"Start: {len(teams)} lag, {args.mode}")
    job.log(f"Insamling: {source}")
    job.log("Paus mellan lag: 2–3,5 sekunder")
    try:
        with HTTPServer((HOST, PORT), make_handler(job)) as server:
            server.timeout = 0.5
            url = f"http://{HOST}:{PORT}/run?token={job.token}"
            subprocess.run(["open", "-a", "Google Chrome", url], check=True)
            job.log("Chrome startad. Väntar på tillägg v0.5…")
            while not job.finished:
                if time.monotonic() - job.last > args.timeout:
                    job.fail("Timeout – kontrollera Chrome-tillägget och den öppna fliken")
                    break
                server.handle_request()
    except KeyboardInterrupt:
        job.fail("Avbruten av användaren")
    except Exception as e:
        job.fail(str(e))
    if not job.data["completed"]:
        job.log(f"Ingen publicering. {job.index}/{len(teams)} lag sparade i {source}")
        return 1
    total = sum(v["players"] for v in job.data["saved"].values())
    job.log(f"Insamling klar: {len(teams)} lag, {total} spelarrader")
    if args.collect_only:
        job.log("Originalscriptet körs inte (--collect-only).")
        return 0
    job.log(f"Kör originalscriptet: {args.mode}")
    code = call_publisher(root,source,publisher,args.mode)
    job.log("Originalscriptet klart." if code == 0 else
            f"Originalscriptet avslutades med felkod {code}. Kontrollera dess logg före nytt försök.")
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        print(f"[FEL] {e}", file=sys.stderr)
        sys.exit(1)

#!/usr/bin/env python3
"""Stateful post-push GitHub Pages publication and verification for LocalSport."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

REPO = "skaterbosse/hockey"
WORKFLOW = "DeployPagesOnly.yml"
WEBSITE = "https://www.localsport.se/SeriesAndTeams.html"
MIRROR = "https://skaterbosse.github.io/hockey/SeriesAndTeams.html"
STATE = "publication.json"
SHA = re.compile(r"[0-9a-f]{40,64}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def log(message):
    print(message, flush=True)


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def store(source, state):
    state["updated_at"] = utc()
    fd, filename = tempfile.mkstemp(prefix=".publication-", dir=source)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(filename, source / STATE)
    finally:
        Path(filename).unlink(missing_ok=True)


def load(source):
    path = source / STATE
    require(path.is_file() and not path.is_symlink(), f"Saknar {path}")
    state = json.loads(path.read_text(encoding="utf-8"))
    require(state.get("schema") == 1 and state.get("repo") == REPO and state.get("workflow") == WORKFLOW,
            "Okänd publiceringsstatus")
    require(state.get("source") == str(source), "Insamlingskatalogen har flyttats")
    require(isinstance(state.get("commit"), str) and SHA.fullmatch(state["commit"]), "Ogiltig commit")
    require(isinstance(state.get("html_sha256"), str) and DIGEST.fullmatch(state["html_sha256"]), "Ogiltig kontrollsumma")
    require(state.get("stage") in {"commit_created","pushed","dispatch_pending","dispatched","workflow_success","verified","complete"},
            "Okänt publiceringssteg")
    require(state.get("run_id") is None or re.fullmatch(r"[1-9]\d*", str(state["run_id"])), "Ogiltigt workflow-ID")
    files = state.get("originals")
    require(isinstance(files, dict) and bool(files), "Saknar lista för lokala HTML-original")
    for name,h in files.items():
        require(Path(name).name == name and name.endswith(".html") and DIGEST.fullmatch(h), "Ogiltig originalfil i status")
    return state


def begin(source, work, commit, originals, base_sha=None):
    require(not (source / STATE).exists(), "Denna insamling har redan en publiceringsstatus; kör --resume istället")
    state = {"schema": 1, "repo": REPO, "workflow": WORKFLOW, "source": str(source),
             "work": str(work), "commit": commit, "base_sha": base_sha, "stage": "commit_created", "created_at": utc(),
             "html_sha256": digest(work / "SeriesAndTeams.html"),
             "originals": {p.name: h for p,h in originals.items()}, "run_id": None}
    store(source, state)
    return state


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True, timeout=60).strip()


def remote_sha(root):
    output = git(root, "ls-remote", "--exit-code", "origin", "refs/heads/main")
    sha = output.split()[0]
    require(SHA.fullmatch(sha), "Kunde inte fastställa origin/main")
    return sha


class APIError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def gh_json(root, *args):
    command = ["gh","api","--hostname","github.com",*args]
    try:
        result = subprocess.run(command, cwd=root, text=True, capture_output=True, timeout=40)
    except subprocess.TimeoutExpired as e:
        raise APIError("GitHub API timeout") from e
    if result.returncode:
        # CLI's stderr includes 'HTTP 404' on a not-yet-visible run.
        match = re.search(r"HTTP (\d{3})", result.stderr+" "+result.stdout)
        raise APIError((result.stderr or result.stdout).strip()[:1500] or "GitHub API-fel",
                       int(match[1]) if match else None)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise APIError("GitHub API returnerade inte giltig JSON") from e


def mark_pushed(source, state):
    state["stage"] = "pushed"
    store(source, state)
    log("[OK] Git-push sparad i " + str(source / STATE))


def dispatch(root, source, state):
    require(state["stage"] == "pushed" and state.get("run_id") is None, "Deploy får endast startas en gång")
    require(remote_sha(root) == state["commit"], "origin/main har ändrats; startar inte deploy för fel commit")
    # Persist BEFORE sending a non-idempotent POST. On ambiguous response, never send a second POST automatically.
    state["stage"] = "dispatch_pending"
    state["dispatch_requested_at"] = utc()
    store(source, state)
    log("Startar DeployPagesOnly för main…")
    result = gh_json(root, "--method", "POST",
                     f"repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches",
                     "-f", "ref=main", "-F", "return_run_details=true")
    run_id = result.get("workflow_run_id") or result.get("id")
    require(run_id and re.fullmatch(r"[1-9]\d*", str(run_id)), "Ingen entydig workflow-run: kontrollera Actions manuellt")
    state["run_id"] = str(run_id)
    state["stage"] = "dispatched"
    store(source, state)
    log(f"[OK] DeployPagesOnly startad: https://github.com/{REPO}/actions/runs/{run_id}")


def check_run_identity(run, state):
    require(str(run.get("id")) == str(state["run_id"]), "Fel workflow-ID")
    require(run.get("head_sha") == state["commit"], "Workflow körs för en annan commit")
    require(run.get("head_branch") == "main" and run.get("event") == "workflow_dispatch", "Fel gren eller workflow-event")
    path = str(run.get("path") or "").split("@", 1)[0]
    if path:
        require(path == ".github/workflows/"+WORKFLOW, "Fel workflow-fil")
    else:
        require(run.get("name") == "DeployPagesOnly", "Workflow-identitet saknas")


def discover_pending_run(root, source, state):
    # Read-only recovery after the dispatch response was lost. Never POST twice.
    require(state.get("dispatch_requested_at"), "Dispatch-tid saknas")
    requested=dt.datetime.fromisoformat(state["dispatch_requested_at"])
    result=gh_json(root, f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?branch=main&event=workflow_dispatch&head_sha={state['commit']}&per_page=100")
    matches=[]
    for run in result.get("workflow_runs",[]):
        try:
            created=dt.datetime.fromisoformat(run["created_at"].replace("Z","+00:00"))
            if created < requested-dt.timedelta(seconds=5):
                continue
            trial={**state,"run_id":str(run["id"])}
            check_run_identity(run,trial)
            matches.append(str(run["id"]))
        except (ValueError,TypeError,KeyError,RuntimeError):
            continue
    require(result.get("total_count",len(matches)) <= 100 and len(set(matches))==1,
            "Ingen entydig deploy kunde identifieras. Kontrollera Actions och ange --run-id; startar inte dubbla deployer.")
    state["run_id"]=matches[0]
    state["stage"]="dispatched"
    store(source,state)
    log("[OK] Tidigare deploy återfunnen: "+state["run_id"])

def wait_for_run(root, source, state, timeout=600, grace_404=90, interval=5):
    require(state.get("run_id"), "Workflow-ID saknas: kontrollera GitHub Actions")
    start = time.monotonic()
    seen = False
    last_status = None
    while time.monotonic() - start < timeout:
        try:
            run = gh_json(root, f"repos/{REPO}/actions/runs/{state['run_id']}")
        except APIError as e:
            if e.status == 404 and not seen and time.monotonic()-start < grace_404:
                log("  Workflow-ID ännu inte tillgängligt (HTTP 404); väntar 5 sekunder.")
                time.sleep(interval)
                continue
            if (e.status is not None and 500 <= e.status < 600) and time.monotonic()-start < timeout:
                log(f"  Tillfälligt GitHub-fel HTTP {e.status}; väntar.")
                time.sleep(interval)
                continue
            raise
        seen = True
        check_run_identity(run, state)
        status = run.get("status")
        if status != last_status:
            log(f"  DeployPagesOnly: {status}")
            last_status = status
        if status == "completed":
            conclusion = run.get("conclusion")
            state["conclusion"] = conclusion
            store(source, state)
            require(conclusion == "success", f"DeployPagesOnly avslutades med {conclusion}; HTML-original bevaras")
            state["stage"] = "workflow_success"
            store(source, state)
            log("[OK] DeployPagesOnly slutförd")
            return
        time.sleep(interval)
    raise RuntimeError("Timeout vid övervakning av DeployPagesOnly. Återuppta endast verifieringen.")


def fetch_digest(url, commit, attempt):
    req = urllib.request.Request(url+"?teamroster="+commit+"&attempt="+str(attempt),
                                 headers={"Cache-Control":"no-cache"})
    with urllib.request.urlopen(req,timeout=20) as response:
        return hashlib.sha256(response.read()).hexdigest()


def verify_website(source, state, attempts=12, interval=10):
    wanted = state["html_sha256"]
    for attempt in range(attempts):
        try:
            actual = fetch_digest(WEBSITE, state["commit"], attempt)
            if actual == wanted:
                state["website"] = WEBSITE
                state["stage"] = "verified"
                store(source,state)
                log("[OK] Publicerad HTML på LocalSport.se verifierad med SHA-256")
                return
            log("  Webbsidan har ännu inte förväntad SHA-256; väntar.")
        except Exception as e:
            log("  Verifiering: "+str(e))
        if attempt+1 < attempts:
            time.sleep(interval)
    # Mirror is useful diagnostics, but cannot substitute for the original canonical site verification.
    try:
        mirror = fetch_digest(MIRROR,state["commit"],0)
        log("GitHub Pages-adress: "+("SHA-256 matchar" if mirror==wanted else "SHA-256 avviker"))
    except Exception as e:
        log("GitHub Pages-adress: "+str(e))
    raise RuntimeError("Publicerad HTML på LocalSport.se matchar inte. HTML-original behålls.")


def cleanup(source, state):
    require(state["stage"] == "verified", "Publiceringen är inte verifierad")
    # User's existing v1.5 policy: only selected originals after verification, never other files.
    for name,h in state["originals"].items():
        p=source/name
        # A previous cleanup may have been interrupted. Missing originals are already gone.
        if p.exists() or p.is_symlink():
            require(p.is_file() and not p.is_symlink() and digest(p)==h,"Original ändrat: "+str(p))
    for name in state["originals"]:
        p=source/name
        p.unlink(missing_ok=True)
    state["stage"]="complete"
    state["completed_at"]=utc()
    store(source,state)
    log("[OK] Validerade HTML-original raderade; metadata och feldumpar kvar")


def finish(root, source, state):
    if state["stage"] == "complete":
        log("[OK] Publiceringen är redan verifierad")
        return
    if state["stage"] == "commit_created":
        # Retry only the interrupted non-force push of the exact existing commit, if safe.
        current=remote_sha(root)
        if current!=state["commit"]:
            require(state.get("base_sha") and current==state["base_sha"],
                    "origin/main har ändrats eller bascommit saknas; ingen automatisk ompush.")
            require(git(root,"branch","--show-current")=="main" and
                    git(root,"rev-parse","--abbrev-ref","@{upstream}")=="origin/main" and
                    git(root,"rev-parse","HEAD")==state["commit"] and
                    git(root,"rev-parse","HEAD^")==state["base_sha"] and
                    not git(root,"status","--porcelain","--untracked-files=no"),
                    "Lokalt git-läge har ändrats; ingen automatisk ompush.")
            log("Återupptar den tidigare avbrutna pushen av samma commit.")
            subprocess.run(["git","push","origin","HEAD:main"],cwd=root,check=True)
            require(remote_sha(root)==state["commit"],"Push kunde inte verifieras")
        mark_pushed(source,state)
    if state["stage"] == "pushed":
        dispatch(root,source,state)
    if state["stage"] == "dispatch_pending":
        if not state.get("run_id"):
            discover_pending_run(root,source,state)
        else:
            state["stage"]="dispatched"
            store(source,state)
    if state["stage"] == "dispatched":
        wait_for_run(root,source,state)
    if state["stage"] == "workflow_success":
        verify_website(source,state)
    if state["stage"] == "verified":
        cleanup(source,state)


def main():
    parser=argparse.ArgumentParser(description="Återuppta endast väntan och verifiering av befintlig TeamRoster-publicering")
    parser.add_argument("--resume",required=True,type=Path,help="Insamlingskatalog med publication.json")
    parser.add_argument("--run-id",help="Exakt körnings-ID endast om dispatchsvaret saknades")
    args=parser.parse_args()
    root=Path(git(Path.cwd(),"rev-parse","--show-toplevel")).resolve()
    source=args.resume.expanduser().resolve(strict=True)
    require(source.is_dir() and not source.is_relative_to(root),"Insamlingskatalog måste ligga utanför repot")
    require(git(root,"remote","get-url","origin").rstrip("/").endswith((REPO,REPO+".git")),"Fel origin")
    lock_path=Path(git(root,"rev-parse","--absolute-git-dir"))/"teamroster.lock"
    with lock_path.open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state=load(source)
        if args.run_id:
            require(re.fullmatch(r"[1-9]\d*",args.run_id),"Ogiltigt workflow-ID")
            require(state["stage"] == "dispatch_pending" and not state.get("run_id"),"--run-id endast för oklart dispatch-svar")
            # Validate the manually supplied run before recording it.
            trial={**state,"run_id":args.run_id}
            actual=gh_json(root,f"repos/{REPO}/actions/runs/{args.run_id}")
            check_run_identity(actual,trial)
            state["run_id"]=args.run_id
            state["stage"]="dispatched"
            store(source,state)
        finish(root,source,state)
        log("Publiceringsstatus: "+str(source/STATE))


if __name__=="__main__":
    try: main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        print("FEL:",e,file=sys.stderr)
        sys.exit(1)

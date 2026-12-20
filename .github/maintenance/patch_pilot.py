"""Single-repository Dependabot pilot. Only trusted default-branch code runs here."""
import argparse
import base64
import json
import os
import re
import subprocess
import urllib.parse

REPO = "SunrisesIllNeverSee/bestuser-router-mcp"
BOT_ID = 49699333
CHECKS = {"repo-standard", "unit-tests"}
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
TITLE = re.compile(r"chore\(deps(?:-dev)?\): bump ([a-zA-Z0-9@/_.-]+) from (\d+\.\d+\.\d+) to (\d+\.\d+\.\d+)")


def api(path, **kwargs):
    cmd = ["gh", "api", f"repos/{REPO}/{path}"]
    if kwargs:
        cmd += ["--method", "PUT", "--input", "-"]
    result = subprocess.run(cmd, input=json.dumps(kwargs) if kwargs else None,
                            text=True, capture_output=True, check=True, timeout=45)
    return json.loads(result.stdout)


def title_patch(title):
    match = TITLE.fullmatch(title)
    if not match:
        return None
    name, old, new = match.groups()
    a, b = VERSION.fullmatch(old), VERSION.fullmatch(new)
    if not a or not b:
        return None
    a, b = tuple(map(int, a.groups())), tuple(map(int, b.groups()))
    return (name, old, new) if a[:2] == b[:2] and b[2] > a[2] else None


def lock_patch(old, new, wanted):
    """Allow only one existing npm package's version/integrity/resolved change."""
    if not wanted or old.get("lockfileVersion") != 3 or new.get("lockfileVersion") != 3:
        return False
    a, b = old.get("packages"), new.get("packages")
    if not isinstance(a, dict) or not isinstance(b, dict) or set(a) != set(b):
        return False
    if {k:v for k,v in old.items() if k != "packages"} != {k:v for k,v in new.items() if k != "packages"}:
        return False
    changed = [k for k in a if a[k] != b[k]]
    name, prev, after = wanted
    if len(changed) != 1:
        return False
    key = changed[0]
    if not (key == f"node_modules/{name}" or key.endswith(f"/node_modules/{name}")):
        return False
    x, y = a[key], b[key]
    if x.get("version") != prev or y.get("version") != after:
        return False
    permitted = {"version", "resolved", "integrity"}
    if {k:v for k,v in x.items() if k not in permitted} != {k:v for k,v in y.items() if k not in permitted}:
        return False
    expected = f"https://registry.npmjs.org/{name}/-/{name.split('/')[-1]}-{after}.tgz"
    return y.get("resolved") == expected and bool(re.fullmatch(r"sha512-[A-Za-z0-9+/=]+", y.get("integrity", "")))


def checks_pass(runs, sha):
    return all(any(r.get("name") == name and r.get("head_sha") == sha and
                   r.get("app", {}).get("id") == 15368 and r.get("status") == "completed" and
                   r.get("conclusion") == "success" for r in runs) for name in CHECKS) and not any(
                       r.get("name") in CHECKS and (r.get("status") != "completed" or r.get("conclusion") != "success") for r in runs)


def trusted(pr):
    return (pr.get("state") == "open" and not pr.get("draft") and
            pr.get("user", {}).get("id") == BOT_ID and pr["user"].get("login") == "dependabot[bot]" and
            pr["user"].get("type") == "Bot" and pr["base"].get("ref") == "main" and
            pr["base"].get("repo", {}).get("full_name") == REPO and
            (pr["head"].get("repo") or {}).get("full_name") == REPO and
            pr["head"].get("ref", "").startswith("dependabot/npm_and_yarn/"))


def read_lock(sha):
    obj = api("contents/package-lock.json?ref=" + sha)
    if obj.get("encoding") != "base64":
        raise RuntimeError("unexpected lockfile response")
    return json.loads(base64.b64decode(obj["content"]))


def decide(pr, base_sha, dry_run):
    number = pr["number"]
    if not trusted(pr): return "skip: not a trusted Dependabot PR"
    wanted = title_patch(pr["title"])
    if not wanted: return "skip: not a single stable patch bump"
    if pr.get("changed_files") != 1: return "skip: not lockfile-only"
    head = pr["head"]["sha"]
    if pr.get("mergeable_state") != "clean": return "hold: merge state not clean"
    files = api(f"pulls/{number}/files?per_page=2")
    if len(files) != 1 or files[0]["filename"] != "package-lock.json" or files[0]["status"] != "modified":
        return "skip: non-lockfile changes"
    comparison = api(f"compare/{base_sha}...{head}")
    if comparison.get("behind_by") != 0: return "hold: branch not up to date"
    if not lock_patch(read_lock(base_sha), read_lock(head), wanted): return "skip: lockfile exceeds patch policy"
    runs = api(f"commits/{head}/check-runs?filter=latest&per_page=100")
    if runs.get("total_count", 0) > 100 or not checks_pass(runs["check_runs"], head): return "hold: required checks not green"
    if dry_run: return f"eligible (dry run), exact head {head}"
    # Server-side branch protection independently enforces current checks and base freshness.
    result = api(f"pulls/{number}/merge", sha=head, merge_method="squash")
    if not result.get("merged"): raise RuntimeError(f"merge refused for #{number}")
    return "merged: " + result["sha"]


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--apply", action="store_true"); args = parser.parse_args()
    if os.environ.get("GITHUB_REPOSITORY", REPO) != REPO: raise SystemExit("wrong repository")
    if args.apply and os.environ.get("GITHUB_REF") != "refs/heads/main": raise SystemExit("apply requires trusted main workflow")
    prs = api("pulls?state=open&base=main&per_page=100")
    if len(prs) == 100: raise SystemExit("too many open PRs; refuse truncated inventory")
    for item in prs:
        pr = api(f"pulls/{item['number']}")
        base = api("git/ref/heads/main")["object"]["sha"]
        print(f"#{pr['number']}: {decide(pr, base, not args.apply)}", flush=True)

if __name__ == "__main__": main()

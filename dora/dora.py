#!/usr/bin/env python3
"""DORA-metrikker for Risk, beregnet ud fra CD-historikken på GitHub.

Bruger kun Pythons standardbibliotek. Token læses fra GH_TOKEN:
i GitHub Actions er det github.token, lokalt fx $(gh auth token).

    python3 dora.py --days 90

Definitionerne står i DEFINITIONS nederst og bliver skrevet med ud sammen med tallene.
"""
import argparse
import json
import os
import re
import statistics
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

OWNER = "DTU-gruppe-7"
REPOS = ["Risk-backend", "Risk-frontend"]
# Environment -> (branch, the names of the deploy job in cd.yml). The Danish name is the one older runs have.
ENVIRONMENTS = {
    "dev": ("develop", ("Deploy to dev", "Deploy til dev")),
    "prod": ("main", ("Deploy to prod", "Deploy til prod")),
}
# A PR counts as a fix (rework) if its title starts with one of these words.
FIX_TITLE = re.compile(r"^\s*(fix|hotfix|revert)\b", re.IGNORECASE)

API = "https://api.github.com"
TOKEN = os.environ.get("GH_TOKEN", "")


def get(path):
    request = urllib.request.Request(API + path, headers={
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "risk-dora-script",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def paged(path, key=None):
    page = 1
    while True:
        separator = "&" if "?" in path else "?"
        data = get(f"{path}{separator}per_page=100&page={page}")
        items = data[key] if key else data
        yield from items
        if len(items) < 100:
            return
        page += 1


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def deployments(repo, branch, job_names):
    """Alle deploy-forsøg til et miljø: CD-kørsler, hvor deploy-jobbet faktisk kørte."""
    result = []
    branch_q = urllib.parse.quote(branch)
    for run in paged(f"/repos/{OWNER}/{repo}/actions/workflows/cd.yml/runs?branch={branch_q}", "workflow_runs"):
        jobs = get(f"/repos/{OWNER}/{repo}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
        job = next((j for j in jobs if j["name"] in job_names), None)
        # Skipped (e.g. Dependabot commits waiting for the nightly build) or cancelled: no deploy.
        if not job or job["conclusion"] not in ("success", "failure"):
            continue
        result.append({"sha": run["head_sha"], "at": ts(job["completed_at"]), "ok": job["conclusion"] == "success"})
    return sorted(result, key=lambda d: d["at"])


class PullRequests:
    """Slår PR'er op ud fra deres merge-commit og husker første commit i hver PR."""

    def __init__(self, repo):
        self.repo = repo
        self.by_merge_sha = {
            pr["merge_commit_sha"]: pr
            for pr in paged(f"/repos/{OWNER}/{repo}/pulls?state=closed")
            if pr.get("merged_at")
        }
        self.first_commit = {}

    def started(self, pr):
        """Tidspunktet for første commit i PR'en. Squash-merges skjuler det i selve merge-commit'en."""
        number = pr["number"]
        if number not in self.first_commit:
            commits = list(paged(f"/repos/{OWNER}/{self.repo}/pulls/{number}/commits"))
            dates = [ts(c["commit"]["author"]["date"]) for c in commits]
            self.first_commit[number] = min(dates) if dates else ts(pr["created_at"])
        return self.first_commit[number]


def deploy_contents(repo, prs, previous_sha, sha):
    """PR'erne, der kom med i et deploy: dem, der er merget siden forrige vellykkede deploy."""
    compare = get(f"/repos/{OWNER}/{repo}/compare/{previous_sha}...{sha}")
    found = {}
    for commit in compare["commits"]:
        pr = prs.by_merge_sha.get(commit["sha"])
        if pr:
            found[pr["number"]] = pr
    return list(found.values())


def duration(td):
    if td is None:
        return "–"
    hours = td.total_seconds() / 3600
    if hours < 1:
        return f"{round(hours * 60)} min"
    if hours < 48:
        return f"{hours:.1f} t".replace(".", ",")
    return f"{hours / 24:.1f} dage".replace(".", ",")


def median(values):
    return statistics.median(values) if values else None


def percent(part, whole):
    return f"{100 * part / whole:.0f} % ({part} af {whole})" if whole else "–"


def measure(repo, environment, since, until):
    branch, job_names = ENVIRONMENTS[environment]
    attempts = deployments(repo, branch, job_names)
    prs = PullRequests(repo)
    in_window = [d for d in attempts if since <= d["at"] <= until]
    successes = [d for d in in_window if d["ok"]]
    failures = [d for d in in_window if not d["ok"]]

    lead_times, rework, with_content = [], 0, 0
    for deploy in successes:
        # The previous successful deploy, also from before the period, is the starting point for what was included.
        previous = next((d for d in reversed(attempts) if d["ok"] and d["at"] < deploy["at"]), None)
        if previous is None or previous["sha"] == deploy["sha"]:
            continue
        contents = deploy_contents(repo, prs, previous["sha"], deploy["sha"])
        if not contents:
            continue
        with_content += 1
        lead_times += [deploy["at"] - prs.started(pr) for pr in contents]
        if all(FIX_TITLE.match(pr["title"]) for pr in contents):
            rework += 1

    recoveries = []
    for failure in failures:
        recovered = next((d for d in attempts if d["ok"] and d["at"] > failure["at"]), None)
        if recovered:
            recoveries.append(recovered["at"] - failure["at"])

    weeks = (until - since).days / 7
    return {
        "repo": repo.replace("Risk-", ""),
        "env": environment,
        "deploys": len(successes),
        "per_week": f"{len(successes) / weeks:.1f}".replace(".", ",") if weeks else "–",
        "lead_time": duration(median(lead_times)),
        "lead_n": len(lead_times),
        "cfr": percent(len(failures), len(in_window)),
        "recovery": duration(median(recoveries)),
        "rework": percent(rework, with_content),
    }


DEFINITIONS = """\
**Definitioner**

- *Deploy:* en kørsel af `cd.yml`, hvor jobbet "Deploy to dev" eller "Deploy to prod" kørte. Kørsler, hvor jobbet blev sprunget over (Dependabot-commits, der venter på nat-buildet), tæller ikke.
- *Deployment frequency:* vellykkede deploys i perioden og i gennemsnit pr. uge.
- *Lead time for changes:* medianen af tiden fra første commit i en PR til det vellykkede deploy, den kom med i. Første commit i PR'en bruges, fordi squash-merge skjuler, hvornår arbejdet begyndte. (n) er antal PR'er.
- *Change failure rate:* andelen af deploy-forsøg, hvor deploy-jobbet fejlede, fx fordi migrationen fejlede, eller den nye version ikke blev sund og blev rullet tilbage. Fejl, der først bliver opdaget efter et vellykket deploy, er ikke med.
- *Failed deployment recovery time:* medianen af tiden fra et fejlet deploy til næste vellykkede deploy til samme miljø. `risk-deploy` ruller selv tilbage til den forrige version, så tjenesten var ikke nede i den tid. Tallet måler, hvor længe ændringen ventede på at komme ud.
- *Deployment rework rate:* andelen af vellykkede deploys, hvor alle PR'er er rettelser (titlen starter med fix, hotfix eller revert). Det afhænger af, at PR-titlerne følger den konvention.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=90, help="perioden, der måles på (standard: 90 dage)")
    args = parser.parse_args()
    if not TOKEN:
        sys.exit("GH_TOKEN mangler. Lokalt: GH_TOKEN=$(gh auth token) python3 dora.py")

    until = datetime.now(timezone.utc)
    since = until - timedelta(days=args.days)
    rows = [measure(repo, env, since, until) for repo in REPOS for env in ENVIRONMENTS]

    lines = [
        f"## DORA-metrikker, {since:%Y-%m-%d} til {until:%Y-%m-%d} ({args.days} dage)",
        "",
        "| Repo | Miljø | Deploys | Pr. uge | Lead time, median (n) | Change failure rate | Recovery time, median | Rework rate |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(
            f"| {r['repo']} | {r['env']} | {r['deploys']} | {r['per_week']} | {r['lead_time']} ({r['lead_n']}) "
            f"| {r['cfr']} | {r['recovery']} | {r['rework']} |"
        )
    report = "\n".join(lines) + "\n\n" + DEFINITIONS

    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(report)


if __name__ == "__main__":
    main()

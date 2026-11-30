# Measurements

The raw results behind the performance and DORA numbers in the group's report. They are a snapshot and are not
updated. The files are not copied to the server.

| Folder | What | When |
| --- | --- | --- |
| `lighthouse/login/before/`, `lighthouse/login/after/` | Lighthouse on `/login` before and after code splitting with `lazyRouteComponent` | 28 November 2026 |
| `lighthouse/lobby/` | Lighthouse on the lobby (`/`) | 28 November 2026 |
| `k6/stress-pool100.*` | k6 stress test with Npgsql's default connection pool of 100 | 28 November 2026 |
| `k6/stress-pool20.*` | The same test with a connection pool of 20 | 28 November 2026 |
| `dora/dora-90-days.md` | The DORA metrics for 1 September to 30 November 2026 | 30 November 2026 |

## Lighthouse

Measured against dev (`https://130.225.170.66:8443`) with Lighthouse's simulated throttling. There are four reports
per page:

- `*-empty-cache.html`: the storage was cleared first, so everything is downloaded as for a new visitor. These are
  the reports to compare.
- `*-cached.html`: the page comes from the service worker's cache, and only about 1 KiB is transferred. They say
  nothing about code splitting.

Open a report in a browser to see it.

## k6

Made with `backend/loadtest/stress.js` in Risk-backend, run locally on top of `backend/docker-compose.loadtest.yml`
(API and database each limited to 0.5 CPU and 512 MiB, roughly the VM). One iteration is one lobby load:
`/api/games`, `/api/map` and `/api/rules/card-trades`. The rate rises in steps of 20 s up and 40 s at
10, 25, 50, 75, 100, 150, 200 and 300 iterations per second. The test stops itself when p95 for `/api/games`
passes 1 s or more than 5 % of the requests fail.

- `*.txt`: k6's console output with the summary at the bottom. The encoding was fixed from the PowerShell
  capture, the content is unchanged.
- `*.html`: k6's web dashboard export with graphs (`K6_WEB_DASHBOARD_EXPORT`).

The pool size is set with `Database:MaxPoolSize`. 20 is now the default in `Risk.Infrastructure`.

## DORA

The output of `dora/dora.py --days 90`. The definitions are at the bottom of the file. The workflow
`.github/workflows/dora.yml` computes the same numbers every Monday in the job summary.

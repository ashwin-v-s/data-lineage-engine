# Scheduled freshness evaluation

Kairos evaluates due freshness SLAs from one server-side runner, driven by
either of two machine credentials against the same route
(`POST /api/v1/internal/freshness/run`):

| Driver | Credential | Cadence |
| --- | --- | --- |
| GitHub Actions — `.github/workflows/freshness-sweep.yml` | `Authorization: Bearer $KAIROS_SCHEDULER_TOKEN` | hourly (`5 * * * *`) |
| Supabase `pg_cron` + `pg_net` | `X-Kairos-Cron-Secret: $KAIROS_CRON_SECRET` | 15 minutes |

Either path may be configured; the route stays `503` while both are absent. The
per-SLA minimum interval in the table below still applies, so an hourly sweep
and a 15-minute sweep both only evaluate what is actually due.

## Runtime path

1. The trigger fires: the GitHub Actions schedule, or `cron.job` running
   `kairos-freshness-every-15-minutes`.
2. It posts to `POST /api/v1/internal/freshness/run` with its machine
   credential — a bearer token from GitHub Actions, or
   `X-Kairos-Cron-Secret` read from Supabase Vault.
3. `backend/app/services/freshness_runner.py` selects due, non-paused,
   non-manual SLAs across workspaces.
4. Each SLA is evaluated after `set_workspace_id(workspace_id)`, so the normal
   `kairos_app` RLS scope applies.
5. A breach opens or reuses one incident, writes the `DETECTED` event, creates
   the in-app notification, and dispatches its email copy after commit.

Scheduled evaluations are stored with `evaluation_mode = 'SCHEDULED'` and no
human actor on the incident event. Manual evaluations remain `MANUAL`.

The route takes **no workspace parameter**. The caller can never choose a
workspace: the runner discovers due targets server-side, and authorization to
read or write each one comes from `set_workspace_id` plus the `kairos_app` RLS
policies, never from the request.

## Cadence

The runner wakes on the trigger's schedule and only evaluates SLAs whose latest
evaluation is older than their configured interval:

| SLA schedule | Minimum interval between evaluations |
| --- | --- |
| `15m` | 15 minutes |
| `hourly` | 60 minutes |
| `daily` | 24 hours |
| `manual` | never scheduled |

A failed target is logged and skipped; the remaining workspaces still run.

## Configuration

The deployment needs:

| Variable | Purpose |
| --- | --- |
| `KAIROS_SCHEDULER_TOKEN` | Bearer token for the GitHub Actions sweep (**secret**) |
| `KAIROS_CRON_SECRET` | Shared secret for the in-database `pg_cron` job (**secret**) |
| `KAIROS_FRESHNESS_SCHEDULE_ENABLED=true` | Reports non-manual SLAs as `SCHEDULED` instead of `BLOCKED` |
| `KAIROS_PUBLIC_APP_URL` | HTTPS origin used by the cron job |

At least one of `KAIROS_SCHEDULER_TOKEN` / `KAIROS_CRON_SECRET` must be set on
the deployment, otherwise the route answers `503` and nothing runs.

### GitHub Actions (hourly MVP sweep)

```bash
# 1. Generate one token and keep it out of shell history.
openssl rand -hex 32 > /tmp/kairos-scheduler-token

# 2. Same value in two places: the deployment and the repository secret.
#    Deployment: Vercel -> Settings -> Environment Variables -> Production
#                KAIROS_SCHEDULER_TOKEN=<file contents>
#    Repository: GitHub -> Settings -> Secrets and variables -> Actions
#                Secrets:   KAIROS_SCHEDULER_TOKEN=<file contents>
#                Variables: KAIROS_API_BASE_URL=<deployed origin>  (optional;
#                           defaults to the production origin in the workflow)
#    With the GitHub CLI: gh secret set KAIROS_SCHEDULER_TOKEN \
#      < /tmp/kairos-scheduler-token --repo ashwin-v-s/data-lineage-engine

rm -f /tmp/kairos-scheduler-token
```

Then run **Actions → freshness-sweep → Run workflow** once and confirm a `200`
with an `{"evaluated": n, "failed": m}` body. The job skips with a notice while
the secret is unset, so an unconfigured fork does not produce a red run every
hour.

### Supabase `pg_cron` (15-minute option)

After deploying the code and setting the variables, install or update the
database job:

```bash
python scripts/db/configure_freshness_cron.py
```

The script enables `pg_cron` and `pg_net`, stores the secret in Supabase Vault,
removes an older copy of the job, and schedules a fresh one. It does not print
the secret or write it into `cron.job`. Both drivers can be enabled at once;
the per-SLA interval prevents duplicate evaluations.

## Verification

```bash
# The job exists and is active
psql "$DATABASE_URL" -c \
  "select jobid, jobname, schedule, active from cron.job where jobname = 'kairos-freshness-every-15-minutes';"

# Recent runs and HTTP responses
psql "$DATABASE_URL" -c \
  "select status, return_message, start_time from cron.job_run_details order by start_time desc limit 5;"
psql "$DATABASE_URL" -c \
  "select status_code, content, created from net._http_response order by created desc limit 5;"
```

The internal route fails closed with `503` when **both** `KAIROS_SCHEDULER_TOKEN`
and `KAIROS_CRON_SECRET` are absent, and `401` when the supplied credential does
not match either configured value (a token and a cron secret are not
interchangeable). Check the Actions run log for the sweeps driven by GitHub.

Coverage: `tests/test_freshness_scheduled_run.py` covers the fail-closed `503`,
the `401` cases for a wrong/absent/non-bearer credential, both accepted
credentials, and that a `workspace_id` query parameter has no effect.

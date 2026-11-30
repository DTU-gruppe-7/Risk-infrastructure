# Monitoring

Prometheus and Grafana for the API in dev and prod. Lives on the server in `/opt/risk/monitoring` and runs as the compose project `risk-monitoring`.

## What runs

| Container | Image | Job |
| --- | --- | --- |
| `risk-prometheus` | `prom/prometheus:v3.16.0` | Receives metrics from the API with OTLP and keeps them for 15 days. |
| `risk-grafana` | `grafana/grafana:13.2.6` | Shows the metrics in dashboards. Only reachable via an SSH tunnel. |

Both images are pinned to a digest in `compose.yml`. They run read-only with `cap_drop: ALL` and `no-new-privileges`.

- Prometheus has a limit of 256 MB and 100 threads.
- Grafana has 512 MB and 200 threads. Grafana 13 runs every data source type as its own process and uses about 325 MB and 70 threads in production.
- Grafana may not fetch plugins by itself while running (`GF_PLUGINS_PREINSTALL_DISABLED`). It only uses the plugins that come with the pinned image.

### Networks

| Network | Who is on it | Why |
| --- | --- | --- |
| `risk-metrics-dev` | Prometheus and the dev API | The API sends metrics to Prometheus. Internal, no access out. |
| `risk-metrics-prod` | Prometheus and the prod API | The same for prod. The dev API cannot reach the prod API. |
| `risk-monitoring_grafana` | Prometheus and Grafana | Grafana reads data from Prometheus. |

The `risk-metrics-*` networks are created by this project. **Monitoring must therefore be started before the environments**, otherwise compose refuses to start the API in `env/compose.yml`.

## How metrics get in

The API pushes its own metrics to Prometheus with OTLP every 15 seconds. There is no `/metrics` endpoint in the API that would need protecting.

The setup lives in `env/compose.yml` as `OTEL_*` variables on the API container. Without `OTEL_EXPORTER_OTLP_ENDPOINT` the API sends nothing, and that is how it is locally and in the tests.

The environment is sent as the resource attribute `deployment.environment.name`. Prometheus turns it into the label `deployment_environment_name` with the value `dev` or `prod` (see `otlp.promote_resource_attributes` in `prometheus.yml`).

The environment is also sent as `service.instance.id`. Prometheus uses it as the label `instance`, so it is also `dev` or `prod`. The dashboard below filters on `instance`. Metrics from before that date have no `instance` label and do not show up when the dashboard filters on it.

The API sends:

- ASP.NET Core: requests, response times and status codes
- Kestrel: connections
- SignalR: active connections
- Rate limiting: allowed and rejected login and registration attempts
- .NET runtime: memory, garbage collection and threads
- `risk_auth_login_attempts_total` with the label `result`: `success`, `wrong_password`, `unknown_email`, `locked_out` or `email_not_confirmed` (right password, but the email is not confirmed yet). The counter only has the result as a label, never the email or user id.

## Access to Grafana

Grafana is only bound to `127.0.0.1:3000` on the server. It is reached through an SSH tunnel from your own machine:

```powershell
ssh -N -L 3000:localhost:3000 user@<SERVER_IP>
```

Leave the window open, and go to `http://localhost:3000`. Log in as `admin`. The password lives on the server:

```sh
sudo cat /opt/risk/monitoring/secrets/grafana_admin_password; echo
```

By default SSH on the server allows no tunnels. The exception for this exact tunnel is in `system/sshd_config-grafana-tunnel.txt`.

## Useful queries

Use them in **Explore** with Prometheus as the data source and **Code** as the mode. If a name does not exist, the right names can be seen under **Metrics browser**.

| What | Query |
| --- | --- |
| Requests per second | `sum by (deployment_environment_name) (rate(http_server_request_duration_seconds_count[5m]))` |
| Server errors (5xx) per second | `sum by (deployment_environment_name) (rate(http_server_request_duration_seconds_count{http_response_status_code=~"5.."}[5m]))` |
| Response time, 95th percentile | `histogram_quantile(0.95, sum by (le, deployment_environment_name) (rate(http_server_request_duration_seconds_bucket[5m])))` |
| Login attempts by result | `sum by (deployment_environment_name, result) (rate(risk_auth_login_attempts_total[5m]))` |
| Rejected attempts (rate limiting) | `sum by (deployment_environment_name) (rate(aspnetcore_rate_limiting_requests_total{aspnetcore_rate_limiting_result!="acquired"}[5m]))` |
| Active SignalR connections | `sum by (deployment_environment_name) (signalr_server_active_connections)` |

### Dashboard

We use the .NET team's ASP.NET Core dashboard. It is imported by hand and lives in Grafana's volume (`grafana_data`), not in this repo. It survives restarts, but not a lost volume.

To import it again:

1. **Dashboards → New → Import**, enter ID `19924` and click **Load**. If the server cannot reach grafana.com, download the JSON from the dashboard's page on grafana.com in your own browser and upload it on the same page.
2. Choose **Prometheus** as the data source, and click **Import**.
3. At the top of the dashboard, set `job` to `risk-api` and `instance` to `dev` or `prod`.

The dashboard only shows ASP.NET Core's own metrics. Our own metrics can be added as panels with **Edit → Add → Visualization**, Prometheus in **Code** mode, using the queries in "Useful queries" above with `deployment_environment_name="prod"` (or `dev`) as a filter.

Keep a copy after changes: **Share → Export → Save to file**.

## Alerts

### Many failed logins

The rule lives in `grafana/provisioning/alerting/alerting.yml` together with the receivers (`risk-mail`) and the routing.

- Every minute Grafana checks whether there have been **more than 20 failed login attempts in 5 minutes** in an environment. Failed attempts are a wrong password, an unknown email and a locked account. `email_not_confirmed` does not count, because the password was right.
- If so, a mail is sent with the environment, the count and the command to find the attempts in the API's log.
- If the alert is still active, the mail is repeated every 4 hours. When it stops, a mail says that it is resolved.
- No login attempts give no data. That is not an alert (`noDataState: OK`).

Grafana fills in `${...}` in the file with environment variables. Grafana's own templates (`$labels`, `$values`) must be written with a single `$` and are left untouched.

### Mail via Brevo

The same Brevo account as the API's mails (see "Mail from the API" in [README.md](../README.md)), but via SMTP instead of the HTTP API, because Grafana can only send with SMTP.

| Setting | Value | Where |
| --- | --- | --- |
| Server | `smtp-relay.brevo.com:2525` with STARTTLS | `compose.yml`. The university network blocks ports 587 and 465. |
| User | The account's SMTP login, e.g. `abc123@smtp-brevo.com` | `BREVO_SMTP_LOGIN` in `/opt/risk/monitoring/.env` |
| Password | An SMTP key from Brevo (**SMTP & API → SMTP**), not the API key | `secrets/brevo_smtp_key`, owned by 472 with permissions 400 |
| Sender | `ALERT_FROM`: a sender verified in Brevo | `/opt/risk/monitoring/.env`, not in git |
| Recipients | `ALERT_EMAILS`, separated by semicolons, e.g. `a@example.com;b@example.com` | `/opt/risk/monitoring/.env`, not in git |

Brevo does not require its own domain, so the alerts can go straight to the whole group. The server's IP must be approved under **Security → Authorised IPs**, just as for the API.

The uptime check in `Risk-backend` (`uptime.yml`) does not use Brevo. It runs on GitHub's servers, whose IP changes, and Brevo only accepts approved IPs. On downtime it instead opens the issue "Downtime: prod" (or dev, labelled `downtime`) and assigns it to the users in the repo variable `ALERT_ASSIGNEES` (GitHub user names, comma-separated). GitHub mails them when the issue is opened and when it is closed again.

### Testing

- **Test mail:** go to **Alerting → Contact points**, find `risk-mail`, and choose **Test → Send test notification**.
- **A real alert on dev:** make 25 failed logins with an unknown email and a 7-second pause, so rate limiting does not stop them:
  ```powershell
  foreach ($i in 1..25) { try { Invoke-WebRequest -Method Post -Uri 'https://<SERVER_IP>:8443/api/auth/login' -ContentType 'application/json' -Body '{"email":"alarmtest@example.com","password":"wrong-password-123"}' | Out-Null } catch { "attempt ${i}: $([int]$_.Exception.Response.StatusCode)" }; Start-Sleep -Seconds 7 }
  ```
  After about 3 minutes the rule shows as **Firing** under **Alerting → Alert rules**, and the mail arrives shortly after.

## Setup on the server

The first time:

```sh
sudo cp -r ~/monitoring /opt/risk/monitoring && rm -rf ~/monitoring
sudo chown -R root:root /opt/risk/monitoring
# The copy from Windows can give permissions without read access for the group. Grafana runs as uid 472 in
# the root group (gid 0), so the group must be able to read. This happens before secrets/ is created, so it is not affected.
sudo chmod -R u=rwX,go=rX /opt/risk/monitoring
sudo install -d -m 700 /opt/risk/monitoring/secrets
openssl rand -base64 24 | tr -d '\n/+=' | sudo tee /opt/risk/monitoring/secrets/grafana_admin_password >/dev/null
sudo chown 472:472 /opt/risk/monitoring/secrets/grafana_admin_password
sudo chmod 400 /opt/risk/monitoring/secrets/grafana_admin_password

# The SMTP key from Brevo. read -s does not show it and does not store it in the shell history.
read -rsp "Brevo SMTP key: " KEY; echo
printf '%s' "$KEY" | sudo tee /opt/risk/monitoring/secrets/brevo_smtp_key >/dev/null; unset KEY
sudo chown 472:472 /opt/risk/monitoring/secrets/brevo_smtp_key
sudo chmod 400 /opt/risk/monitoring/secrets/brevo_smtp_key

# SMTP login, sender and recipients (see "Mail via Brevo" above)
printf 'BREVO_SMTP_LOGIN=%s\nALERT_FROM=%s\nALERT_EMAILS=%s\n' 'abc123@smtp-brevo.com' 'sender@example.com' 'a@example.com;b@example.com' \
  | sudo tee /opt/risk/monitoring/.env >/dev/null
sudo chmod 600 /opt/risk/monitoring/.env

sudo docker compose -f /opt/risk/monitoring/compose.yml up -d
docker exec risk-prometheus wget -qO- http://localhost:9090/-/ready
```

Grafana runs as uid 472, so the password file is owned by that user.

After that, each environment needs `METRICS_NETWORK` in its `.env` (`risk-metrics-dev` or `risk-metrics-prod`) and the newest `env/compose.yml`. The API container is recreated with:

```sh
sudo docker compose -f /opt/risk/<dev|prod>/compose.yml up -d --no-deps api
```

Changes are copied up and activated like this. The Prometheus data and the Grafana setup live in volumes and survive the containers being recreated or restarted.

| Changed file | Activated with |
| --- | --- |
| `compose.yml` | `sudo docker compose -f /opt/risk/monitoring/compose.yml up -d` |
| `prometheus.yml` | `sudo docker restart risk-prometheus` |
| `grafana/provisioning/…` | `sudo docker restart risk-grafana` |

`up -d` only recreates a container when its settings in `compose.yml` changed. If only `prometheus.yml` or the provisioning files are new, nothing happens. `prometheus.yml` is also mounted as a single file, and it follows the file's inode: after `install` the running container still sees the old file until it is restarted (see "Caddyfile" in [README.md](../README.md)). Grafana reads provisioning at startup. That can also be done via the admin API, but a restart is the simplest.

## Troubleshooting

### No data source in Grafana

If **Connections → Data sources** is empty, Grafana cannot read `grafana/provisioning`. The log shows it:

```sh
docker logs risk-grafana 2>&1 | grep -iE 'provision|denied' | tail -n 10
```

If it says `permission denied`, give the group read access and restart. Grafana runs in the root group, so it is the group's permissions that count, not "everyone else's":

```sh
sudo chmod -R u=rwX,go=rX /opt/risk/monitoring/grafana
sudo docker restart risk-grafana
```

### The data source says "Unknown Plugin" or "Data source not found"

Then Grafana cannot find the Prometheus plugin. Look in the log:

```sh
docker logs --since 10m risk-grafana 2>&1 | grep -iE 'install|definition|plugin process exited' | tail -n 10
```

| What you see | The cause |
| --- | --- |
| `Failed to install plugin ... read-only file system` | Grafana tries to fetch newer plugins by itself and first stops the bundled one. It cannot be replaced on a read-only file system, so the plugin disappears. `GF_PLUGINS_PREINSTALL_DISABLED: "true"` must be in `compose.yml`. |
| `plugin process exited` without an installation error | The plugin processes ran out of memory or threads. Check with `docker stats --no-stream risk-grafana`, and raise `mem_limit` or `pids_limit`. |

After a fix, recreate the container with `sudo docker compose -f /opt/risk/monitoring/compose.yml up -d grafana`. Then open the data source again from scratch in Grafana. A page that was open during the restart can keep showing "Data source not found".

Log lines saying that the `dashboards`, `plugins` and `alerting` folders under `provisioning` do not exist can be ignored. We do not use them yet.

### No metrics

If no metrics come in, check on the server in this order:

```sh
# Does the API container have the OTEL variables?
docker inspect risk-dev-api --format '{{range .Config.Env}}{{println .}}{{end}}' | grep OTEL

# Is the API on the metrics network?
docker inspect risk-dev-api --format '{{range $k, $v := .NetworkSettings.Networks}}{{println $k}}{{end}}'

# Has Prometheus received anything from the environment? Must give ["dev"] and/or ["prod"].
docker exec risk-prometheus wget -qO- http://localhost:9090/api/v1/label/deployment_environment_name/values

# Is the instance label there? Must also give "dev" and/or "prod". If not, the dashboard is empty:
# check that OTEL_RESOURCE_ATTRIBUTES contains service.instance.id (see the first command).
docker exec risk-prometheus wget -qO- http://localhost:9090/api/v1/label/instance/values

# Errors from the export in the API
docker logs --tail 50 risk-dev-api 2>&1 | grep -iE 'otlp|export|telemetry'
```

Also remember that the API code must be a version with OpenTelemetry (from task 9a). Prod's API only sends metrics after the next prod deploy.

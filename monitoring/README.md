# Monitorering

Prometheus og Grafana til API'et i dev og prod. Ligger på serveren i `/opt/risk/monitoring` og kører som compose-projektet `risk-monitoring`.

## Hvad kører

| Container | Image | Opgave |
| --- | --- | --- |
| `risk-prometheus` | `prom/prometheus:v3.16.0` | Modtager metrics fra API'et med OTLP og gemmer dem i 15 dage. |
| `risk-grafana` | `grafana/grafana:13.2.6` | Viser metrics i dashboards. Kun tilgængelig via SSH-tunnel. |

Begge images er pinnet til digest i `compose.yml`. De kører read-only med `cap_drop: ALL` og `no-new-privileges`.

- Prometheus har en grænse på 256 MB og 100 tråde.
- Grafana har 512 MB og 200 tråde. Grafana 13 kører hver datakilde-type som sin egen proces og bruger cirka 325 MB og 70 tråde i drift.
- Grafana må ikke selv hente plugins, mens den kører (`GF_PLUGINS_PREINSTALL_DISABLED`). Den bruger kun de plugins, der følger med det pinnede image.

### Netværk

| Netværk | Hvem er på det | Hvorfor |
| --- | --- | --- |
| `risk-metrics-dev` | Prometheus og dev-API'et | API'et sender metrics til Prometheus. Internt, ingen adgang ud. |
| `risk-metrics-prod` | Prometheus og prod-API'et | Samme for prod. Dev-API'et kan ikke nå prod-API'et. |
| `risk-monitoring_grafana` | Prometheus og Grafana | Grafana henter data fra Prometheus. |

Netværkene `risk-metrics-*` bliver oprettet af dette projekt. **Monitoring skal derfor startes før miljøerne**, ellers nægter compose at starte API'et i `env/compose.yml`.

## Sådan kommer metrics ind

API'et skubber selv sine metrics til Prometheus med OTLP hvert 15. sekund. Der er intet `/metrics`-endpoint i API'et, som skulle beskyttes.

Opsætningen ligger i `env/compose.yml` som `OTEL_*`-variabler på API-containeren. Uden `OTEL_EXPORTER_OTLP_ENDPOINT` sender API'et ingenting, og sådan er det lokalt og i testene.

Miljøet sendes som resource-attributten `deployment.environment.name`. Prometheus laver den om til labelet `deployment_environment_name` med værdien `dev` eller `prod` (se `otlp.promote_resource_attributes` i `prometheus.yml`).

API'et sender:

- ASP.NET Core: requests, svartider og statuskoder
- Kestrel: forbindelser
- SignalR: aktive forbindelser
- Rate limiting: tilladte og afviste forsøg på login og registrering
- .NET-runtime: hukommelse, garbage collection og tråde
- `risk_auth_login_attempts_total` med labelet `result`: `success`, `wrong_password`, `unknown_email`, `locked_out` eller `email_not_confirmed` (rigtigt password, men emailen er ikke bekræftet endnu). Tælleren har kun resultatet som label, aldrig email eller bruger-id.

## Adgang til Grafana

Grafana er kun bundet til `127.0.0.1:3000` på serveren. Den nås gennem en SSH-tunnel fra egen maskine:

```powershell
ssh -N -L 3000:localhost:3000 user@<SERVER_IP>
```

Lad vinduet stå åbent, og gå til `http://localhost:3000`. Log ind som `admin`. Passwordet ligger på serveren:

```sh
sudo cat /opt/risk/monitoring/secrets/grafana_admin_password; echo
```

SSH på serveren tillader som udgangspunkt ingen tunneller. Undtagelsen for netop denne tunnel står i `system/sshd_config-grafana-tunnel.txt`.

## Nyttige forespørgsler

Brug dem i **Explore** med Prometheus som datakilde og **Code** som tilstand. Hvis et navn ikke findes, kan de rigtige navne ses under **Metrics browser**.

| Hvad | Forespørgsel |
| --- | --- |
| Requests pr. sekund | `sum by (deployment_environment_name) (rate(http_server_request_duration_seconds_count[5m]))` |
| Serverfejl (5xx) pr. sekund | `sum by (deployment_environment_name) (rate(http_server_request_duration_seconds_count{http_response_status_code=~"5.."}[5m]))` |
| Svartid, 95. percentil | `histogram_quantile(0.95, sum by (le, deployment_environment_name) (rate(http_server_request_duration_seconds_bucket[5m])))` |
| Loginforsøg fordelt på resultat | `sum by (deployment_environment_name, result) (rate(risk_auth_login_attempts_total[5m]))` |
| Afviste forsøg (rate limiting) | `sum by (deployment_environment_name) (rate(aspnetcore_rate_limiting_requests_total{aspnetcore_rate_limiting_result!="acquired"}[5m]))` |
| Aktive SignalR-forbindelser | `sum by (deployment_environment_name) (signalr_server_active_connections)` |

### Dashboard

.NET-teamets ASP.NET Core-dashboard: **Dashboards → New → Import → ID `19924`**, med Prometheus som datakilde og `job` sat til `risk-api`.

Dashboardet filtrerer også på labelet `instance`. Hvis graferne er tomme, så tilføj `service.instance.id=${ENV_NAME}` til `OTEL_RESOURCE_ATTRIBUTES` i `env/compose.yml`, og lav API-containeren om. Prometheus bruger `service.instance.id` som `instance`.

## Alarmer

### Mange fejlede logins

Reglen ligger i `grafana/provisioning/alerting/alerting.yml` sammen med modtagerne (`risk-mail`) og routingen.

- Grafana tjekker hvert minut, om der har været **mere end 20 fejlede loginforsøg på 5 minutter** i et miljø. Fejlede forsøg er forkert password, ukendt email og låst konto. `email_not_confirmed` tæller ikke med, fordi passwordet var rigtigt.
- Er der det, sendes en mail med miljøet, antallet og kommandoen til at finde forsøgene i API'ets log.
- Er alarmen stadig aktiv, gentages mailen hver 4. time. Når den stopper, kommer der en mail om, at den er løst.
- Ingen loginforsøg giver ingen data. Det er ikke en alarm (`noDataState: OK`).

Grafana udfylder `${...}` i filen med miljøvariabler. Grafanas egne skabeloner (`$labels`, `$values`) skal stå med ét `$` og bliver ikke rørt.

### Mail via Brevo

Samme Brevo-konto som API'ets mails (se "Mails fra API'et" i [README.md](../README.md)), men via SMTP i stedet for HTTP-API'et, fordi Grafana kun kan sende med SMTP.

| Indstilling | Værdi | Hvor |
| --- | --- | --- |
| Server | `smtp-relay.brevo.com:2525` med STARTTLS | `compose.yml`. Universitetsnettet blokerer port 587 og 465. |
| Bruger | Kontoens SMTP-login, fx `abc123@smtp-brevo.com` | `BREVO_SMTP_LOGIN` i `/opt/risk/monitoring/.env` |
| Password | En SMTP-nøgle fra Brevo (**SMTP & API → SMTP**), ikke API-nøglen | `secrets/brevo_smtp_key`, ejet af 472 med rettigheder 400 |
| Afsender | `ALERT_FROM`: en afsender, der er verificeret i Brevo | `/opt/risk/monitoring/.env`, ikke i git |
| Modtagere | `ALERT_EMAILS`, adskilt med semikolon, fx `a@example.com;b@example.com` | `/opt/risk/monitoring/.env`, ikke i git |

Brevo kræver ikke eget domæne, så alarmerne kan gå direkte til hele gruppen. Serverens IP skal være godkendt under **Security → Authorised IPs**, ligesom for API'et.

Oppetidstjekket i `Risk-backend` (`uptime.yml`) bruger ikke Brevo. Det kører på GitHubs servere, hvis IP skifter, og Brevo tager kun imod fra godkendte IP'er. Ved nedetid opretter det i stedet issuet "Nedetid: prod" (eller dev) og tildeler det dem i repo-variablen `ALERT_ASSIGNEES` (GitHub-brugernavne, adskilt med komma). GitHub mailer dem, når issuet oprettes, og når det lukkes igen.

### Test

- **Testmail:** Gå til **Alerting → Contact points**, find `risk-mail`, og vælg **Test → Send test notification**.
- **Rigtig alarm på dev:** Lav 25 fejlede logins med en ukendt email og 7 sekunders pause, så rate limiting ikke stopper dem:
  ```powershell
  foreach ($i in 1..25) { try { Invoke-WebRequest -Method Post -Uri 'https://<SERVER_IP>:8443/api/auth/login' -ContentType 'application/json' -Body '{"email":"alarmtest@example.com","password":"forkert-password-123"}' | Out-Null } catch { "forsøg ${i}: $([int]$_.Exception.Response.StatusCode)" }; Start-Sleep -Seconds 7 }
  ```
  Efter cirka 3 minutter står reglen som **Firing** under **Alerting → Alert rules**, og mailen kommer kort efter.

## Opsætning på serveren

Første gang:

```sh
sudo cp -r ~/monitoring /opt/risk/monitoring && rm -rf ~/monitoring
sudo chown -R root:root /opt/risk/monitoring
# Kopien fra Windows kan give rettigheder uden læseadgang for gruppen. Grafana kører som uid 472 i
# root-gruppen (gid 0), så gruppen skal kunne læse. Det sker før secrets/ oprettes, så den ikke rammes.
sudo chmod -R u=rwX,go=rX /opt/risk/monitoring
sudo install -d -m 700 /opt/risk/monitoring/secrets
openssl rand -base64 24 | tr -d '\n/+=' | sudo tee /opt/risk/monitoring/secrets/grafana_admin_password >/dev/null
sudo chown 472:472 /opt/risk/monitoring/secrets/grafana_admin_password
sudo chmod 400 /opt/risk/monitoring/secrets/grafana_admin_password

# SMTP-nøglen fra Brevo. read -s viser den ikke og gemmer den ikke i shell-historikken.
read -rsp "Brevo SMTP-nøgle: " KEY; echo
printf '%s' "$KEY" | sudo tee /opt/risk/monitoring/secrets/brevo_smtp_key >/dev/null; unset KEY
sudo chown 472:472 /opt/risk/monitoring/secrets/brevo_smtp_key
sudo chmod 400 /opt/risk/monitoring/secrets/brevo_smtp_key

# SMTP-login, afsender og modtagere (se "Mail via Brevo" ovenfor)
printf 'BREVO_SMTP_LOGIN=%s\nALERT_FROM=%s\nALERT_EMAILS=%s\n' 'abc123@smtp-brevo.com' 'afsender@example.com' 'a@example.com;b@example.com' \
  | sudo tee /opt/risk/monitoring/.env >/dev/null
sudo chmod 600 /opt/risk/monitoring/.env

sudo docker compose -f /opt/risk/monitoring/compose.yml up -d
docker exec risk-prometheus wget -qO- http://localhost:9090/-/ready
```

Grafana kører som uid 472, så passwordfilen ejes af den bruger.

Derefter skal hvert miljø have `METRICS_NETWORK` i sin `.env` (`risk-metrics-dev` eller `risk-metrics-prod`) og den nyeste `env/compose.yml`. API-containeren laves om med:

```sh
sudo docker compose -f /opt/risk/<dev|prod>/compose.yml up -d --no-deps api
```

Ændringer kopieres op og aktiveres sådan. Prometheus-data og Grafana-opsætningen ligger i volumes og overlever, at containerne bliver lavet om eller genstartet.

| Ændret fil | Aktiveres med |
| --- | --- |
| `compose.yml` | `sudo docker compose -f /opt/risk/monitoring/compose.yml up -d` |
| `prometheus.yml` | `sudo docker restart risk-prometheus` |
| `grafana/provisioning/…` | `sudo docker restart risk-grafana` |

`up -d` laver kun en container om, når dens indstillinger i `compose.yml` er ændret. Er det kun `prometheus.yml` eller provisioning-filerne, der er nye, sker der ingenting. `prometheus.yml` er desuden mountet som en enkelt fil, og den følger filens inode: Efter `install` ser den kørende container stadig den gamle fil, indtil den genstartes (se "Caddyfile" i [README.md](../README.md)). Grafana læser provisioning ved opstart. Det kan også ske via admin-API'et, men en genstart er det enkleste.

## Fejlsøgning

### Ingen datakilde i Grafana

Hvis **Connections → Data sources** er tom, kan Grafana ikke læse `grafana/provisioning`. Loggen viser det:

```sh
docker logs risk-grafana 2>&1 | grep -iE 'provision|denied' | tail -n 10
```

Står der `permission denied`, så giv gruppen læseadgang og genstart. Grafana kører i root-gruppen, så det er gruppens rettigheder, der tæller, ikke "alle andres":

```sh
sudo chmod -R u=rwX,go=rX /opt/risk/monitoring/grafana
sudo docker restart risk-grafana
```

### Datakilden siger "Unknown Plugin" eller "Data source not found"

Så kan Grafana ikke finde Prometheus-pluginet. Se i loggen:

```sh
docker logs --since 10m risk-grafana 2>&1 | grep -iE 'install|definition|plugin process exited' | tail -n 10
```

| Det, du ser | Årsagen |
| --- | --- |
| `Failed to install plugin ... read-only file system` | Grafana prøver selv at hente nyere plugins og stopper det medfølgende først. Det kan ikke erstattes på et read-only filsystem, så pluginet forsvinder. `GF_PLUGINS_PREINSTALL_DISABLED: "true"` skal stå i `compose.yml`. |
| `plugin process exited` uden en installationsfejl | Plugin-processerne er løbet tør for hukommelse eller tråde. Tjek med `docker stats --no-stream risk-grafana`, og hæv `mem_limit` eller `pids_limit`. |

Lav containeren om efter en rettelse med `sudo docker compose -f /opt/risk/monitoring/compose.yml up -d grafana`. Åbn derefter datakilden forfra i Grafana. En side, der var åben under genstarten, kan blive ved med at vise "Data source not found".

Loglinjer om, at mapperne `dashboards`, `plugins` og `alerting` under `provisioning` ikke findes, kan ignoreres. Vi bruger dem ikke endnu.

### Ingen metrics

Kommer der ingen metrics, så tjek på serveren i denne rækkefølge:

```sh
# Har API-containeren OTEL-variablerne?
docker inspect risk-dev-api --format '{{range .Config.Env}}{{println .}}{{end}}' | grep OTEL

# Er API'et på metrics-netværket?
docker inspect risk-dev-api --format '{{range $k, $v := .NetworkSettings.Networks}}{{println $k}}{{end}}'

# Har Prometheus modtaget noget fra miljøet? Skal give ["dev"] og/eller ["prod"].
docker exec risk-prometheus wget -qO- http://localhost:9090/api/v1/label/deployment_environment_name/values

# Fejl fra eksporten i API'et
docker logs --tail 50 risk-dev-api 2>&1 | grep -iE 'otlp|export|telemetry'
```

Husk også, at API-koden skal være en version med OpenTelemetry (fra opgave 9a). Prods API sender først metrics efter næste prod-deploy.

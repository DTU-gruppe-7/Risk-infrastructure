# Risk-infrastructure

Serveropsætningen for Risk: Caddy, de to miljøer (dev og prod), monitoring, deploy-scriptet og DORA-tallene.
Repoet er privat, fordi det beskriver serveren i detaljer. Hemmeligheder ligger aldrig her: de bliver
genereret på serveren og ligger kun dér.

## Adresser

| Miljø | Adresse | Deployes, når |
| --- | --- | --- |
| prod | `https://130.225.170.66` | der merges til `main`. Prod får det image, der allerede er testet på dev |
| dev | `https://130.225.170.66:8443` | der merges til `develop` |

## Frontend mod dev-serveren

Opret `.env.development.local` i `Risk-frontend` (filen er git-ignoreret):

```bash
VITE_PROXY_TARGET=https://130.225.170.66:8443
```

Genstart `npm run dev` bagefter. Data på dev deles med resten af gruppen.

## Hvad ligger hvor

| I repoet | På serveren | Hvad |
| --- | --- | --- |
| `caddy/compose.yml`, `caddy/conf/Caddyfile` | `/opt/risk/caddy/` | Den eneste indgang udefra. TLS, security headers og routing til de to miljøer. Mappen `conf/` mountes som `/etc/caddy`, så `caddy reload` ser en ny fil |
| `env/compose.yml`, `env/initdb/` | `/opt/risk/dev/` og `/opt/risk/prod/` | Ét compose-projekt pr. miljø: database, API og frontend. Samme fil til begge |
| `env/.env.example` | `/opt/risk/<miljø>/.env` | Miljøets indstillinger. Images sættes af `risk-deploy` |
| `bin/gen-secrets.sh` | køres én gang pr. miljø | Laver `/opt/risk/<miljø>/secrets/` |
| `bin/risk-deploy` | `/opt/risk/bin/risk-deploy` | Deployer signerede images. Kører som root |
| `bin/risk-deploy-ssh` | `/usr/local/bin/risk-deploy-ssh` | Forced command for `deploy`-brugerens SSH-nøgler |
| `system/sudoers.d/risk-deploy` | `/etc/sudoers.d/risk-deploy` | `deploy` må kun køre `risk-deploy` som root |
| `system/authorized_keys.example` | `/home/deploy/.ssh/authorized_keys` | Én nøgle pr. miljø og komponent |
| `system/sshd_config-grafana-tunnel.txt` | nederst i `/etc/ssh/sshd_config` | Den eneste tilladte SSH-tunnel (til Grafana) |
| `system/journald.conf.d/risk-size.conf` | `/etc/systemd/journald.conf.d/risk-size.conf` | Journalen må højst fylde 200 MB (cirka en måneds logs). Uden grænsen bruger journald 10 % af disken |
| `monitoring/` | `/opt/risk/monitoring/` | Prometheus og Grafana. Se [monitoring/README.md](monitoring/README.md) |
| `dora/`, `.github/workflows/dora.yml` | kører på GitHub | DORA-tallene hver mandag |

Backups af databaserne ligger i `/var/backups/risk/` og loggen fra deploys i `/var/log/risk-deploy.log`.

## Ny server fra bunden

Rækkefølgen betyder noget: miljøernes `compose.yml` bruger netværk, som Caddy og monitoring opretter.
Kommandoerne køres som admin-brugeren med `sudo`. Behold en SSH-forbindelse åben, mens SSH og sudoers ændres.

### 1. Forudsætninger

- Docker Engine med Compose v2.
- `cosign` (bruges af `risk-deploy` til at verificere signaturerne), `openssl` og `flock`.
- Port 80, 443 og 8443 åbne udefra, både TCP og UDP på 443 og 8443 (HTTP/3).

### 2. Kopiér repoet op

Repoet er privat, så det kopieres fra egen maskine i stedet for at blive klonet på serveren:

```bash
scp -r caddy env bin system monitoring user@<SERVER_IP>:~/risk-infra/
```

Filerne skal have LF-linjeskift. `.gitattributes` sørger for det i git, men tjek scripts, der er redigeret på
Windows (se "En ændring ud på serveren" nedenfor).

Begræns journalen, før disken når at fylde op:

```bash
sudo install -D -o root -g root -m 644 ~/risk-infra/system/journald.conf.d/risk-size.conf /etc/systemd/journald.conf.d/risk-size.conf
sudo systemctl restart systemd-journald
systemd-analyze cat-config systemd/journald.conf | grep SystemMaxUse   # skal vise 200M fra risk-size.conf
```

### 3. Monitoring

Monitoring skal startes først, fordi det opretter netværkene `risk-metrics-dev` og `risk-metrics-prod`, som
miljøernes API'er sender metrics på. Følg "Opsætning på serveren" i [monitoring/README.md](monitoring/README.md).

### 4. Caddy

```bash
sudo install -d /opt/risk/caddy /opt/risk/caddy/conf
sudo install -o root -g root -m 644 ~/risk-infra/caddy/compose.yml /opt/risk/caddy/
sudo install -o root -g root -m 644 ~/risk-infra/caddy/conf/Caddyfile /opt/risk/caddy/conf/
printf 'SERVER_IP=%s\n' '<SERVER_IP>' | sudo tee /opt/risk/caddy/.env >/dev/null
sudo docker compose -f /opt/risk/caddy/compose.yml up -d
```

Caddy opretter netværkene `risk-edge-prod` (10.30.1.0/24) og `risk-edge-dev` (10.30.2.0/24) og henter
kortlivede IP-certifikater fra Let's Encrypt (ACME-profilen `shortlived`), fordi serveren ikke har et domæne.

### 5. De to miljøer

For hvert miljø (`dev` og `prod`):

```bash
ENV=dev
sudo install -d /opt/risk/$ENV
sudo install -o root -g root -m 644 ~/risk-infra/env/compose.yml /opt/risk/$ENV/
sudo cp -r ~/risk-infra/env/initdb /opt/risk/$ENV/ && sudo chmod -R u=rwX,go=rX /opt/risk/$ENV/initdb
sudo install -o root -g root -m 600 ~/risk-infra/env/.env.example /opt/risk/$ENV/.env
sudo bash ~/risk-infra/bin/gen-secrets.sh $ENV
```

Ret derefter `/opt/risk/$ENV/.env`. Værdierne for prod står i kommentarerne i filen:

- `ENV_NAME`, `PUBLIC_URL`, `EDGE_NETWORK`, `EDGE_SUBNET` og `METRICS_NETWORK` til miljøet.
- `DB_MEM_LIMIT` og `API_MEM_LIMIT`. Prod bruger i dag 512m til begge, dev 256m og 384m.
- **`API_IMAGE`, `MIGRATOR_IMAGE` og `FRONTEND_IMAGE` første gang.** `compose.yml` kræver alle tre, også
  når kun én komponent deployes, så de skal være udfyldt, før første deploy kan køre. Brug de nyeste digests
  fra GHCR (`ghcr.io/dtu-gruppe-7/risk-api@sha256:…` osv.). Bagefter sætter `risk-deploy` dem selv.

`gen-secrets.sh` afbryder, hvis `secrets/` findes i forvejen, så den aldrig overskriver eksisterende passwords.
Filerne ejes af den bruger, der skal læse dem: uid 70 for Postgres og 1654 for .NET.

Start databasen. `initdb/01-roles.sh` kører kun, når volumen er tom, og opretter `risk_migrator` (ejer
skemaet) og `risk_app` (kun data):

```bash
sudo docker compose -f /opt/risk/$ENV/compose.yml up -d db
```

Selve migrationerne og API'et startes af det første deploy (trin 7).

#### Mails fra API'et (Brevo)

API'et sender mails med bekræftelse af email ved oprettelse og links til nulstilling af password. Det
sker via [Brevo](https://www.brevo.com/)s HTTP-API på port 443, fordi universitetsnettet blokerer SMTP
på 587 og 465. Brevo kræver ikke et eget domæne, kun én verificeret afsenderadresse. Gratisplanen giver
300 mails om dagen.

Én gang (fælles for dev og prod):

1. Opret en konto hos Brevo.
2. **Senders, Domains & Dedicated IPs → Senders → Add a sender**: tilføj den adresse, der skal stå som
   afsender, og bekræft den via mailen fra Brevo.
3. **SMTP & API → API Keys → Generate a new API key**.
4. **Security → Authorised IPs**: tilføj serverens IP, eller slå blokeringen fra. Ellers afviser Brevo
   API'ets kald med `401 unauthorized`, og API'et logger `Gave up sending the email`.

For hvert miljø:

```bash
ENV=dev
# read -s viser ikke nøglen og gemmer den ikke i shell-historikken.
read -rsp "Brevo API-nøgle: " KEY; echo
printf '%s' "$KEY" | sudo tee /opt/risk/$ENV/secrets/brevo_api_key >/dev/null; unset KEY
sudo chown 1654:1654 /opt/risk/$ENV/secrets/brevo_api_key
sudo chmod 400 /opt/risk/$ENV/secrets/brevo_api_key
```

Sæt `MAIL_FROM` i `/opt/risk/$ENV/.env` til den verificerede afsender. Linkene i mailene peger på
`PUBLIC_URL`.

**Et miljø, der kørte før mails kom til**, skal have både secret-filen og `MAIL_FROM`, før næste deploy
af backenden. Ellers stopper `docker compose` (manglende fil eller variabel), eller API'et nægter at
starte (`Ugyldig Email-konfiguration`). Installér også den nye `env/compose.yml` (trin 5 øverst).

Godt at vide:

- Mails fra en Gmail- eller Hotmail-adresse via Brevo havner oftere i spam, fordi afsenderdomænet ikke er
  jeres. Bed brugerne tjekke spam-mappen. Det løses kun med et eget domæne.
- Kun én mail af hver slags pr. adresse pr. minut (`Email__CooldownSeconds`, standard 60).
- Ved første deploy efter ændringen skal alle eksisterende brugere bekræfte deres email. Login svarer
  med en knap til at få mailen sendt igen, og "Glemt password" bekræfter også.
- Tjek efter deploy, at API-containeren kan nå internettet: `sudo docker logs risk-$ENV-api` skal vise
  `Sent the email` efter en oprettelse.

### 6. Deploy-brugeren

```bash
sudo install -o root -g root -m 755 ~/risk-infra/bin/risk-deploy-ssh /usr/local/bin/
sudo install -d -o root -g root -m 755 /opt/risk/bin
sudo install -o root -g root -m 755 ~/risk-infra/bin/risk-deploy /opt/risk/bin/
sudo install -o root -g root -m 440 ~/risk-infra/system/sudoers.d/risk-deploy /etc/sudoers.d/
sudo visudo -c
sudo useradd -m -s /bin/bash deploy
sudo install -d -o deploy -g deploy -m 700 /home/deploy/.ssh
```

- `risk-deploy` kører som root. Den og mappen `/opt/risk/bin` skal ejes af root, og `deploy` må ikke kunne
  skrive i dem. Ellers kan `deploy` blive root.
- Lav én SSH-nøgle pr. miljø og komponent (fire i alt), og læg de offentlige nøgler i
  `/home/deploy/.ssh/authorized_keys` efter mønstret i `system/authorized_keys.example`. Hver linje låser
  nøglen til én forced command, fx `risk-deploy-ssh dev backend`, så en lækket nøgle kun kan deploye én
  komponent til ét miljø. Brug de samme begrænsende flag som på den nuværende server (fx `restrict`), så
  nøglerne hverken kan åbne en shell, en pty eller en tunnel.
- Tilføj blokken fra `system/sshd_config-grafana-tunnel.txt` nederst i `/etc/ssh/sshd_config`, og følg
  tjekkene i filen, før `sshd` genindlæses.

### 7. GitHub

CD-workflowet i `Risk-backend` og `Risk-frontend` har et GitHub-environment pr. miljø (`dev` og `prod`)
med tre secrets:

| Secret | Indhold |
| --- | --- |
| `DEPLOY_SSH_KEY` | Den private nøgle til miljøet og komponenten |
| `DEPLOY_KNOWN_HOSTS` | Serverens host key (`ssh-keyscan <SERVER_IP>`, tjekket mod serverens fingeraftryk) |
| `DEPLOY_HOST` | `deploy@<SERVER_IP>` |

Start et deploy af backend og derefter frontend til dev (fx `workflow_dispatch` på `cd.yml`). `risk-deploy`
verificerer signaturen, tager en backup, kører migrationerne og starter API'et. Tjek bagefter:

```bash
sudo tail -n 20 /var/log/risk-deploy.log
curl -fsS https://<SERVER_IP>:8443/api/map >/dev/null && echo OK
```

Gentag for prod.

## En ændring i repoet ud på serveren

Der er ingen automatik: ændringer i dette repo kopieres op i hånden. Gør det i denne rækkefølge, så et
forkert script aldrig når at køre som root:

1. Kopiér filen op:

   ```bash
   scp bin/risk-deploy user@<SERVER_IP>:~/
   ```

2. Tjek den på serveren, før den installeres:

   ```bash
   bash -n ~/risk-deploy                         # syntaksfejl?
   grep -c $'\r' ~/risk-deploy                    # skal give 0 (ingen Windows-linjeskift)
   ```

   `scp` kopierer arbejdskopien, ikke det, der er committet. En editor på Windows kan gemme CRLF, selvom git
   har LF. Giver `grep` mere end 0, så hent filen frisk fra git lokalt (`Remove-Item <fil>; git checkout -- <fil>`)
   og kopiér den igen.

3. Installér den med root som ejer, og sammenlign med repoet:

   ```bash
   sudo install -o root -g root -m 755 ~/risk-deploy /opt/risk/bin/risk-deploy && rm ~/risk-deploy
   sudo sha256sum /opt/risk/bin/risk-deploy      # på serveren (/opt/risk kan kun læses af root)
   sha256sum bin/risk-deploy                     # lokalt: skal give det samme
   ```

4. Aktivér ændringen:

| Ændret fil | Aktiveres med |
| --- | --- |
| `bin/risk-deploy`, `bin/risk-deploy-ssh` | Ingenting. Bruges ved næste deploy |
| `caddy/conf/Caddyfile` | Se "Caddyfile" herunder. Valider den nye fil, *før* den installeres |
| `caddy/compose.yml` | `sudo docker compose -f /opt/risk/caddy/compose.yml up -d`. Containeren laves om, og dev og prod er nede i et par sekunder |
| `env/compose.yml` | Dev først: installér i `/opt/risk/dev/`, kør `sudo docker compose -f /opt/risk/dev/compose.yml config -q` og `… up -d`, og tjek dev. Derefter prod. Ændres Postgres-imaget, laves databasen om: API'et mister forbindelsen i nogle sekunder, men data ligger i volumen |
| `system/journald.conf.d/risk-size.conf` | Installér i `/etc/systemd/journald.conf.d/`, og kør `sudo systemctl restart systemd-journald` |
| `system/sudoers.d/risk-deploy` | Installér med `-m 440`, og kør `sudo visudo -c` |
| `monitoring/…` | Se [monitoring/README.md](monitoring/README.md). `up -d` laver ikke containeren om, når kun `prometheus.yml` eller Grafanas provisioning er ændret |

#### Caddyfile

Caddy mounter mappen `/opt/risk/caddy/conf` og ikke selve filen. En bind mount af en enkelt fil følger
filens inode, og `install` laver en ny fil med en ny inode. Containeren ville så blive ved med at se den gamle
fil, og både `caddy validate` og `caddy reload` inde i containeren ville tjekke den gamle fil og melde OK.
Det skete den 28. november 2026: en fejl i den nye fil blev først opdaget ved en genstart, og dev og prod var
nede i cirka 5 minutter.

```bash
# 1. Valider den NYE fil i en midlertidig container med samme image som caddy/compose.yml
grep -c $'\r' ~/Caddyfile                                           # skal give 0
sudo docker run --rm -e SERVER_IP=<SERVER_IP> -v ~/Caddyfile:/etc/caddy/Caddyfile:ro \
  "$(sudo docker inspect risk-caddy --format '{{.Config.Image}}')" caddy validate --config /etc/caddy/Caddyfile

# 2. Installér og genindlæs. Ingen nedetid
sudo install -o root -g root -m 644 ~/Caddyfile /opt/risk/caddy/conf/Caddyfile && rm ~/Caddyfile
sudo docker exec risk-caddy sha256sum /etc/caddy/Caddyfile          # skal være den nye fil
sudo docker exec risk-caddy caddy reload --config /etc/caddy/Caddyfile
```

#### Images, der er pinnet

Caddy, Postgres, Prometheus og Grafana er pinnet til digest i compose-filerne (`<navn>:<version>@sha256:…`).
De får derfor ikke sikkerhedsopdateringer af sig selv, og repoet har ingen Dependabot. Dependabot kunne godt
holde compose-filerne opdateret, men det koster Actions-minutter i et privat repo. En opdatering laves i hånden:

1. Find digesten for den nye version: `docker buildx imagetools inspect <navn>:<version>` (linjen `Digest:`).
2. Ret compose-filen, og aktivér den efter tabellen ovenfor. Dev først for `env/compose.yml`.

Images fra GHCR (API, migrator og frontend) er ikke med her. De sættes af `risk-deploy`, og `risk-deploy`
sletter gamle versioner selv: den beholder de images, der står i `.env` og `.env.previous` i begge miljøer.

*Kendt begrænsning:* Intet sikrer, at serveren og repoet er ens. En ændring direkte på serveren bliver ikke
opdaget. Ret derfor altid i repoet først, og kopiér derfra.

## Gendannelse af en backup

`risk-deploy` tager en `pg_dump -Fc` af databasen før hver migration, på både dev og prod. Backupperne
ligger i `/var/backups/risk/<miljø>-<tidspunkt>.dump` med rettighederne 600, og de 10 nyeste gemmes pr.
miljø. Kun root kan læse mappen, fordi backupperne indeholder emails og password-hashes.

> **Ikke afprøvet.** Fremgangsmåden er skrevet ud fra, hvordan backupperne laves. Testen i opgave 23 blev
> fravalgt, fordi prods database var tom. Fejlen med `<` herunder blev fundet ved gennemlæsning og er rettet.
> Afprøv gendannelsen på en kopi, før der er rigtige brugere på prod.

Alle kommandoer læser backuppen med `sudo cat … |`. En omdirigering som `sudo docker … < "$BACKUP"` virker
ikke: `<` udføres af din egen shell og ikke af `sudo`, og din bruger må ikke læse `/var/backups/risk`.

### Typisk situation: en migration fejlede halvvejs

`risk-deploy` stopper så med `migrationen fejlede - API'et er ikke ændret. Backup: <fil>`, og `.env` er sat
tilbage til den forrige version. API'et kører stadig, men databasen kan være halvt migreret.

1. Find backuppen fra fejlbeskeden eller den nyeste til miljøet:

   ```bash
   sudo ls -lt /var/backups/risk/ | head
   ENV=prod
   BACKUP=/var/backups/risk/prod-20261128T120000.dump    # ret til den rigtige fil
   ```

2. Tjek, at filen kan læses, før noget slettes:

   ```bash
   sudo cat "$BACKUP" | sudo docker compose -f /opt/risk/$ENV/compose.yml exec -T db pg_restore --list | head
   ```

3. Stop API'et, så ingen forbindelser holder databasen åben:

   ```bash
   sudo docker compose -f /opt/risk/$ENV/compose.yml stop api
   ```

4. Gendan. `--create --clean` sletter databasen `risk` og laver den igen ud fra backuppen, inklusive ejer
   (`risk_migrator`) og rettigheder. Det fjerner også tabeller, som en halv migration nåede at oprette.
   Rollerne (`risk_migrator` og `risk_app`) ligger ikke i backuppen. De hører til miljøets egen
   Postgres-instans og findes i forvejen, fordi `initdb/01-roles.sh` oprettede dem, da volumen var ny.

   ```bash
   sudo cat "$BACKUP" | sudo docker compose -f /opt/risk/$ENV/compose.yml exec -T db \
     pg_restore -U postgres -d postgres --create --clean --if-exists --exit-on-error
   ```

5. Tjek data, og start API'et igen:

   ```bash
   sudo docker compose -f /opt/risk/$ENV/compose.yml exec -T db \
     psql -U postgres -d risk -c 'select count(*) from "AspNetUsers"' \
                              -c 'select "MigrationId" from "__EFMigrationsHistory" order by 1 desc limit 3'
   sudo docker compose -f /opt/risk/$ENV/compose.yml up -d --no-deps api
   curl -fsS https://<SERVER_IP>/api/map >/dev/null && echo OK    # :8443 for dev
   ```

   Den nyeste migration i historikken skal være den, der var før det fejlede deploy.

### Hvis hele maskinen er tabt

Backupperne ligger på samme VM som databaserne. Er maskinen tabt, er backupperne også tabt. Det er en kendt
begrænsning: en rigtig løsning ville kopiere dem til et andet sted efter hver backup.

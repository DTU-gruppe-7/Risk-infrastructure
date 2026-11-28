# Risk-infrastructure

Serveropsætningen for Risk: Caddy, de to miljøer (dev og prod), monitoring, deploy-scriptet og DORA-tallene.
Repoet er privat, fordi det beskriver serveren i detaljer. Hemmeligheder ligger aldrig her.

> Resten af README'en (ny server, hvordan en ændring kommer ud på serveren, gendannelse af backup)
> skrives i opgave 22.

## Adresser

| Miljø | Adresse | Kører |
| --- | --- | --- |
| prod | `https://130.225.170.66` | `main` |
| dev | `https://130.225.170.66:8443` | `develop` |

## Frontend mod dev-serveren

Opret `.env.development.local` i `Risk-frontend` (filen er git-ignoreret):

```bash
VITE_PROXY_TARGET=https://130.225.170.66:8443
```

Genstart `npm run dev` bagefter. Data på dev deles med resten af gruppen.
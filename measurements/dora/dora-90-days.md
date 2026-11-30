## DORA-metrikker, 2026-09-01 til 2026-11-30 (90 dage)

| Repo | Miljø | Deploys | Pr. uge | Lead time, median (n) | Change failure rate | Recovery time, median | Rework rate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| backend | dev | 41 | 3,2 | 8,0 t (76) | 5 % (2 af 43) | 2,7 dage | 2 % (1 af 40) |
| backend | prod | 3 | 0,2 | 21,9 dage (84) | 0 % (0 af 3) | – | 0 % (0 af 2) |
| frontend | dev | 38 | 3,0 | 12,1 t (71) | 3 % (1 af 39) | 4,0 dage | 14 % (5 af 36) |
| frontend | prod | 3 | 0,2 | 18,1 dage (71) | 0 % (0 af 3) | – | 0 % (0 af 2) |

**Definitioner**

- *Deploy:* en kørsel af `cd.yml`, hvor jobbet "Deploy to dev" eller "Deploy to prod" kørte. Kørsler, hvor jobbet blev sprunget over (Dependabot-commits, der venter på nat-buildet), tæller ikke.
- *Deployment frequency:* vellykkede deploys i perioden og i gennemsnit pr. uge.
- *Lead time for changes:* medianen af tiden fra første commit i en PR til det vellykkede deploy, den kom med i. Første commit i PR'en bruges, fordi squash-merge skjuler, hvornår arbejdet begyndte. (n) er antal PR'er.
- *Change failure rate:* andelen af deploy-forsøg, hvor deploy-jobbet fejlede, fx fordi migrationen fejlede, eller den nye version ikke blev sund og blev rullet tilbage. Fejl, der først bliver opdaget efter et vellykket deploy, er ikke med.
- *Failed deployment recovery time:* medianen af tiden fra et fejlet deploy til næste vellykkede deploy til samme miljø. `risk-deploy` ruller selv tilbage til den forrige version, så tjenesten var ikke nede i den tid. Tallet måler, hvor længe ændringen ventede på at komme ud.
- *Deployment rework rate:* andelen af vellykkede deploys, hvor alle PR'er er rettelser (titlen starter med fix, hotfix eller revert). Det afhænger af, at PR-titlerne følger den konvention.


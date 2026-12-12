# Cum pornești repository-ul `hooklab` (Eduard, până pe 8 decembrie)

În kit sunt doar **planul și materialele**, fără nicio linie de cod:
- `README.md` (contractul tehnic), `fake_job.json` (datele de test), `requirements*.txt`, `.gitignore`, `.env.example`;
- `assets/`: stilul, textele de rezervă, refrenele, creditele (de la Andrei) și `brand/` (logo-ul);
- `docs/`: ciorna descrierii pentru juriu și machetele paginii (`design_pagina_*.png`).

Regulamentul HACKSTAGE: ideile, schițele și planul se pot pregăti dinainte, **codul se scrie doar la hackathon**. Fișierele din `app/` și `web/` **nu există**: le creează prompturile din HQ, pe 12 decembrie, după ora 10:00.

1. Dezarhivezi `hooklab-start.zip`. Obții folderul `hooklab`.
2. GitHub Desktop → File → **Add local repository** → alegi folderul `hooklab` → apare „This directory does not appear to be a Git repository” → **create a repository** → Name: `hooklab`, fără README, fără .gitignore, fără licență (le ai deja) → **Create repository**.
3. Jos-stânga, la Summary scrii `planul si materialele` → **Commit to main** → sus **Publish repository** → lași bifat **„Keep this code private”** → Publish. (Îl faci public abia pe 13 decembrie, la predare.)
4. Pe fiecare laptop (Gaming, Varu-dezosatu, Corporate, M1): GitHub Desktop logat pe contul echipei (codul de autentificare vine pe telefonul tău) → File → **Clone repository** → `hooklab` → Local path: `C:\hooklab` (Windows) sau `~/hooklab` (Mac).
5. Pe fiecare laptop care rulează cod (Gaming, Varu-dezosatu, Corporate, Mac Intel): copiezi `.env.example` în `.env` și pui cheia reală (o ai doar tu). `.env` nu urcă pe GitHub.
6. De pe stick copiezi în `assets/` folderele `fonts/` (pe toate laptopurile care rulează cod, ca pagina să aibă Montserrat), iar pe Gaming și Varu-dezosatu și `backgrounds/` și `songs/`. Nu urcă pe GitHub.

Pe 12 decembrie, la 10:00, toată lumea face doar **Fetch origin → Pull origin** și rulează primul prompt.

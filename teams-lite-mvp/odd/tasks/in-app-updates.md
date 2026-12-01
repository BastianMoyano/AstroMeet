# In-app updates
Objective: download a new version in the background, install it silently like Orca does, and say what is new.
Branch: `feat/in-app-updates` (from main 280bec5, v0.10.0). Delivery: ask-on-risk. Runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests`. Risk: items 2 and 5 (runs a downloaded installer; installer change).

## Specs
- S1: "en atro meet cuando me dice que tengo actualizacion nueva que haga lo mismo que orca que se descargue desde la app y se instale en segundo plano como lo hace orca"
  - The installer downloads inside the app, in the background, only from this repo's GitHub release URL, and is used only if its SHA-256 matches the release asset's digest; otherwise the old "open in the browser" path remains.
  - "Reiniciar y actualizar" closes AstroMeet, installs with no windows and opens it again; when the update is ready and AstroMeet is closed normally, it installs silently on exit (as Orca does). Never while recording.
  - The background install skips the Tesseract task (it needs an administrator prompt).
- S2: "tambien que diga que cosas nuevas se esta actualizando o seccione nueva"
  - The banner offers "Novedades" with the release notes before updating; the first launch of the new version shows "Novedades de AstroMeet X" once.
  - Decision: release notes are written in Spanish from now on, since the app shows them.

## Tasks
- T1 S1, S2 inline — download, verify, silent install, relaunch, notes — pending
- T2 — independent verification (high risk) — pending

## Log
- L1 (2026-12-01, user): "crea los pr, lo otro en atro meet cuando me dice que tengo actualizacion nueva que haga lo mismo que orca que se descargue desde la app y se instale en segundo plano como lo hace orca, tambien que diga que cosas nuevas se esta actualizando o seccione nueva"
- L2: today the banner only opens the installer URL in the browser (app.py `_open_update`). The installer's [Run] entry is `postinstall skipifsilent`, so a /VERYSILENT install never reopens the app; a RELAUNCH parameter is needed. PRs #24-#26 were created first, as asked.

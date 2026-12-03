# Team tasks: colleagues mark the tasks they own through a shared folder

Objective: colleagues who also use AstroMeet see the tasks the user's minutes give them and mark them. Branch `feat/team-tasks` from `main` (0.16.0). Delivery: one PR, as the user asked ("crea pr"), reviewable commit by commit. Tests: `python -m unittest` (offscreen Qt), from `teams-lite-mvp` with `PYTHONPATH=src`.

## Specs
- S1 Shared folder, one file per person: "Si tus compañeros también usan AstroMeet: una carpeta compartida del equipo. Cada AstroMeet escribe solo su propio archivo de estados en una carpeta de SharePoint sincronizada, y lee los de los demás." Each install writes only `astromeet-equipo/<member id>.json` in the chosen folder. The write is atomic and never touches another member's file. Unreadable or half-synced files are skipped.
- S2 What is shared: "eliges la carpeta compartida (…) y qué organizaciones comparten sus tareas (las demás quedan privadas)". The file holds the person's name (*Tu nombre en la transcripción*), the tasks of the chosen organizations (text, owner, date, priority, state, solution, meeting, place) and the changes the person made to colleagues' tasks.
- S3 Colleagues see and mark theirs: "Tus compañeros ven lo suyo: su AstroMeet muestra en Tareas las tareas compartidas cuyo responsable es él (marcadas «Del equipo · de Bastián») y puede marcarlas hechas, moverlas de columna y escribir la solución; eso va a su propio archivo."
- S4 The owner gets the changes: "Tu AstroMeet recibe los cambios: lee esos archivos y aplica el estado a tus tareas; si dos personas cambian lo mismo, gana el último cambio."
- S5 Names must match: "el «Tu nombre» de cada compañero tiene que coincidir con cómo lo nombran las minutas (Personas… ayuda a unificarlo)." Owners match like people do (`person_key`). Without a name set, nothing is received, and Configuración says why.
- S6 Setup: "Nueva pestaña Configuración › Equipo". The tab chooses the folder and the shared organizations, and says what is shared and who else is in the folder.
- Assumptions:
  - Colleagues can change only state (column, done) and solution. Owner, priority and description stay with the owner.
  - Team tasks have no *Ver minuta*, because the minutes are on the owner's PC.
  - They show with the organization filter on *Todas* or *Del equipo*.
  - Sync runs when Tareas refreshes and every minute while AstroMeet is open.

## Tasks
- T1 S1, S2, S4, S5 — `team.py` domain: settings, publish, read members, tasks for me, apply colleagues' changes, `sync` — inline — done (RED: ImportError; GREEN: 11 tests, suite 481 OK)
- T2 S3 — Tareas shows team tasks and routes their actions to the team file; periodic sync — inline — done (RED: 3 UI + 1 domain failing; GREEN: suite 485 OK)
- T3 S6 — Configuración › Equipo tab — inline — done (RED: KeyError Equipo + ImportError leave; GREEN: suite 487 OK)
- T4 — README — inline — done (Team tasks section, four tabs, project structure)

Route evidence: T2 and T3 depend on T1, so the units are not independent and there are no parallel writers. Risk: item 4 (concurrency: several writers on a synced folder), so an independent verifier runs at the feature's end.

- T5 S1, S4 — strengthen the folder sync (verifier F1-F6 and the user's request) — inline — done (RED: 8 tests; GREEN: suite 494 OK; verifier probes P1-P4, P6-P8 pass)

## Log
- L1 (2026-12-03, user): "me gusta la 4" — about: "Si tus compañeros también usan AstroMeet: una carpeta compartida del equipo. Cada AstroMeet escribe solo su propio archivo de estados en una carpeta de SharePoint sincronizada, y lee los de los demás. Nunca hay conflictos porque nadie escribe el archivo de otro. Sigue siendo local, sin servidor ni Azure, y cada uno marca sus tareas desde su app." Then, to the detailed design: "si avanza".
- L2 (2026-12-03, T1): two gaps fixed while designing the tests.
  - Race: after applying a colleague's change, the owner publishes the time of that change, not the time of the publish. Otherwise a newer change made in between would lose.
  - Authorship: only changes from the file of the person the task names count, for the owner and for colleagues alike.
  - A stored change carries no `by`; its author comes from the file it is in.
  - Mutation check: reverting the race fix fails its test.
- L3 (2026-12-03, T2): the Del equipo filter and the read-only fields are in; the sync runs every minute.
  - The filter shows only when a team folder is chosen, and no team.json is created before that.
  - publish skips rewriting an unchanged file, so OneDrive uploads nothing.
  - The periodic sync waits while a task is being edited or dragged. An explicit TaskCard.dragging flag replaced QApplication.mouseButtons(), which another test left stuck and made the full suite fail.
  - Mutation check: dropping the edit guard fails its test.
- L4 (2026-12-03, T3): Equipo sits between Organización and Respaldos.
  - Dejar de compartir deletes only this PC's file.
  - No team.json exists until a folder is chosen.
  - The offscreen screenshot showed a white list with invisible checkboxes. It now uses adminList, and the checkbox style also covers QListWidget::indicator; only this list has checkable items.
- L5 (2026-12-03, T4): README documents team tasks. team.json is backed up on purpose: a PC restored from the backup stays the same member, with no duplicate file in the folder.
- L6 (2026-12-03, user): "de acuerdo creo que no falta como reforzar la sincronizacion de la carpeta".
- L7 (2026-12-03, independent verifier): S2, S3, S5 and S6 PASS; S1 PARTIAL; S4 FAIL. Findings:
  - F1 (blocker): own changed times were read from the shared folder, so a missing or half-synced own file made colleague changes lose.
  - F2: an OneDrive conflict copy duplicated a member.
  - F3: deeply nested JSON or an extreme time crashed the app.
  - F4: an owner move was stamped at publish time.
  - F5: a .tmp was left behind after a lock.
  - F6: the timer synced twice.
- L8 (2026-12-03, T5): fixes for those findings.
  - F1, F4: team.json keeps "published" (state, solution, since when), updated even while the folder is away. sync raises OSError when the folder is gone.
  - F2: read_members keeps the newest file per member.
  - F3: RecursionError, OverflowError and out-of-range times are skipped, and TasksPage catches any sync error.
  - F5: os.replace is retried 3 times on PermissionError, and the temporary file is removed on failure and by leave.
  - F6: the timer's sync result is reused by refresh.
  - Equipo shows the last sync or its error, each colleague's last update, and the «Mantener siempre en este dispositivo» hint.
  - P5 (clock skew) is inherent to latest-change-wins; documented in the README.
  - The verifier's scratch folder was removed.
- L9 (2026-12-03, user): "cuando termienn y salga todo bien crea pr".
- L10 (2026-12-03, native review): the user granted it; lenses were risk, resilience and reliability.
  - One correction: R3-stale-applied-stamp. Publishing reused an old applied stamp after the owner reopened and redid the task, so a late colleague change could win. Fixed in 2eaca0e: the applied stamp counts only while it is newer than what was published. Regression test added; suite 495 OK.
  - Approved and acknowledged; lineage review-adcc15f90f7cc72c, authority burned.
  - Non-blocking follow-ups:
    - a member's file can shadow another's;
    - team identity is self-asserted, as designed;
    - team tasks vanish while the folder is away;
    - the sync runs on the UI thread;
    - the drag guard and the team-task move are not tested.

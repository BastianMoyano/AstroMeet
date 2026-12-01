# Hours, decisions and tasks due today (0.13.0)
Objective: meeting hours per client and project, the minutes' decisions next to the tasks with export, and a daily notice of tasks due.
Branch: `feat/hours-decisions-due-today` (from main 5fe9dde, v0.12.0). Delivery: ask-on-risk (chained PRs, delete branch on merge). Runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests` (check the exit code, not `tail`).

## Specs
- S1: "de todo esos me gusto solo el aviso de tareas, por general aun que no sea mi nombre" — the proposal was "A la mañana, Astro dice "Hoy vencen 2 tareas tuyas"": for every task, not only the user's.
- S2 (proposal 1): "Horas en reuniones por cliente y proyecto. Cuánto tiempo se fue en reuniones por organización y proyecto, por semana o por mes, con exportación a Excel/CSV."
- S3 (proposal 2, with the user's change): "en la 2 puede vivir en la sseecion de tarea asi se filtra el proyecto de cuantas tareas y deciciones se tomaron de una  veamos la posibilidad de explortar esa seccion"
  - Decisions are read from the minutes' "Decisiones" section (bullets, or the first column of a table).
  - Tareas shows tasks and decisions for the same filters and counts both; "Exportar…" saves the section with the current filters.
- Assumption: exports are CSV with `;` and UTF-8 with BOM, which Excel in Spanish opens directly; no new dependency (openpyxl is not installed).
- Assumption: the hours live in Organización, next to the organizations and projects they count.

## Tasks
- T1 S3 inline — decisions in Tareas, counts and export — done, RED then GREEN — 4247250
- T2 S2 inline — meeting hours by organization and project, export — done (tests written with the code: no RED observed) — c8bfc5e
- T3 S1 inline — tasks due today notice — done, RED then GREEN — 084e1ad
- T4 — release 0.13.0 after the user's approval — pending

## Log
- L1 (2026-12-01, user): "si demosle 1 y 2 pero en la 2 puede vivir en la sseecion de tarea asi se filtra el proyecto de cuantas tareas y deciciones se tomaron de una  veamos la posibilidad de explortar esa seccion"
- L2: earlier in the same conversation the user also asked for the task notice "por general aun que no sea mi nombre". Real minutes write Decisiones as bullet lists.
- L3: T1 decisions parsed from bullets, numbered items or a table's first column; 90 decisions read from the 12 real minutes, no Markdown left. Tareas gets Tareas/Decisiones views, '· N decisiones' in the title, and Exportar… (CSV `;`, UTF-8 BOM, tasks incl. done then decisions, with Lugar).
- L4: T2 Horas en reuniones card in Organización (Esta semana / Este mes / Mes anterior / Todo), refreshed on opening the section; real November data: Zenith › Facturador 3 h 16 min in 3 meetings, etc. CSV with decimal comma and h:mm plus a total.
- L5: T3 the startup notice now says what is due today and overdue for every task, and repeats each morning from 8:00 when AstroMeet stayed open. The earlier test of 'nothing to say' on 1/12 changed date, since a task is due that day under the new rule. Suite OK (exit code checked) after each task.

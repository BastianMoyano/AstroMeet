# Tareas backlog: priority, description, manual tasks, solved summary, owner notices, Astro context

Objective: the Tareas items left out of the Kanban base (#38), except the audio fragment. Branch `feat/tasks-priority-manual`, stacked on #39 (`feat/tasks-owner-solution`). Delivery: `stacked-to-main`, as #37/#38. Tests: `python -m unittest` (offscreen Qt), from `teams-lite-mvp` with `PYTHONPATH=src`.

## Specs
- S1 Priority: "Prioridad. Alta, media o baja en la tarjeta, y ordenar por eso dentro de cada columna." Set in the detail panel, saved per task in `tasks.json` (`priority`); default media. Cards show it; each column puts Alta first, then Media, then Baja, keeping the previous order inside each level.
- S2 Description: "Descripción. Más detalle que el título de una línea de la minuta." A Descripción field in the detail panel, saved with Guardar like the solution (`description` in `tasks.json`).
- S3 Manual tasks: "Añadir tarea a mano. Hoy el tablero solo muestra lo que trae la minuta. Si algo surge fuera de una reunión, no tenés dónde anotarlo." An «Añadir tarea» button in Tareas opens a form: Tarea (required), Responsable, Fecha, Prioridad, Descripción and its place (organization and project, from the current filters). They live in the data folder (so backups carry them), follow the same filters, columns, owner, solution, done day and export as minutes' tasks, show that they were added by hand instead of a meeting, have no «Ver minuta», and can be deleted. Assumption: the text and date are set when adding; to change them, delete and add again.
- S4 Solved summary and export: "La solución en el export y en Teams. Hoy el CSV y Copiar para Teams no incluyen la Solución. Un «resumen de lo resuelto esta semana» para pegar en el chat sale casi gratis, porque ya guardamos `done_on`." The CSV gains Prioridad, Descripción and Solución columns; a «Copiar resueltas» action copies the done tasks Hechas shows (its range), by owner, each with its solution.
- S5 Owner notices: "Avisos por responsable. Astro ya avisa de las vencidas en general. Podría decir «Ana tiene 2 vencidas» usando el responsable reasignado." The due-today/overdue notice adds who they belong to, by owner (the reassigned one).
- S6 Astro context: "Contexto de Astro. Que la mascota comente la tarea o resuma su estado." Assumption: computed locally, no AI call (the user wants the app light): the detail panel shows a short «Astro dice» note about the task (how soon it is due or how late, how much else its owner has pending, what else its meeting left pending).
- Out of scope (user): "hagamos todo menos la 4 eso me pondria lento la app y el almacenamiento" — no audio fragment.

## Tasks
- T1 S1, S2 — priority and description (domain, card, panel) — inline — done, `562e5a4`
- T2 S3 — manual tasks — inline — done, `4d99aa9` (+ dialog theme and toolbar fix `33e4bc5`)
- T3 S4 — CSV columns and «Copiar resueltas» — inline — done, `1ebc782`
- T4 S5 — owner breakdown in the task notice — inline — done, `1085ce8`
- T5 S6 — Astro context in the panel — inline — done, `d0ba1d4`

Route evidence: every task edits `tasks.py` and `tasks_ui.py`, so no two units have disjoint edit surfaces: no parallel writers.

## Log
- L1 (2026-12-03, user): "hagamos todo menos la 4  eso me pondria lento la app y el almacenamiento" — answering the list: close the rename; 1 Añadir tarea a mano; 2 Prioridad; 3 Descripción; 4 Fragmento de audio; 5 Contexto de Astro; the solution in the export and Teams; owner notices.
- L2: the rename went out as #40 (`fix/repo-rename-astromeet`). Forecast for this feature: about 900 authored changed lines, over 400: stacked PRs at publish time.
- L3: every task written test-first (RED seen, then GREEN); full suite 457 tests OK offscreen after each commit. Decisions on the way: the new CSV columns go last and the description column is called «Detalle» (column 2 is already «Descripción»); the notice names up to three owners ("y N personas más"); the owner list of a panel or the add form covers the current organization and project (no extra read of every minute). An offscreen screenshot showed the add dialog unreadable (system light background under the app's light labels) and the toolbar crowded: fixed in `33e4bc5`. The «Personas…» dialog has the same contrast problem; it predates this feature and is left as a follow-up.
- L4: delivery slices (stacked to main, after #39): A `562e5a4` priority and description (175 lines); B `4d99aa9` manual tasks (399); C `1ebc782`..`33e4bc5` + this log: solved summary and export, owner notices, Astro context, dialog fix (~400). Pending: a run in the real app with real fonts.

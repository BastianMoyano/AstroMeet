# Tareas as a Kanban board
Objective: Tareas becomes a Kanban board (Pendientes, En progreso, Bloqueadas, Hechas), decisions become context cards instead of rows, and selecting a task or decision opens a side panel without leaving the section.
Branch: `feat/tasks-kanban` (stacked on `feat/respaldos-section`, PR #36). Delivery: ask-on-risk, stacked PRs to main. Runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen <main checkout>/.venv/Scripts/python.exe -m unittest discover -s tests` (check the exit code).

## Specs
- S1: "quiero usar kanban". Tareas shows four columns, Pendientes, En progreso, Bloqueadas and Hechas, each with its count, as in the user's mockup. A task moves between columns and its column is saved per task; checking a card marks it done. Scope chosen by the user: "Kanban base": no priority, description, Astro context, audio fragment or "Añadir tarea".
- S2: "Las decisiones no deberían presentarse como tareas con casillas de verificación. Son un registro histórico de los acuerdos tomados durante las reuniones." / "Las mostraría mediante tarjetas con el contexto de cada acuerdo." Decisions show as cards with their meeting, date and place, never with a checkbox.
- S3: "Al seleccionar una tarea o decisión, abriría un panel lateral sin abandonar la pantalla principal." The panel shows the task's owner, estimated date, meeting and "Ver minuta" (or the decision's context), and closes with ×.

## Tasks
- T1 S1 inline — board column saved per task in tasks.json, next to done/reopened — done, RED then GREEN — 0936468
- T2 S1 inline — Kanban board: columns, cards, move (menu and drag), check to finish, summary chips — done — 4e947b2
- T3 S3 inline — side detail panel for a task and a decision — done — 4e947b2
- T4 S2 inline — decisions as context cards with meeting, day and place — done — 4e947b2

## Log
- L1 (2026-12-02, user): "lo otro que quiero mejor  la seccion de tarea" with pasted text "quiero usar kanban, megusto / Las decisiones no deberían presentarse como tareas con casillas de verificación. Son un registro histórico de los acuerdos tomados durante las reuniones. / Las mostraría mediante tarjetas con el contexto de cada acuerdo. y esta / Al seleccionar una tarea o decisión, abriría un panel lateral sin abandonar la pantalla principal." and a mockup of the board with a "Detalle de tarea" panel.
- L2 (2026-12-02, user choice): "Kanban base (Recommended)": 4 columns with the state saved per task, side panel with owner, date, meeting and «Ver minuta», decisions as context cards; no priority, description, Astro context, audio or adding tasks.
- L3: Forecast about 850 authored changed lines: two stacked PRs (board and its state; panel and decision cards).
- L4: T1 tasks.json gains an optional `state` map (progress/blocked) next to `done` and `reopened`; a done task keeps its column, so unchecking it returns it there. Files without `state` stay byte-identical to before.
- L5: T2-T4 share tasks_ui.py and cross-reference each other (cards select into the panel, the panel moves cards), so they landed in one commit. Tests were rewritten with the code rather than first; RED observed against HEAD (8 errors), GREEN after; full suite 442 OK. "Ocultar hechas" is gone: Hechas is a column. Offscreen screenshots at 1672x941 and 1280x800 checked against the mockup; the detail panel scrolls in a short window and horizontal scrollbars now follow the dark theme app-wide.
- L6: Delivery: T1 (97 lines) and the UI commit (~1060 lines, mostly the tasks_ui.py rewrite and its tests) do not split cohesively further: the UI would need artificial intermediate states. Recommend PR 1 = T1, PR 2 = UI with a size exception.

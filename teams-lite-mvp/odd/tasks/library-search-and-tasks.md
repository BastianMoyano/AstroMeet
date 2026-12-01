# Library search and cross-meeting tasks
Objective: improvements 2 and 3 accepted by the user: a search box in the Biblioteca over transcripts and minutes, and a "Tareas" side-menu section that gathers the tasks of every meeting's minutes and lets the user mark them done.
Branch: feat/library-search-and-tasks (from main 7c530d3) · Delivery: ask-on-risk (forecast ~700 authored lines) · Test runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests` (from teams-lite-mvp, Git Bash)

## Specs

Accepted proposal, verbatim: "**Buscador en la Biblioteca.** `library_ui.py` no tiene ningún campo de búsqueda ni filtro. Con 50 reuniones, encontrar *"¿dónde hablamos de X?"* obliga a abrirlas una por una." and "**Seguimiento de tareas entre reuniones.** La minuta ya saca las tareas y el chat ya responde "Tareas por persona", pero todo eso queda encerrado en cada reunión. Una vista "Pendientes" por proyecto que junte las tareas de todas las minutas y te deje marcarlas como hechas convierte a AstroMeet en algo que abrís también entre reuniones."

- S1. The Biblioteca has a search box. A meeting matches when every word typed appears in its title, transcript or minutes, ignoring case and accents ("reunion" finds "reunión"). Design decision (L3): a scan of the meeting files, not an FTS5 index, so there is no index to keep in sync and no schema change.
- S2. Results list one row per matching line (up to 3 per meeting): the meeting title, its place (organization › project, or Cofre de reuniones) and the line; a transcript line shows its time and speaker. A meeting that matches only by title gets one row. Newest meetings first.
- S3. Activating a result opens the meeting in Grabar. A transcript line selects that line in *Transcripción*; a minutes line shows *Minuta*.
- S4. Clearing the box returns to the browsing view the user was in.
- S5. Tasks come from the "Tareas" table of each meeting's `minutes.md` (columns Tarea, Responsable, Fecha, as `minutes.py` asks the AI for them). A cell the minutes left as "No indicado" is shown as written. Minutes without that table have no tasks.
- S6. User decision (L4): "Sección nueva en el menú (Recommended)" — a "Tareas" item in the side menu, after Biblioteca, with organization and project filters and "Ocultar hechas". Columns: Hecha, Tarea, Responsable, Fecha, Reunión. Assumption: the header reuses the Organización room art until Tareas has its own.
- S7. Checking a task marks it done; the state is saved in the meeting folder (`tasks.json`), survives a restart, and travels with the folder. A task keeps its state when the minutes are regenerated with the same task text and owner.
- S8. Activating a task opens its meeting in Grabar showing *Minuta*.
- S9. README documents both features.

## Tasks

- [x] T1 · S1-S4, S9 · inline (no writer reason: one unit, shares app.py with T3) · search module + Biblioteca box + opening a hit · commit: fb7be55 (RED: module/attribute missing; GREEN: 11 tests; suite 316 OK; assess medium/under_budget, no review)
- [x] T2 · S5, S7 · inline · tasks module: minutes parser and done-state persistence · commit: fe207e1 (RED: module missing; GREEN: 7 tests; assess medium/under_budget)
- [x] T3 · S6, S8, S9 · inline · Tareas section in the side menu · commit: 33de56b (RED: no tasks_page; GREEN: 3 tests; 5 nav-order tests updated for the new section; suite 326 OK; assess medium/under_budget, no review)

## Log

- L1 (2026-12-01) User: "que otra mejora le vez a este producto que se le pueda realizar" / "mejorar o crear"
- L2 (2026-12-01) User: "sigue con el siguiente mejora 2  y 3"
- L3 Map: minutes ask for a Tareas table (`minutes.py:27-28`) that nothing parses back; SQLite has FTS5 but a file scan avoids index sync. Search on the UI thread with a debounce; file reads cached by mtime.
- L4 User chose "Sección nueva en el menú (Recommended)" for the tasks view.
- L5 Done. 3 work-unit commits, ~970 authored lines over main; every assess medium/under_budget, so the reviewed boundary stays at 7c530d3 (pending). tasks.json travels in exports because sharing.py exports every non-audio file. Not checked: the real app by hand (only offscreen tests). Next: user decides push/PR; branch exceeds ~400 lines, so ask-on-risk asks for a chain strategy at publish time.

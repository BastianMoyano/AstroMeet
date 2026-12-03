# Speaker name, minutes templates per organization, and a week view in Tareas

Objective: three features the user picked after 0.15.1. Branches stacked on `main`: `feat/local-speaker-name` → `feat/minutes-templates` → `feat/tasks-week-view`, one PR each. Tests: `python -m unittest` (offscreen Qt), from `teams-lite-mvp` with `PYTHONPATH=src`.

## Specs
- S1 Speaker name: "tambien en la grabacion  que pueda configar el nombre del hablate osea yo el local para que no diga remoto/local si no mi nombre esto configurable ya que puede ver hartas personas usando esta app". Assumption: a «Tu nombre» field in Grabar, kept in the data folder (`profile.json`), so each person using the app has their own. New transcripts label the microphone with it instead of "Local". The minutes prompt says that this name is who recorded. Older transcripts keep "Local", and the prompt still explains that label. Remote stays "Remoto/Desconocido".
- S2 Minutes templates: "Plantillas de minuta por organización. Que cada cliente tenga sus secciones propias, por ejemplo Riesgos o Próxima reunión, y que la IA las respete al generar." Assumption: in Organización, each organization has its own list of sections, one per line, written «Sección» or «Sección: qué debe incluir». The list is kept in the data folder. *Decisiones* and *Tareas* are always kept, because Tareas reads them. A meeting with no organization, or whose organization has no list, uses today's sections.
- S3 Week view: "Vista «Mi semana». Las tareas de una persona en una línea de tiempo de lunes a viernes, además del Kanban." Assumption: a third view in Tareas, next to Tareas and Decisiones, with one column per day from Monday to Friday. The view moves between weeks and follows the current filters, owner included. Selecting a task opens the same detail panel.

## Tasks
- T1 S1 — speaker name — inline — done, `3563b12` (RED: missing `load_local_name`, `recorder`; GREEN: 462 tests OK)
- T2 S2 — minutes templates — inline — done, `39cca66` (RED: no `minutes_templates`, no `sections`; GREEN: 468 tests OK)
- T3 S3 — week view — inline — done, `46fc965` (RED: no `week_button`; GREEN: 469 tests OK)

Route evidence: T1 and T2 both edit `minutes.py` and `app.py`, so they are not disjoint. T3 is disjoint, but it is small enough to stay inline. No parallel writers.

## Log
- L1 (2026-12-03, user): "4. Vista «Mi semana». Las tareas de una persona en una línea de tiempo de lunes a viernes, además del Kanban. 5. Plantillas de minuta por organización. Que cada cliente tenga sus secciones propias, por ejemplo Riesgos o Próxima reunión, y que la IA las respete al generar. tambien en la grabacion  que pueda configar el nombre del hablate osea yo el local para que no diga remoto/local si no mi nombre esto configurable ya que puede ver hartas personas usando esta app"
- L2: The forecast is about 700 authored changed lines across three PRs.
- L3: All three are done with tests (469 OK) and offscreen screenshots of the Organización card and Semana. Semana columns are 260 px minimum, because a card needs about 230 px. Risk: none for all three: new optional arguments and new data files, and the board cards moved to one shared builder that its existing tests cover. Next: push and open the stacked PRs when the user says so.

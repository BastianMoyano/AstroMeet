# Call end prompt, calendar titles and overdue tasks
Objective: ask to stop when the call ends, name meetings from the calendar, and warn about overdue tasks.
Branch: `feat/call-end-and-overdue-tasks` (calendar on its own branch). Delivery: ask-on-risk. Runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests`.

## Specs
- S1 (proposal 1, accepted): while recording, when the call app that was in a call stops using the microphone, Astro asks "¿Termino la grabación?" once. Never asks when no call was seen during the recording. Can be turned off in Mascota (on by default). Without Astro, a non-modal window asks.
- S2 (proposal 2, accepted): name the meeting from the Outlook calendar event happening when recording starts. Blocked on a decision: the user runs the new Outlook (`olk`), which has no local COM API.
- S3 (proposal 3, accepted): "Avisar las tareas vencidas." A task whose due date has passed and is not done is overdue; the Tareas section highlights and counts them, and the app warns at startup.
- S4: "si una tarea llega sin fecha como son reuniones de seguimientos que de 5 dias habiles si es que no se da fecha" — a task without a date is due 5 business days after its meeting.
  - Assumption: business days are Monday to Friday, no holidays.
  - Assumption: a date the parser cannot read (for example "próxima semana") counts as no date, and the shown date is marked as estimated.

## Tasks
- T1 S1 inline — call end prompt — done, RED (ImportError, UI attribute errors) then GREEN, suite 346 OK — 946d38c
- T2 S3, S4 inline — due dates, overdue highlight and startup warning — done, RED then GREEN, suite 354 OK — 88cf14c
- T3 S2 — calendar titles — blocked on the Outlook access decision

## Log
- L1 (2026-12-01, user): "1 2 y 3  Avisar las tareas vencidas. si una tarea llega sin fecha como son reuniones de seguimientos que de 5 dias habiles si es que no se da fecha"
- L2: proposals were 1) ask "¿Termino la grabación?" when the call ends, 2) title the meeting from the Outlook calendar, 3) warn about overdue tasks. Found the user runs the new Outlook (`olk` process); `pywin32`/`comtypes` are not dependencies.
- L3: T1 done. CallEndWatcher asks once after the recorded call app releases the mic ~6 s; Astro reuses ask_to_record (its button reads Detener while recording); window shows Terminar / Seguir grabando; Mascota setting ask_on_call_end.
- L4: T2 done. due_date reads ISO, d/m[/y], 'd de mes [de y]', hoy/mañana/pasado mañana and weekdays (next one after the meeting); otherwise meeting + 5 business days, marked '(estimada)'. Tareas shows 'Vencida · ...' in red and counts vencidas; 5 s after start the status line and Astro say 'Tienes N tareas vencidas. Están en Tareas.'. Read-only check on the installed app's data: 123 tasks, 118 estimated (92 'No indicado'), 104 done, none overdue today. Noticed a Fecha cell 'Realizado' (not treated as done).
- L5: next: S2 needs the user's choice of calendar access (new Outlook has no COM).

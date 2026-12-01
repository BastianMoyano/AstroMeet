# Pre-meeting recap and tasks by owner
Objective: recap the last meeting with the same Teams title when a call starts, and filter and copy tasks by owner.
Branch: `feat/minutes-with-real-dates` (after 5a40b57, minutes with real dates). Delivery: ask-on-risk. Runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests`.

## Specs
- S1: "Repaso antes de la reunión. Cuando arranca una llamada de Teams y su título coincide con reuniones anteriores, por ejemplo otra "Daily Zenith", Astro dice: "La última Daily Zenith dejó 3 tareas pendientes, 1 vencida". Se apoya en dos cosas que ya existen: el título que se toma desde Teams y las tareas."
  - Once per call. When "¿Quieres grabar?" is asked, the recap goes first in the same bubble; otherwise Astro (or the status line without Astro) says it alone.
  - Assumption: "la última" is the most recent earlier meeting with the same title (ignoring case and accents), never the recording in progress; without minutes it says so.
- S2: "Tareas por responsable, listas para mandar. En Tareas, un filtro por persona y un botón "Copiar para Teams" que arma el mensaje "Luis: Migrar el CRM (vie 05/12)…" para pegarlo en el chat."
  - Assumption: only pending tasks in the current filters are copied, one line per task, estimated or overdue dates marked.

## Tasks
- T1 S1 inline — recap when a Teams call starts — done, RED then GREEN, suite 369 OK — bf06cba
- T2 S2 inline — owner filter and "Copiar para Teams" — done, RED then GREEN, suite 370 OK — see git log

## Log
- L1 (2026-12-01, user): "y estas se relaizaron 2. Repaso antes de la reunión. [...] 3. Tareas por responsable, listas para mandar. [...]?" then "si" to doing them now on the same branch for 0.11.0.
- L2: T1 done. meeting_recap picks the newest earlier meeting with the same normalized title (excluding the recording in progress); the recap shares the "¿Quieres grabar?" bubble, else Astro.say + status line; once per call; Mascota option recap_on_call.
- L3: T2 done. Owner combo keyed by normalized owner (first spelling shown); Copiar para Teams copies pending tasks of the current filters as 'Owner: task (vie 04/12[, vencida|, estimada])'. Read-only check on the installed app's data: 45 distinct owners, 19 pending lines.

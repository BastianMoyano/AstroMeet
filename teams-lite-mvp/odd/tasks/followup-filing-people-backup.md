# Follow-up filing, people and backup (0.12.0)
Objective: file follow-up recordings like the previous meeting, merge owner aliases into people, and back up meetings daily.
Branch: `feat/followup-filing-people-backup` (from main db5502e, v0.11.0). Delivery: ask-on-risk. Runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests`.

## Specs
User: "dale y avanza con las 3 que me mencionaste saca la version 11 para luego ver la 12 si se hace bien lo de la descarga y instalacion". The three, as proposed to the user:
- S1 Archivar sola la grabación en su proyecto: "Si grabás en el Cofre y la última reunión con el mismo nombre de Teams está en Zenith › CRM, la grabación se archiva ahí sola. Si la grabaste eligiendo organización o proyecto a mano, no se toca."
  - Only a recording in the Cofre with a real title (typed, or taken from Teams) is filed; the placeholder titles never match. The newest earlier meeting with the same title that is filed in an organization decides. The status line says "Archivada en Zenith › CRM, como la Daily Zenith anterior."
- S2 Personas: "una pantalla para fusionar alias ("Luis", "Luis P.", "luis") en una persona, cruzada con los asistentes que detecta el OCR. El filtro por responsable y "Copiar para Teams" quedan limpios, y la IA puede usar los nombres buenos al escribir minutas."
- S3 Respaldo automático: "La app copiaría cada día las minutas, transcripciones y tareas (sin el audio pesado) a una carpeta de OneDrive, con restauración en un clic."
- S4: release 0.12.0 with these, to check that 0.11.0 downloads and installs it by itself.

## Tasks
- T1 S1 inline — file like the previous meeting — pending
- T2 S2 inline — people and aliases — pending
- T3 S3 inline — daily backup and restore — pending
- T4 S4 — release 0.12.0 after the user's approval — pending

## Log
- L1 (2026-12-01, user): "dale y avanza con las 3 que me mencionaste saca la version 11 para luego ver la 12 si se hace bien lo de la descarga y instalacion"
- L2: v0.11.0 released first (PR #27 merged after #24-#26; release commit db5502e).

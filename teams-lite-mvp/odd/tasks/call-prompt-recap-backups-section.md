# Record prompt, meeting recap and a Respaldos section
Objective: Astro asks to record when a meeting starts again, the recap of the previous meeting (pending tasks and last decisions) shows up, backups get their own menu section and meeting hours stop squeezing Organización.
Branch: `BastianMoyano/fix-meeting-record-prompt` (from main 44f192e, v0.13.0). Delivery: ask-on-risk. Runner: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen <main checkout>/.venv/Scripts/python.exe -m unittest discover -s tests` (check the exit code).

## Specs
- S1: "cuando se inicia un reu o yo inicio una, el astro no me dice si quiero grabar o no". Astro asks "¿Quieres grabar?" when a meeting starts, whoever starts it.
- S2: "aun no me sale las notificacion si hay tareas pendientes y las ultimas deciciones que se tomaron de la reun anterior". When a meeting starts, Astro says the previous meeting's pending tasks and its last decisions.
- S3: "en organizaicon, la seeccion de respondo debe estar en una seccion de menu de backups". The Respaldo card leaves Organización for its own menu section.
- S4: "hoeas nen reuon esta quitandole espacion a la configuracion de roanizacione sy proyectos". Horas en reuniones must not take space from the Organizaciones and Proyectos lists.

## Tasks
- T1 S1 S2 inline — detect calls from Windows' audio sessions and the Teams meeting window, not only the registry — done, RED then GREEN, live probe — cc0702f — Risk: item 6 (ctypes COM plumbing has no unit test): independent verifier
- T2 S2 inline — the recap also says the previous meeting's last decisions — done, RED then GREEN — cc0702f
- T3 S3 inline — Respaldos section in the menu — done, RED then GREEN — 2157376
- T4 S4 inline — Organización keeps its lists' height; hours below, page scrolls — done, RED then GREEN — 2157376

## Log
- L1 (2026-12-02, user): "cuando se inicia un reu o yo inicio una, el astro no me dice si quiero grabar o no, lo otro aun no me sale las notificacion si hay tareas pendientes y las ultimas deciciones que se tomaron de la reun anterior, lo otro en organizaicon, la seeccion de respondo debe estar en una seccion de menu de backups lo otro hoeas nen reuon esta quitandole espacion a la configuracion de roanizacione sy proyectos"
- L2: Root cause of S1 and S2: call detection reads LastUsedTimeStart/Stop under HKCU CapabilityAccessManager\ConsentStore\microphone. On this PC (Windows 10.0.26300) Teams is running but its entry last changed on 2026-10-08: recent builds keep that usage in C:\ProgramData\Microsoft\Windows\CapabilityAccessManager (not readable by the user). No call is ever seen, so neither the question nor the recap (which waits for a detected call) ever shows.
- L3: T1 reads the active audio sessions of every enabled microphone (Core Audio through ctypes, no new dependency) and maps each process to its path and Store package, the same ids the registry uses; an open Teams meeting window also counts as a Teams call. Live probe: while Python recorded from the microphone, the sessions returned exactly its process; idle, none. Not yet seen live with a real Teams call.
- L4: T2 the recap appends "Últimas decisiones: A; B; C y N más." (up to three) from the minutes' Decisiones section, also when nothing is pending.
- L5: T3/T4 at 1280x680 the Organizaciones card was 133 px high before (Horas and Respaldo below it); now Respaldo is its own menu entry (Grabar, Biblioteca, Tareas, Organización, Respaldos, Mascota), Organización scrolls below its header and its lists keep 300 px (measured 333 px). Full suite 438 OK.
- L6: Independent verifier (ctypes COM): no blockers. Native review (resilience, reliability) approved and acknowledged on 44f192e..2401f12. Follow-up from its advisory findings: a failing microphone or session is now skipped instead of emptying the whole scan, and a decision's trailing period is dropped in the recap (RED then GREEN). Left as later work: running the scan off the GUI thread, a Windows-only smoke test of the COM calls, and the open-meeting-window signal keeping a call "on" (no end prompt) while a post-call window stays open.

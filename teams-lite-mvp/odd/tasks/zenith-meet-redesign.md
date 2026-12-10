# Zenith Meet commercial redesign

Objective: replace the remaining AstroMeet space/pixel look with the dark-blue "glass" look of the user's references, keeping the Zenith logo, and make Geko the chameleon mascot.
Branch: feat/commercial-redesign from main (6bbf93d). Delivery: one release after all tasks, committed to main when the user asks. Tests: unittest/pytest in the ephemeral uv env (PYTHONPATH=src, QT_QPA_PLATFORM=offscreen).

## Specs

- S1 Palette. Use the references' blue palette, "#010A44 #249FF1 #2F7789 #6D3BFF #FFFFFF": #010A44 for backgrounds, #249FF1 for the accent (selected nav, primary buttons, links, focus), #6D3BFF for the secondary violet, white text. Cards are translucent blue "glass" panels with a light border. Danger red, warning amber and info states keep their meaning.
- S2 Logo. "el logo logo usa el actual de zenith": keep the Zenith symbol (assets/branding) in the sidebar, window and installer.
- S3 Backgrounds. The app background is a deep blue gradient with blue/violet waves, drawn in code (crisp at any size), instead of room_left/room_right/lantern PNGs.
- S4 Page headers. Each section header shows a line icon in a glass tile, the title and the description; no gold "✦ … de Astro" subtitle and no space scene. Grabar and Biblioteca show Geko on the right, as in the references.
- S5 Empty states and library tiles. Line-icon illustrations drawn in code in the accent colors replace the space PNGs (empty_*.png, tile_*.png, tip_bulb.png).
- S6 Sidebar. Selected nav item is a filled accent pill; Geko (laptop + coffee) sits at the bottom of the sidebar; footer "v<version> · Zenith Meet".
- S7 Mascot. "geko se llamara la mascota". Geko, from the three transparent PNGs (waving, laptop + coffee, laptop + waving), replaces Astro, Aster and Brasa. The floating mascot keeps its behavior (bubble, Grabar/Capturar/OCR actions, call questions, drag, double click), showing a Geko pose per state with a small state badge (recording dot, check, warning). Size setting keeps its stored values. Assumption: the pixel character picker and custom pixel characters go away, since they belong to the Astro look.
- S8 Texts. Every visible "Astro" becomes "Geko" ("Geko sugiere …", "Que lo diga Geko", "Mostrar a Geko …"); README tagline "Cada reunión tiene una historia. Geko la recuerda."; no visible "AstroMeet" or space wording remains, except the kept identifiers (astromeet-equipo, AstroMeet\Respaldo, releases repo).
- Non-goals: the "Reunión activa" video-call screen (the app records Teams, it does not run the call), the Configuración profile/Cuenta/Audio/Video/Privacidad mock (features that do not exist).

## Tasks

- T1 [S1, S6] palette, glass cards, nav pill, sidebar footer — delegated (parallel with T3) — done, 5766d09
- T2 [S3, S4, S5] code-drawn background, headers, empty states, tiles (+ S8 header descriptions) — delegated (parallel with T3) — done, 5766d09
- T3 [S7] Geko mascot replaces the pixel sprites — inline — pending
- T4 [S8] texts, README, docs — inline — pending
- T5 full suite, screenshots of each section, release notes — inline — pending

## Log

- L1 (2026-12-09) User: "quiero mejorar la interface porque siguen apareciendo cosas de astromet pero ahora quiero darle un enfoque mas comercial,asi que ahi estan las referencias a las img" (5 mockups: blue glass UI, Geko renders, palette #010A44 #249FF1 #2F7789 #6D3BFF #FFFFFF).
- L2 User: "el logo logo usa el actual de zenith" + three transparent Geko PNGs (waving 1254², laptop+coffee 1536×1024, laptop+waving 1536×1024), trimmed to 640px in assets.
- L3 User: "geko se llamara la mascota".
- L4 Told the user the "Reunión activa" call controls cannot exist (the app does not run the call); a "Grabando" view in that style was offered, not requested.
- L5 T1+T2 (5766d09): RED observed for the accent, header (no Astro/✦, Geko only in Grabar/Biblioteca), blue background/sidebar Geko/footer and missing-Geko tests; GREEN after. Full suite: 509 passed, 2 failed (the known base failures: test_ocr Tesseract without pytesseract, Tasks kanban 'Migrar el CRM'). Room PNGs removed except tip_bulb.png (mascot unit). Pre-existing: Tareas stat chips clip their text at 1400px (same on the base).

# Zenith Meet

![Zenith Meet — Tu asistente inteligente de reuniones](docs/images/zenith-meet-overview.png)

**Convierte tus reuniones en resultados**

*Tu asistente inteligente de reuniones*

> Cada reunión tiene una historia. Geko la recuerda.

**Grabación · Capturas · Transcripción · Minutas · Tareas**

Zenith Meet is a Windows desktop MVP that prioritizes **not losing meeting audio**. It records the default microphone and Windows system output as separate, recoverable WAV segments, stores metadata in SQLite, and optionally transcribes finalized audio with NVIDIA Parakeet TDT 0.6B V3 through ONNX Runtime on CPU.

It does not use Node, Electron, a GPU, or private Microsoft Teams APIs.

Before 0.18.0 it was called AstroMeet. Since 0.18.0 it uses Zenith Consulting's colors and icon. The rename is visible only: installs, data and shared folders keep their names, so updates and colleagues on older versions keep working. These names stay the same:
- `TeamsLite.exe` and the installer's AppId.
- `%LOCALAPPDATA%\TeamsLite`.
- The team's `astromeet-equipo` folder.
- The `AstroMeet\Respaldo` backup folder.
- The `BastianMoyano/AstroMeet` releases.

An update removes the old *AstroMeet* shortcuts.

## What works in this deliverable

- PySide6 desktop UI with visible recording state.
- Separate microphone and default Windows output-loopback capture.
- Native multichannel WASAPI capture with an explicit mono downmix, avoiding SoundCard's documented defective mono-recording path.
- 30-second WAV segments by default, with raw `.pcm.part` recovery after interruption.
- SQLite meetings, streams, segments, timestamps, statuses, and error events.
- Automatic post-recording transcription pipeline with CPU-only ONNX provider selection.
- Transcription progress on the meeting's card in "Grabaciones recientes" ("Transcribiendo 45 %" plus a progress bar), measured by the share of audio already processed.
- Updates: on startup the app asks GitHub for the latest release and, when it is newer, downloads and verifies its installer in the background, then installs it with no windows on **Reiniciar y actualizar** or when Zenith Meet closes, and shows its *Novedades*.
- Timestamped JSON and plain-text transcript export.
- Conservative labels: microphone is `Local`, or the name typed in **Tu nombre en la transcripción**; loopback is `Remote/Unknown`.
- Optional screenshot plus Tesseract OCR name hints.
- Optional Microsoft Teams window sampling across multiple monitors.
- Optional WeVisOne-VL active-tile localization and timestamped visible-name attribution.
- Unit tests that do not require Teams, audio hardware, Tesseract, or model downloads.

## What still requires validation on real Teams PCs

- Concurrent microphone and WASAPI loopback stability on each audio-driver combination.
- Long meetings, sleep/resume, device changes, Bluetooth headsets, and Teams device switching.
- Actual Parakeet model download/layout, memory use, speed, and accuracy on target CPUs.
- Timestamp drift between independent microphone and loopback devices.
- Active-speaker border and name recognition across Teams layouts, display scales, languages, and themes.
- WeVisOne-VL 2B latency and memory use on the target machine's CPU-only runtime.
- Code signing: the installer and executable are unsigned, so Windows SmartScreen warns on first run.

The application does not identify a person from their voice. When enabled, it uses Teams' visible active-speaker border and participant label as time-bounded evidence. Missing, weak, or conflicting visual evidence remains `Remoto/Desconocido`.

## Requirements

- 64-bit Windows 10 or 11.
- 64-bit CPython 3.12 (recommended).
- 32 GB RAM recommended for the full transcription option.
- Microsoft Visual C++ 2019 or later runtime for ONNX Runtime.
- Tesseract OCR only if the optional OCR feature is enabled.
- Approximately 5 GB of model storage plus substantial RAM if WeVisOne-VL 2B is enabled.

Compatibility was checked on 2026-11-12 against PySide6 6.11–6.12, SoundCard 0.4.6, onnx-asr 0.12.0, and ONNX Runtime 1.31.1. `onnx-asr` is a third-party Beta package, so keep these versions pinned until real-device validation is complete.

## Install

If the project is stored under a very long Windows path, create the virtual environment through a temporary drive mapping; Qt contains deeply nested files and Windows may otherwise reject installation:

```powershell
subst T: $PWD.Path
py -3.12 -m venv T:\.venv
T:\.venv\Scripts\Activate.ps1
```

For a normal-length path:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[asr,ocr,dev]"
Copy-Item config.example.json config.json
```

For capture-only operation, omit optional extras:

```powershell
pip install -e ".[dev]"
```

### Prepare Parakeet ONNX files

The UI deliberately avoids downloading a model while recording. Pre-provision the model once, then point `parakeet_model_dir` in `config.json` at that directory:

```powershell
python -c "import onnx_asr; onnx_asr.load_model('nemo-parakeet-tdt-0.6b-v3', 'models/parakeet-v3')"
```

This downloads community ONNX conversion files used by `onnx-asr`; it is not NVIDIA's original `.nemo` runtime. Pin and validate the downloaded revision before production use.

### Optional Tesseract

Install Tesseract separately. With `tesseract_cmd` set to `null`, the app looks for it on `PATH` and then in `Tesseract-OCR\tesseract.exe` under `%ProgramFiles%`, `%ProgramFiles(x86)%` and `%LOCALAPPDATA%\Programs`, where its Windows installer puts it without touching `PATH`. Set `tesseract_cmd` only for another location. Set `ocr_enabled` to `true` to build an attendee list for the meeting minutes:

- Only the visible Teams window (`teams_window_title`) is read, never the whole screen. If Teams is not visible, nothing is captured.
- The window is read when recording starts and every 60 seconds; "Capturar asistentes ahora" reads it on demand.
- Screenshots are deleted right after OCR; only the detected names are kept, in `data/<meeting>/participants.json`.
- Only text that looks like a display name (2–5 capitalized words, no digits or symbols) is kept; Teams UI labels are ignored.
- Copiar and Descargar prepend `Asistentes (detectados por OCR): ...` to the transcript.
- With only the `eng` Tesseract language, accents may be dropped (`Díaz` → `Diaz`). Installing `spa.traineddata` enables `spa+eng` automatically.

`ocr_region` is no longer used.

### Optional active-speaker identification

Install the visual runtime separately because PyTorch and WeVisOne-VL are large:

```powershell
pip install -e ".[vision]"
hf download tencent/WeVisOne-VL-2B --local-dir models/wevisone-vl-2b
```

Set `visual_speaker_enabled` to `true`. `visual_sample_seconds` controls sampling frequency, `teams_window_title` selects the visible Teams window, and `wevisone_model_dir` points to the local model. The model runs outside the audio threads; visual failure never stops audio recording.

Before each recording the app checks that the model folder contains `config.json` and its weights (`model.safetensors`). If the download is incomplete, the recording continues with audio only and the status line explains what is missing. If the model fails to load during a recording, frame sampling stops and the same warning is shown. `wevisone-vl` is pinned to a tested commit in `pyproject.toml`.

### Important moments

While recording, "Marcar momento" (with an optional note) or the global hotkey **Ctrl+Alt+M** marks the current instant, even while Teams has focus; the hotkey plays a short confirmation sound and is registered only during a recording.

- Each moment stores its time in the recording and a JPEG screenshot of the Teams window in `data/<meeting>/moments/` (index in `moments.jsonl`).
- If Teams is minimized or hidden, the moment is still recorded without a screenshot, and the status line says why. Windows does not render minimized windows, so nothing can be captured from them.
- Moments appear in the transcript at their time (double-click opens the screenshot) and are sent to the minutes as text only; screenshots never leave the machine.
- If another application already owns Ctrl+Alt+M, the recording card says so, the button and the mascot's *Capturar reunión* keep working, and Zenith Meet retries the hotkey every 5 seconds until it is free.
- Each recording logs in its events whether the hotkey was ready (`moment_hotkey_ready`), taken by another application (`moment_hotkey_unavailable`) and every press it received (`moment_hotkey_pressed`), so a press that never marked a moment can be explained.
- Teams is captured with `PrintWindow(PW_RENDERFULLCONTENT)`: a plain screen grab of a WebView2/Chromium window returns black, while this works even when other windows cover Teams. All-black captures are discarded.
- With a single monitor while presenting, Teams is often minimized: a moment marked by hand then captures the monitor under the cursor (what participants are seeing). Automatic attendee OCR never captures the whole screen.

### Performance notes

- Transcription skips silence (`skip_silence=True`): only stretches with sound reach Parakeet. Each track is mostly silence while the other side talks; on short test meetings this saved 20–30 % of transcription time. Bursts shorter than 0.75 s are ignored because they made the model invent filler words. Speech longer than one 20-second chunk is cut at its quietest moment in the second half of each chunk, so cuts fall on pauses instead of in the middle of a word.
- Parakeet loads per transcription (~23 s, ~2.2 GB RAM) and is released afterwards, so the idle app stays around 110 MB.
- Never declare a font fallback list in the stylesheet (`font-family: "Cascadia Mono", "Consolas"`): it made Qt load its whole font database, +230 MB of RAM and most of the startup time. `mono_font_family()` picks one installed family instead.
- The recordings list is painted by a delegate instead of one widget per meeting. With 300 meetings, startup went from 7.0 s to 0.6 s together with the font fix below.
- Transcript row heights are computed with font metrics and refreshed once after resizing (2-hour transcript: open 1.8 s → 0.2 s, resize 0.9 s → 0.02 s per step).
- The executable leaves out the optional WeVisOne stack (torch, transformers, scipy, matplotlib, av); see `TeamsLite.spec`.

### Audio devices during a meeting

- Microphone and system audio are recorded independently. If one device disappears (Bluetooth drops, USB unplugged), that stream retries on the current default device while the other keeps recording.
- If the Windows default device changes (for example, headphones plugged in), the stream switches to the new device; otherwise the old loopback would record silence with no error.
- These recovered problems are shown on the status line while recording and stored as meeting events. A stream that never captured anything still marks the meeting as failed.
- Each capture thread initializes COM itself. Before this, only the first recording of an app session captured audio; later ones failed with `CO_E_NOTINITIALIZED` (0x800401F0).

### Meeting minutes (Claude Code or Codex)

"Generar minuta" sends the transcript (plus the OCR attendee list) to a locally installed, signed-in AI CLI and saves the answer as `data/<meeting>/minutes.md`. The AI is told the day of the meeting (*La reunión fue el martes 01/12/2026.*) so it writes task dates as *dd/mm/aaaa*, turning "el viernes" into a real date, and writes *Realizado* for a task already completed during the meeting. The Minuta view renders it, and Copiar/Descargar act on the visible view. Choose the CLI in the selector next to the button; `minutes_cli` in `config.json` (`claude` or `codex`) sets the default.

- The meeting content leaves the machine and is processed by Anthropic (Claude) or OpenAI (Codex). Confirm this is allowed for the meeting.
- The transcript travels only through stdin, never as a command-line argument (the npm `.CMD` shims run through `cmd.exe`).
- Claude runs as `claude -p --tools "" --setting-sources "" --strict-mcp-config --no-session-persistence`: no tools, and none of the user's hooks, plugins or MCP servers. Loading user settings took ~100 s per run and hung when the model requested a tool; without them a run takes ~10–15 s.
- Codex runs as `codex exec --sandbox read-only --skip-git-repo-check --ephemeral -o <file> -`. Read-only still allows reading files, so Claude is the default.
- Both run in an empty temporary folder. A run that exceeds 10 minutes is cancelled and its whole process tree is killed; previous minutes are kept on any failure.

### Chat about the minutes

Ask Claude Code or Codex about what was said or decided, inside the app window; no terminal opens:

- **One meeting**: the **Chat con IA** view in Grabar, next to *Transcripción* and *Minuta*, talks about the selected meeting, with the CLI chosen in the selector next to *Generar minuta*.
- **A project**: in Biblioteca, open a project (or the Cofre de reuniones / Sin proyecto) and press **Conversar con IA**; the chat opens to the right of its meetings, with its own Claude/Codex selector.

Type a question and press Enter or *Enviar*, or use a suggested question: **Tareas por persona**, **Decisiones tomadas** or **Pendientes sin dueño** ask the most common post-meeting questions with one click; the answer appears in the panel while the app stays usable. While the CLI works, the line under the conversation shows the seconds elapsed and what it is doing, for example *Claude está respondiendo… 12 s · Leyendo minutes.md…* or *Buscando en los archivos…*. Claude's answer appears as it is written; Codex shows each message when it is complete. The text shown while answering is provisional: only the final answer is kept in the conversation, saved and exported. Follow-up questions keep the context of the conversation. Each meeting and project keeps its own conversation, saved in `data/.chat-history/<scope>.json` after every answer, outside the folder the AI searches, so earlier answers never become search material: closing Zenith Meet keeps it, and reopening continues the same CLI session with its context, with the CLI it started with. If the CLI no longer has that session, the question is asked once more in a new session and the panel says the AI no longer remembers the earlier answers; the history on screen stays. **Nueva conversación** starts over and forgets the saved one, and deleting a meeting forgets its conversation. A damaged file is ignored, and a saved session id that is not a plain id is never passed to the CLI (a new session starts instead). *Copiar* and *Descargar* in the Chat tab copy or save the conversation. The AI cites transcript lines as `[HH:MM:SS]`; in the **Chat con IA** view of a single meeting, each cited time in an answer is a link that opens *Transcripción* and selects the line it falls in (the last one starting at or before it). In a project conversation the meeting is ambiguous, so times stay plain text; links never open anything else, and *Copiar*/*Descargar* keep the text as written. Meetings with minutes, a transcript or both are included; one with only a transcript can be asked about before its minutes exist.

Before every question, the app rebuilds `data/.chat/<scope>/` with fresh copies of each meeting's `minutes.md` and `transcript.txt` (so minutes generated mid-conversation reach the next answer), an `INDEX.md` (title, date, folder) and the instructions in `CLAUDE.md` and `AGENTS.md`. Each question runs the CLI once in that folder, in the background and without a console window:

- Claude runs as `claude -p` with the read-only tools `Read,Grep,Glob`, without your Claude settings, hooks or MCP servers, and resumes the same session (`--session-id`, then `--resume`). It prints its events as they happen (`--output-format stream-json --verbose --include-partial-messages`); the final answer is the one in its closing `result` event.
- Codex runs as `codex exec --json --sandbox read-only` and `codex exec resume <thread>` with `sandbox_mode=read-only`. Its JSON events report its activity; the final answer is still read from the `-o` file. It keeps your Codex configuration, including its plugins and MCP servers.

**Eliminar reunión** also removes the meeting's copies from every `data/.chat/` folder and its own conversation. Answers already given in a project conversation are not rewritten.

The agent cannot change any file. It starts in the copies, but read tools can still open other paths by absolute name, subject to each CLI's own permission prompts; it is not a filesystem sandbox. As with minutes, meeting content is sent to Anthropic or OpenAI, and questions and meeting text are never passed on the command line. Claude usually answers in seconds, Codex can take up to a minute; a question that takes more than 10 minutes is cancelled.

## Run

```powershell
teams-lite --config config.json
# or
python -m teams_lite --config config.json
```

### Build the Windows executable

Install the build extra after the runtime dependencies, then run the deterministic build script:

```powershell
pip install -e ".[asr,ocr,vision,build]"
.\build_windows.ps1
```

The executable is created at `%LOCALAPPDATA%\TeamsLite-build\dist\TeamsLite\TeamsLite.exe`, outside the project: when the project sits in OneDrive, its sync locks folders, PyInstaller cannot wipe the previous build (WinError 5), and every build would be uploaded. The build writes absolute local paths for `data_dir` and the model folders into the generated `config.json` next to the executable; model weights are not duplicated inside the executable folder. Recordings stay in the project `data` folder because PyInstaller wipes the output folder on every rebuild; the build refuses a `data_dir` inside it. Without `--config`, the executable reads the `config.json` next to `TeamsLite.exe`, regardless of the shortcut's start folder.

### Build the installer

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install -e --id JRSoftware.InnoSetup`), then:

```powershell
.\build_windows.ps1 -Installer
```

This builds the executable and then `dist/installer/TeamsLite-Setup-<version>.exe` from `installer/TeamsLite.iss`. The version comes from `pyproject.toml`. The setup:

- Installs per user, without admin rights, to `%LOCALAPPDATA%\Programs\TeamsLite`, with a Start menu entry and a desktop shortcut (checked by default).
- Downloads the Parakeet model (~2.4 GB, pinned Hugging Face revision, SHA-256 verified) to `%LOCALAPPDATA%\TeamsLite\models\parakeet-v3`. Files already present with the right hash are not downloaded again. Installation needs internet access for this step.
- Writes `config.json` next to `TeamsLite.exe` with absolute paths: meetings in `%LOCALAPPDATA%\TeamsLite\data` and the model folder above. `tesseract_cmd` stays `null`, so the app finds Tesseract even when it is installed later. An existing `config.json` is kept on upgrade.
- Installs Tesseract OCR 5.4 by default (official UB-Mannheim build, downloaded from GitHub and SHA-256 verified; Windows asks for admin rights). The option is hidden when Tesseract is already installed; if the download or the permission fails, installation continues without it.
- Shows an "Instalando componentes" page with each component's status (Pendiente, Comprobando, Descargando with percentage, size and remaining time, Verificando, Instalando, Listo, Ya instalado, Omitido) and a total progress bar. A `/SILENT` or `/VERYSILENT` install hides this page. On a PC without Tesseract it still runs the Tesseract setup, which waits for the Windows admin prompt; for unattended deployments add `/MERGETASKS="!tesseract"` to skip it.
- Shows "Comprobando el modelo..." while it checks an existing model, which takes a few seconds; if the download fails it stays on the last page so you can retry, and a `/VERYSILENT` install records the reason in its `/LOG` file.
- Never ships the build machine's `config.json` (it holds that PC's absolute paths).

Uninstalling removes the program and the Parakeet model it downloaded (other folders in `%LOCALAPPDATA%\TeamsLite\models` stay); recorded meetings in `%LOCALAPPDATA%\TeamsLite\data` are kept. Meeting minutes still need the `claude` or `codex` CLI installed and signed in by each user; the installer does not bundle them.

### Hours in meetings

The **Horas en reuniones** card, below the organizations and projects in Organización (the section scrolls, so it never takes their room), adds up the length of finished meetings (start to end) by organization and project for *Esta semana* (Monday to Sunday), *Este mes* (the default), *Mes anterior* or *Todo*, counting each meeting on the local day it started; meetings in the Cofre count as *Cofre de reuniones* and those without a project as *Sin proyecto*. It refreshes each time Organización opens. **Exportar…** saves it as a CSV for Excel in Spanish (`;` between columns, UTF-8 with BOM) with *Organización, Proyecto, Reuniones, Horas* (decimal, e.g. `1,50`) and *Duración* (`1:30`), plus a total row.

### Backup

The **Respaldos** tab of *Configuración* copies the meetings once a day, without their audio, to `OneDrive - <work>\AstroMeet\Respaldo` (the work OneDrive, else the personal one; **Cambiar carpeta…** picks another). It copies a consistent snapshot of `meetings.sqlite3` and every other file of the data folder that changed (minutes, transcripts, tasks, OCR attendees, screenshots, chat history, `people.json`), skipping audio (`.wav`), `data/.chat/` and `data/.updates/`: a few MB. The first check runs a minute after Zenith Meet opens and then every hour, so it backs up once per day; **Respaldar ahora** runs it at once, and the card shows the last backup. Settings live in `data/backup.json`; *Respaldar cada día (sin el audio)* turns it off. The backup folder can never be inside the data folder, or contain it. Files of meetings deleted later stay in the backup.

A backup folder belongs to one Zenith Meet (`astromeet-backup.json` in it names the install; `backup.json` keeps this install's own settings and is never backed up or restored). Zenith Meet refuses to replace a backup that has meetings when this install has none yet (a new PC: restore first) or when the folder belongs to another install (a second PC: choose another folder). An install without meetings does not run the daily backup.

**Restaurar desde el respaldo…** is only allowed in an Zenith Meet without meetings or organizations, such as a new PC, so it never replaces anything; afterwards the backup folder becomes this install's. A restore that fails midway leaves the database untouched and can be retried. After confirming, it copies the backup into the data folder; restored meetings have no audio (as after *Liberar espacio*: they can be read, searched and exported, not transcribed again), and one backed up while recording comes back as interrupted.

### Team tasks

When colleagues also use Zenith Meet, the **Equipo** tab of *Configuración* lets them see and mark the tasks your minutes give them, with no server: only a shared, synced folder, such as a SharePoint or OneDrive one everybody syncs.

- **Elegir carpeta…** picks the folder; everybody on the team picks the same one. Then tick the organizations whose tasks are shared. The others stay private, and so does the Cofre.
- Each Zenith Meet writes only its own file, `astromeet-equipo/<member id>.json`, in that folder, and reads everybody else's. Nobody ever writes another person's file. A file holds the person's name, the shared tasks (text, owner, date, priority, state, solution, meeting and place) and the changes the person made to colleagues' tasks. Picking the `astromeet-equipo` folder itself, or a folder inside it, counts as picking the shared folder above it, so nobody ends up in a nested copy. A pick one level off also finds the team: when the chosen folder has no colleague's file but the folder above it, or exactly one folder inside it, does, Zenith Meet uses that one instead, and switches a folder already chosen that way at the next sync. With no colleague's file near it, the folder stays as chosen.
- In **Tareas**, a colleague's task whose owner is you shows with *Del equipo · de Bastián · Zenith › CRM*, its organization and project on the owner's PC. It shows under *Todas las organizaciones*, under the new **Del equipo** filter, and under your own organization (and project) of the same name: names match ignoring case, accents and spacing, and *Sin proyecto* shows the ones the owner filed without a project. You can finish it, move it to another column and write its solution. Its owner, priority and description stay with its owner. It has no *Ver minuta*, because the minutes are on the owner's PC.
- The owner's Zenith Meet applies those changes to its own tasks, each change once. If two people change the same task, the latest change wins. Only the person a task names can change it.
- Zenith Meet syncs when Tareas refreshes, so your own changes go out at once. It also watches the team folder: when OneDrive brings a colleague's new or changed file, it syncs about a second and a half later, once the file is fully written. As a fallback, it syncs every 20 seconds while it is open, even when another section is open. How fast a change reaches a colleague still depends on OneDrive uploading and downloading the file. It never refreshes the board while you edit a task or drag a card. Equipo shows the last sync, or its error, and when each colleague's Zenith Meet last wrote its file, so a colleague who stopped syncing stands out.
- The sync is built for OneDrive and SharePoint:
  - A file that is still syncing or damaged is skipped until it is whole. A damaged task is skipped on its own, and a damaged file never stops Zenith Meet from opening.
  - An OneDrive conflict copy (`<id>-PC.json`) counts once: the newest file of that person.
  - A file OneDrive holds while it uploads is retried, and no temporary copy is left in the folder.
  - What each shared task looked like, and since when, is kept in `team.json`, not read back from the folder. A missing or half-synced own file never makes a colleague's change lose.
  - While the folder is away, a change of yours counts from when Zenith Meet saw it (within a minute), not from when the folder came back.
  - In OneDrive, choose «Mantener siempre en este dispositivo» on the folder, so the team's files are always downloaded.
- The latest change is decided by each PC's clock. Keep Windows' time set automatically: a PC whose clock runs late can lose a change made just after a colleague's.
- Names must match: your *Tu nombre en la transcripción* (in Grabar) must be how your colleagues' minutes name you. Names match ignoring case, accents and spacing; **Personas** helps the owner unify spellings. Without a name, nothing comes from the team, and both Equipo and Tareas say why.
- **Dejar de compartir** removes your own file from the folder, so colleagues stop seeing your tasks, and forgets the folder.
- Settings live in `data/team.json`, created when a folder is first chosen. It is part of the backup, so a PC restored from it keeps being the same member of the team.

### Updates

When Zenith Meet opens, it asks `https://api.github.com/repos/BastianMoyano/AstroMeet/releases/latest` for the latest release, in the background and with a 5-second timeout. The request carries no meeting data, only a generic `TeamsLite-update-check` user agent. Offline, rate-limited or unexpected answers show nothing.

If the tag (for example `v0.2.0`) is newer than the running version, a banner says so and, as Orca does, Zenith Meet downloads `TeamsLite-Setup-<version>.exe` by itself into `data/.updates/`, showing the progress:

- **Only a verified installer is used.** It must come from `https://github.com/BastianMoyano/AstroMeet/releases/download/` and its SHA-256 must match the digest GitHub publishes for the asset. A download that does not match is deleted, a file already in the folder is reused only when it matches, and the installer is checked again right before it runs. Without a digest, or when the download fails, the banner falls back to **Descargar actualización**, which opens the installer in the browser.
- **Reiniciar y actualizar** closes Zenith Meet, runs the installer with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /MERGETASKS=!tesseract /RELAUNCH=1` (log in `data/.updates/install.log`) and the installer opens Zenith Meet again. Not while recording or transcribing.
- **Closing Zenith Meet** with an update ready installs it the same way, without reopening the app.
- **Novedades** shows the release notes before updating, and the first launch of the new version shows *Novedades de Zenith Meet <version>* once; then the downloaded installer is removed (if Windows still holds it, on a later start). Reopening Zenith Meet by hand while the silent install is still running keeps that promise for 15 minutes. Release notes are written in Spanish, since the app shows them.

The background install keeps meetings, `config.json`, the model and the earlier choice of desktop shortcut; it never installs Tesseract, which needs an administrator prompt.

To publish an update, raise `version` in `pyproject.toml` and `__version__` in `src/teams_lite/__init__.py` (a test keeps them equal), run `.uild_windows.ps1 -Installer`, and attach `dist/installer/TeamsLite-Setup-<version>.exe` to a GitHub release tagged `v<version>`.

### Using the app

1. Confirm the Windows default input/output devices match the devices Teams uses.
2. Notify participants and obtain any required consent.
3. Start recording before the important conversation begins.
4. Optionally enable active-speaker identification before recording; keep the Teams meeting window visible.
5. Stop recording. WAV finalization completes before CPU transcription starts.

### Organizations, projects and preview

The left menu has four sections: **Grabar**, **Biblioteca**, **Tareas** and **Configuración**. **Configuración** gathers the setup in four tabs: **Organización**, **Equipo**, **Respaldos** and **Mascota**. It opens on the tab you left. Every section and tab uses the same dark-blue glass look. The header shows a line icon in a glass tile, the title and a one-line description; Grabar and Biblioteca also show Geko. The background, its blue and violet light waves, the empty states and the library tiles are drawn in code, so they stay sharp at any size; only Geko is a picture (`src/teams_lite/assets/geko/`). The **Mascota** tab is described under *Mascot (Geko)*:

- **Grabar** has two halves. On the left, **Nueva grabación** (title, **Organización** and **Proyecto**), then **Tu nombre en la transcripción** and, below it, **Grabaciones recientes**, which lists only the meetings of the organization and project chosen for recording; its header names them. With no organization chosen, meetings go to the **Cofre de reuniones**, the default place for unfiled meetings. Under the list, **Renombrar**, **Mover**, **Exportar**, **Liberar espacio** and **Eliminar reunión** act on the selected meeting. Renaming changes only the title; the folder on disk keeps its name. **Liberar espacio** deletes only the meeting's audio (`.wav` segments) after confirming how much it frees; the transcript, minutes, moments and screenshots stay. It refuses a meeting that is recording or has no transcript yet, and afterwards the meeting can no longer be transcribed again or exported with audio. A file Windows keeps in use is left in place and reported, so it can be freed later. Segments are marked before any file is deleted, so a release interrupted halfway never leaves a meeting claiming audio it no longer has, and the next **Liberar espacio** finishes it. On the right, the selected meeting over the full height, with the views *Transcripción*, *Minuta*, *Chat con IA* and **Capturas**. Windows narrower than 1120 px stack the halves. **Ver todas →** opens the Biblioteca.
  - **Your name in the transcript.** **Tu nombre en la transcripción** names whoever records. New transcripts label the microphone's lines with it instead of *Local*, and *Generar minuta* tells the AI that this person recorded. Older transcripts keep *Local*, and the AI is told that label means the same person. The name lives in the data folder (`profile.json`), so each person using Zenith Meet on their own PC keeps their own; blank goes back to *Local*.
- **Capturas** shows every screenshot of the meeting: marked moments in time order (with their note), then the active-speaker frames. Thumbnails load a few at a time, so long meetings stay responsive; double-click one to open it full size. **Copiar todas** puts every capture on the clipboard as files, ready to paste into Teams, Outlook or a folder; **Exportar todas…** saves them in a `.zip`, numbered in gallery order.
- **Biblioteca** browses organizations, then their projects (plus *Sin proyecto*), then their meetings newest first. Each meeting shows a thumbnail: the first marked moment's screenshot, otherwise the first active-speaker frame, otherwise a placeholder. At the top level the Cofre is a chest and each organization a folder; project cards use the newest meeting with a screenshot. Double-click a meeting to open it in Grabar, which also switches *Grabaciones recientes* to its project; right-click to rename, move or export it.
  - **Buscar en transcripciones y minutas…** searches every meeting, wherever it is filed, as you type. A meeting matches when every word appears in its title, transcript or minutes, ignoring case and accents (*reunion* finds *reunión*). Each result shows the meeting, where it is filed and the matching line, up to three lines per meeting, the lines with the most words first; a transcript line shows its time and speaker. Double-click a result to open the meeting in Grabar: a transcript line is selected in *Transcripción*, a minutes line opens *Minuta*. Clearing the box, or clicking the breadcrumb, returns to browsing. The search reads the meeting files directly (no index), and reads a file again only when it changes.
- **Tareas** gathers the tasks of every meeting's minutes: the rows of the *Tareas* table (Tarea, Responsable, Fecha) that "Generar minuta" asks the AI for, read by column name. They sit on a Kanban board with four columns, **Pendientes**, **En progreso**, **Bloqueadas** and **Hechas**, each with its count; every card shows the task, its owner, its date and its meeting, newest meeting first. Move a card with its **⋯** menu (*Mover a …*) or by dragging it to another column; check it to finish it (Hechas), and uncheck it to send it back to the column it was in. The column is saved in the meeting folder (`tasks.json`: `done`, plus `state` for En progreso and Bloqueadas, and `done_on`, the day a task was checked), survives a restart and travels with an exported meeting or a backup. A task keeps its state when the minutes are generated again with the same task and owner (case, accents and bold are ignored). The bar above the board counts the pending (every column but Hechas), overdue and done tasks and the decisions. Filter by organization (or the Cofre) and, within an organization, by project. Clicking a card opens **Detalle de tarea** in a side panel, without leaving Tareas: its column (changeable there too), priority, owner, estimated date, description, **Solución**, meeting and place, and **Ver minuta**, which opens its meeting in Grabar on *Minuta*; × closes it. Double-clicking a card also opens the minutes. Minutes without a *Tareas* table add no tasks.
  - **Owner and solution.** In *Detalle de tarea*, **Responsable** lists the tasks' owners and the people of *Personas…*; pick one or type a new name. **Solución** is where you write how it was solved. **Guardar** keeps both in `tasks.json` (`owner` and `solution`), so they survive new minutes like the column does; edits not saved yet stay while the board changes around them. A blank owner goes back to the one the minutes name (the tooltip says who that is). The new owner is what the card, the owner filter, *Copiar para Teams* and the export show.
  - **Priority and description.** *Detalle de tarea* sets a task's **Prioridad** (Alta, Media or Baja; Media by default) at once, like its column, and every card shows it (*Prioridad alta*). Each column lists Alta first, then Media, then Baja, keeping the usual order within each. **Descripción** holds more detail than the minutes' one line and is kept with **Guardar**, with the owner and the solution. Both are saved in `tasks.json` (`priority`, only for Alta and Baja, and `description`).
  - **Tasks added by hand.** **Añadir tarea** notes something that came up outside a meeting: its text (required), owner (pick one or type a name), date (5 business days ahead by default), priority, description, and its organization and project, which start where the filters point. It shows on the board like any task, with *Agregada a mano* where a meeting would be, follows the same filters, columns, owner, solution and export, and counts for the notices. It has no minutes, so it has no *Ver minuta*; its **⋯** menu has **Eliminar tarea** instead, which asks first. These tasks live in the data folder, in `manual-tasks/` (`added.json` lists them; `tasks.json` keeps their status as a meeting's does), so backups carry them; meeting folders always start with their date, so that folder never names a meeting. To change a task's text or date, delete it and add it again.
  - **Geko dice.** *Detalle de tarea* sums the task up in a few lines worked out on your computer, with no AI call: how soon it is due or how late (*Venció hace 3 días.*, *Vence mañana.*), how much else its owner has pending (*Ana tiene 2 pendientes más, 1 vencida.*) and what else its meeting left (*Su reunión dejó 1 pendiente más.*), plus what is missing: an owner, a note on why a blocked task is stuck, or, once done, how it was solved. Counts cover the current organization and project, whatever the owner filter. **Que lo diga Geko** has Geko say it in its bubble (or the status line, while Geko is hidden).
  - **Hechas shows the recent ones.** Above its cards, Hechas picks which finished tasks to show by the day they were finished: **Últimos 7 días** (the default), **Últimos 30 días** or **Todas**; the column says how many older ones it is hiding (*12 más antiguas ocultas*). Tasks done during the meeting, or before Zenith Meet kept the day, count as finished on their meeting's day. The bar above the board still counts every done task.
  - **Semana.** Next to *Tareas* and *Decisiones*, **Semana** lays the tasks of the current filters out by day, Monday to Friday: one column per day, by due date, with today's column outlined. Tasks due on Saturday or Sunday go on Friday. In the current week, **Atrasadas** comes first with the pending tasks due before that Monday. **‹ Anterior**, **Esta semana** and **Siguiente ›** move between weeks. Pick a person in the owner filter to see their week. The cards work as on the board: click one for *Detalle de tarea*, check it to finish it, or use its **⋯** menu.
  - **Decisions next to the tasks.** **Decisiones** switches the board to the decisions of the same meetings, read from each minutes' *Decisiones* section (bullets, numbered items or a table's first column, without Markdown). They are a record of what was agreed, not to-dos, so they show as cards without a checkbox, each with its context: meeting, day and place (*Organización › Proyecto*). Clicking one opens **Detalle de decisión** in the side panel, with the other decisions of that meeting and **Ver minuta**; double-click opens the minutes. The bar counts both for the current filters (*3 pendientes · 1 vencida · 2 hechas · 5 decisiones*); the owner filter, *Personas…* and *Copiar para Teams* apply to tasks only.
  - **Exportar…** saves the section for the current organization, project and owner as a CSV that Excel in Spanish opens directly (`;` between columns, UTF-8 with BOM): one row per task, done ones included, then one per decision, with *Tipo, Descripción, Responsable, Fecha, Estado, Reunión, Fecha de la reunión, Lugar, Prioridad, Detalle, Solución* (the last three, added later, go last so a sheet built on the others keeps working; *Detalle* is the task's description).
  - **By owner, ready to send.** *Todos los responsables* filters the list by person ("ana" and "Ana" are one person, shown with the first spelling seen). **Copiar para Teams** copies the pending tasks of the current filters as a table, by owner and then by date, with the columns *Tarea*, *Responsable*, *Fecha*, *Prioridad*, *Estado* and *Reunión*:

    | Tarea | Responsable | Fecha | Prioridad | Estado | Reunión |
    | --- | --- | --- | --- | --- | --- |
    | Llamar al cliente | Ana | mar 01/12 (vencida) | Media | Pendiente | Daily CRM |
    | Migrar el CRM | Luis | vie 04/12 | Media | En progreso | Daily CRM |

    Teams pastes it as a table. To make it a Loop table, create one in the chat (*Loop* › *Tabla*) and paste the rows into it; an app outside Teams cannot create Loop components. Apps that cannot paste tables get the same tasks as lines:
    ```
    Tareas pendientes:
    Ana: Llamar al cliente (mar 01/12, vencida)
    Luis: Migrar el CRM (vie 04/12)
    ```
    Estimated dates say *estimada*; done tasks are left out, and the button is off when nothing is pending. To send just one task, select it and use **Copiar para Teams** in *Detalle de tarea*: it copies a one-row table, even when the task is done.
    **Copiar resueltas** copies what Hechas shows (its range: the last 7 days, the last 30 or all), by owner and then by the day each was finished, with its solution:
    ```
    Tareas resueltas (últimos 7 días):
    Luis: Migrar el CRM (lun 07/12). Solución: Migrado con el script.
    ```
  - **Personas.** Minutes often name one person in several ways (*luis*, *Luis P.*). **Personas…** lists every spelling with its number of tasks; select some, give the person's name (suggested from the attendees the OCR saw, else the fullest spelling) and **Unir**. Tareas, the owner filter and *Copiar para Teams* then show that name; **Separar** undoes it. People are kept in `data/people.json`; each task's done state stays keyed by what the minutes said, so merging never changes which tasks are done. *Generar minuta* also tells the AI these names (*Personas conocidas: …*), so new minutes use them in *Responsable*.
  - **Due dates and overdue tasks.** The *Fecha* column shows when each task is due, as *vie 04/12*. It is read from what the minutes say, counted from the day of the meeting: a date (*2026-12-15*, *15/12*, *15 de diciembre*; a day and month earlier than the meeting means next year), *hoy*, *mañana*, *pasado mañana*, or a weekday (*viernes* is the next Friday after the meeting). A task without a date it can read (*No indicado*, *próxima semana*) is due **5 business days** (Monday to Friday; holidays are not known) after its meeting, as follow-ups usually are, and shows *(estimada)*; the tooltip says what the minutes wrote. A task whose *Fecha* says *Realizado* (or *Hecho*, *Completado*, *Terminado*) was done during the meeting: it starts checked and shows *Hecha en la reunión*; unchecking it keeps it pending (saved as `reopened` in `tasks.json`). A task not done whose date has passed shows *Vencida* in red, and the title counts them (*3 pendientes · 2 vencidas*). A few seconds after Zenith Meet opens, and again each morning from 8:00 if it stayed open overnight, the status line says what is due today and what is overdue, for every task whoever it belongs to, then whose they are (by their current owner, most first, up to three, then *y 2 personas más*): *Hoy vencen 2 tareas y hay 1 vencida. Ana tiene 1 para hoy; Bea, 1 vencida; Luis, 1 para hoy. Están en Tareas.*, *Hoy vence 1 tarea. Bea tiene 1 para hoy.* or *Tienes 2 tareas vencidas. Luis tiene 2 vencidas.*. Geko says it in one line, like its other notices: *2 tareas para hoy · 1 vencida*, *1 tarea para hoy* or *2 tareas vencidas*. Nothing is said when nothing is due or overdue.
- **Organización** (a tab of *Configuración*) creates, renames and deletes organizations and projects. A stats bar shows how many organizations, projects and filed meetings there are and how many meetings wait in the Cofre. Each row shows its meeting count, the project column is titled with the selected organization, and empty lists say what to do next. Names are unique, ignoring case (projects within their organization). Deleting an organization sends its meetings to the Cofre; deleting a project keeps its meetings in the organization without a project. Meetings are never deleted from here.
  - **Secciones de la minuta.** Below the lists, the selected organization gets its own minutes sections, one per line, in order: *Objetivo*, *Riesgos: riesgos y su mitigación*, *Próxima reunión*… Text after «:» tells the AI what that section should hold. **Guardar secciones** keeps them and shows what was kept: blank lines and list marks go, a repeated title keeps the first, and *Decisiones* and *Tareas* are always added, because the Tareas section reads them. *Generar minuta* for a meeting of that organization asks for those sections instead of the usual ones. Meetings in the Cofre, and organizations without a list, use the usual sections; **Usar las de siempre** goes back to them. The lists live in the data folder (`minutes-templates.json`, by organization id), so backups carry them.

Filing is metadata only: a moved meeting keeps its folder under `data/`. Databases from earlier versions gain the new columns on first launch, and their meetings appear in the Cofre.

### Mascot (Geko)

**Geko**, a small pixel-art chameleon, floats over the other windows, Teams included, so recording does not need Zenith Meet in front. It only shows what really happens:

- **Listo para comenzar** while idle, **Grabando reunión** during a recording (with a timer), **Deteniendo** until the audio is stored, **Procesando grabación** with the transcription percentage, **¡Reunión guardada!** when the audio or the transcript is saved, **Captura realizada** (or the OCR result) after a capture, and a worried face with the error text when something fails. Short messages appear in a pixel-art bubble.
- **Click Geko** to unfold its actions around it, without moving it: **Grabar** on the left starts recording at once, without asking for a title, organization or project, and becomes **Detener** while recording; **Capturar** on the right marks a moment with a screenshot, like Ctrl+Alt+M; **OCR** below reads the attendees. Capturar and OCR work while recording. The buttons fold back after an action or a few seconds.
- **When a call starts**, Geko asks *Parece que estás en una llamada de Teams. ¿Quieres grabar?* and unfolds its actions, so **Grabar** is one click away; ignoring it for 30 seconds means no. It notices a call when a call app (Teams, Zoom, Webex, Slack, Discord, or Chrome, Edge, Firefox, Brave or Opera for web meetings such as Google Meet) has been using the microphone for about six seconds, read from the microphone usage Windows keeps (Settings › Privacy › Microphone) and from the audio sessions of every enabled microphone, checked every three seconds. Recent Windows 11 builds stopped updating that usage where an app can read it, so the audio sessions are what notice the call there; an open Teams meeting window (titled *<subject> | Microsoft Teams*) also counts as a Teams call. It asks once per call, never while recording, and not again in a call it already asked about or that you recorded; a short microphone use such as a device test never asks. With Geko hidden, a small window on top asks instead, with **Grabar** and **Ahora no**. **Grabar** then asks *¿Dónde grabo la reunión?*: the Cofre, an organization or one of its projects, with the place the meeting most likely belongs to already chosen (see the recap below), so a right guess is one more click; otherwise Geko's default place is chosen. A place chosen there, the Cofre included, is never changed by the meeting's title. Geko's **Grabar** outside that question still records at once in Geko's default place. Turn it off with *Preguntar si quiero grabar cuando empieza una llamada* in the Mascota section.
- **The meeting names itself from Teams.** When a recording starts with the app's title (*Reunión de Teams* in Grabar, or Geko's default title), Zenith Meet reads the open Teams meeting window, whose title is *<subject> | Microsoft Teams*, and renames the recording to that subject, at start or as soon as the meeting window opens (checked every three seconds). The main Teams window (*Chat | Ana | Microsoft Teams*) and the sharing toolbar are not meetings. It happens once per recording, never replaces a title you wrote or changed, and only reads window titles, not the calendar. The suffix follows `teams_window_title`.
- **A follow-up files itself.** A recording left in the Cofre whose real title (typed, or taken from the Teams window) matches an earlier meeting filed in an organization moves there, to the same project, as soon as it has that title: *Archivada en Zenith › CRM, como la Daily Zenith anterior.* The newest filed meeting with that title decides (earlier ones still in the Cofre do not count). A place you chose by hand is never changed, and the placeholder titles (*Reunión de Teams*, Geko's default) never match. Only the meeting's placement changes; its folder stays where it is.
- **A recap of the meeting's project.** When a call is on, Zenith Meet works out which project the open Teams meeting belongs to: the place of the newest earlier meeting with the same title filed somewhere, or else an organization or project named in the title, as whole words ignoring case and accents (*Seguimiento - Calidad de Agua Pisciculturas Cermaq* is Cermaq › Calidad de Agua Pisciculturas; a project named along with its organization wins, and two places that fit equally well are no guess). Then it says what that place has pending and its latest decisions: *En Cermaq › Calidad de Agua Pisciculturas hay 24 tareas pendientes, 2 vencidas. Últimas decisiones: A; B; C y 26 más.* (or *no hay tareas pendientes*). For an organization without a project, it counts all of its projects. With no place found, it says what the most recent meeting with the same title (ignoring case, accents and spacing) left pending, as before: *La última Daily Zenith dejó 3 tareas pendientes, 1 vencida.* (or *no dejó tareas pendientes*, or *todavía no tiene minuta*). It names up to three decisions from the minutes' *Decisiones* section, newest meeting first; the rest are in Tareas › Decisiones. It goes before *¿Quieres grabar?* in the same bubble when that question is asked; otherwise Geko and the status line say it alone, for example when you were already recording. Once per call; the recording in progress never counts as the earlier meeting. Turn it off with *Repasar los pendientes del proyecto cuando empieza una llamada* in the Mascota section.
- **When the recorded call ends**, Geko asks *Parece que terminó la llamada de Teams. ¿Termino la grabación?* with **Detener** one click away. It asks once, when the call app that was in a call during the recording has let go of the microphone for about six seconds, so switching headsets does not count; a recording with no call in it (an in-person meeting) never asks. With Geko hidden, a small window asks instead, with **Terminar** and **Seguir grabando**. Turn it off with *Preguntar si termino la grabación cuando se corta la llamada* in the Mascota section.
- **Double-click Geko** to open Zenith Meet. **Drag it** anywhere; it walks while moved and remembers where it was left. It never takes the keyboard from Teams. Closing Zenith Meet closes it.
- Geko only mirrors events: if drawing it ever fails, recording carries on untouched. Its timers stop while it is hidden or still.

Geko's settings live in the **Mascota** tab of *Configuración* only. It sets what Geko records with (the meeting title, default *Reunión rápida*; the organization and project, none means the Cofre de reuniones) and how it looks: shown or hidden, sound on or off, animations on or off (off shows a still frame), whether to ask about recording when a call starts (on by default), size (*Pequeña* to *Muy grande*, ×2 to ×5, always pixel-sharp), the character (only when you added characters of your own; its *¿Cómo funciona?* card previews the chosen character's pixel art before it floats over Teams), and a button to put it back in its starting corner. Changes apply at once and are stored in `data/mascot.json`. If the default organization is deleted, the default becomes the Cofre; if only the default project is gone, a quick recording stays in the organization without a project and the status says so.

Zenith Meet ships **Geko**, a pixel-art chameleon with eight animated states (`src/teams_lite/assets/mascots/geko/`); a code-drawn placeholder covers any missing state. Settings saved with a character that earlier versions shipped load as Geko. Your own spritesheets in `data/mascots/<character>/` replace Geko state by state (`data/mascots/geko/`) or add a character of your own, which then appears in *Personaje*: see [docs/geko-sprites.md](docs/geko-sprites.md) for the folder layout, the eight states, the PNG rules and a ready-to-use prompt.

### Sharing meetings (export and import)

**Exportar** under *Grabaciones recientes* (or right-click › **Exportar…** in Biblioteca) saves the meeting as a `.zip` package. It holds the transcript, minutes, marked moments with their screenshots, attendees and the first active-speaker frame. **Incluir audio** is off by default; turn it on when the receiver should be able to transcribe again (a one-hour meeting adds several hundred MB).

**Importar…** in Biblioteca adds a package as a new meeting. The destination starts on the organization or project being browsed. At the top level it starts on the organization and project with the same names as the sender's, ignoring case, or on the Cofre when there is no match. The meeting keeps its original title, date and status, and importing the same package twice creates two meetings. Packages are checked before anything is written: a damaged package, one from a newer Zenith Meet, or one with paths that leave the meeting folder is rejected and changes nothing.

Meeting data is stored under `data/<meeting-id>/`; metadata is in `data/meetings.sqlite3`. New meetings use a readable, unique folder name: local start date, hour and minute, then the title (for example `data/2026-11-13 07-44 Daily ventas/`). Characters Windows does not allow in names become `_`, the title is cut to 40 characters, and a second meeting with the same minute and title gets ` (2)`. Meetings recorded before this change keep their original folder.

## Recovery model

Each capture stream writes raw 16-bit PCM to a `.pcm.part` file. On segment rotation or stop, a separate finalizer writes a WAV header, flushes the file, atomically replaces the final path, and then marks the SQLite row finalized. On the next launch, rows left in `writing` state are recovered when possible and meetings left in `recording` state become `interrupted`.

This minimizes loss, but it is not a hard real-time or forensic recorder. Abrupt power loss may still lose the operating system's unwritten disk cache.

## Tests

```powershell
python -m pytest
# stdlib-only runner if pytest is not installed
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

The tests cover SQLite persistence/recovery, segmented audio with fake devices, configuration, OCR text filtering, transcription chunking/exports with a fake recognizer, and conservative speaker labels.

## Project structure

```text
src/teams_lite/
  app.py            PySide6 UI and background orchestration
  audio.py          microphone/loopback capture and segment rotation
  storage.py        SQLite schema, organizations/projects and interrupted-segment recovery
  library_ui.py     organization/project picker, Biblioteca and Organización pages
  search.py         Biblioteca search over meeting titles, transcripts and minutes
  tasks.py          task table of the minutes, due dates and done state (tasks.json)
  tasks_ui.py       Tareas section: Kanban board, decision cards, detail panel
  followup.py       earlier meetings with the same title, and the place a meeting's title names
  people.py         people and the spellings of their names (people.json)
  people_ui.py      Personas window in Tareas
  backup.py         daily backup without audio and restore (backup.json)
  backup_ui.py      Respaldo card of the Respaldos section
  team.py           team tasks through a shared folder: publish, read, apply colleagues' changes (team.json)
  team_ui.py        Equipo card of Configuración
  decisions.py      decisions of the minutes and the Tareas export (CSV)
  hours.py          meeting hours by organization and project, CSV export
  hours_ui.py       Horas en reuniones card in Organización
  room.py           section headers, drawn background and side rail, drawn empty states
  chat.py           chat workspace and multi-turn Claude/Codex sessions
  chat_ui.py        chat panel shown in Grabar and Biblioteca
  call_detection.py notices a call app using the microphone, to ask whether to record
  mascot.py         mascot defaults (data/mascot.json) and where a quick recording is filed
  mascot_ui.py      Geko on screen (sprite, bubble, menu) and the Mascota section with its preview
  astro.py          Geko's state machine, driven by real recording events
  astro_sprites.py  Geko's and the user's spritesheets, and the pixel-art placeholder
  previews.py       picks the screenshot that represents a meeting
  sharing.py        meeting export/import packages (.zip)
  transcription.py  CPU ONNX transcription and timestamped exports
  speakers.py       conservative source labels/manual mapping
  ocr.py            optional screenshot OCR hints
  window_capture.py multi-monitor Teams window sampling
  wevisone.py        optional active-tile and visible-name detector
  visual_speakers.py timestamped evidence persistence and transcript matching
  config.py         validated JSON settings
tests/               hardware-independent unit tests
odd/tasks/           implementation logbook and acceptance specs
```

## Important limitations

- System loopback captures the selected Windows render endpoint, not Teams by process name.
- Native device channels are averaged to one mono archival track; this is intentionally not spatial audio.
- Independent devices can drift. Timestamps are useful alignment hints, not sample-accurate synchronization.
- Current transcript times are audio-chunk boundaries, not word-level timestamps.
- Silence detection is an energy gate, not a neural VAD: loud background noise counts as sound, and speech with no pause for 10–20 s is still cut where it is quietest, which may be mid-word.
- Remote audio remains physically mixed. Visual attribution labels a 20-second ASR chunk only when one name has dominant overlapping evidence.
- Construct only one `Storage` instance per data directory while recording; startup recovery is intentionally eager.
- `Recorder.stop()` waits for device reads and segment finalization. A faulty driver may delay shutdown.
- Recording laws and company policies vary. The operator is responsible for notice and consent.

## Compatibility evidence

- [Microsoft WASAPI loopback recording](https://learn.microsoft.com/en-us/windows/win32/coreaudio/loopback-recording)
- [SoundCard documentation](https://soundcard.readthedocs.io/en/latest/)
- [onnx-asr usage and local model loading](https://github.com/istupakov/onnx-asr/blob/main/docs/usage.md)
- [onnx-asr package metadata](https://pypi.org/project/onnx-asr/)
- [ONNX Runtime installation requirements](https://onnxruntime.ai/docs/install/)
- [PySide6 package metadata](https://pypi.org/project/PySide6/)
- [NVIDIA Parakeet model documentation](https://docs.nvidia.com/nemo/speech/nightly/asr/asr_checkpoints.html)
- [Tesseract documentation](https://tesseract-ocr.github.io/tessdoc/)


# Zenith Meet

![Zenith Meet — Tu asistente inteligente de reuniones](teams-lite-mvp/docs/images/zenith-meet-overview.png)

**Convierte tus reuniones en resultados**

*Tu asistente inteligente de reuniones*

> Cada reunión tiene una historia. Geko la recuerda.

**Grabación · Capturas · Transcripción · Minutas · Tareas**

Zenith Meet is a Windows desktop app that records your meetings (Microsoft Teams or any other call) and turns them into minutes, decisions and tasks you can follow up. Its first priority is **never losing the audio**.

## What it does

| | |
| --- | --- |
| **Graba** | Records your microphone and the Windows system output as separate, recoverable audio segments, so an interrupted session can still be recovered. During the call, **Capturar** marks a moment and saves a screenshot of the Teams window. |
| **Transcribe** | Transcribes the finished recording locally on the CPU, with timestamps, without sending audio to the cloud. It can use the visible Teams participant names to tell who was speaking. |
| **Genera minutas** | Drafts the minutes (objective, attendees, topics, decisions, tasks and open items) from the transcript and the marked moments, with a locally installed Claude Code or Codex CLI. |
| **Gestiona tareas** | Collects every meeting's tasks on one board (pending, in progress, blocked, done), with owners and due dates, and reminds you each morning of what is due. |
| **Colabora** | Shares the tasks each colleague owns through a synced OneDrive or SharePoint folder, with no server. |

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="teams-lite-mvp/docs/images/architecture-dark.png">
  <img alt="Zenith Meet architecture: from a Teams call to minutes and tasks" src="teams-lite-mvp/docs/images/architecture.png">
</picture>

The blue line is the main path, from the call to the tasks. Grey lines are internal steps, and dashed lines are downloads and updates. The diagram's source is [`architecture.html`](teams-lite-mvp/docs/images/architecture.html), made with stack-diagram.

1. **Record.** During a Teams call, the **Recorder** captures your microphone and what the PC plays (the other people) through Windows audio (WASAPI). It writes 30-second WAV files, so a crash or power cut loses at most a few seconds.
2. **Capture.** **Capturar** takes a screenshot of the Teams meeting window and saves the moment's time. The optional OCR (Tesseract) reads the participant names visible in Teams, to tell who was speaking.
3. **Transcribe.** When the recording ends, **Parakeet TDT** turns the audio into text with timestamps. It runs on the CPU through ONNX Runtime; the model is downloaded once from Hugging Face, and the audio never leaves the PC.
4. **Save.** Meetings, audio segments, transcripts and captures are stored in a local **SQLite** database and in folders on the PC.
5. **Write the minutes.** The transcript text and the marked moments go to the AI CLI installed on the same PC, **Claude Code** or **Codex CLI**, which drafts the **Minutes**: objective, attendees, topics, decisions, tasks and open items.
6. **Follow up.** The tasks from every meeting's minutes land on the **Tasks board** (pending, in progress, blocked, done), with owners and due dates. Each morning **Geko** says what is due today and what is overdue.
7. **Share.** With a synced **OneDrive** or SharePoint folder, each colleague's Zenith Meet writes its own file there and reads the others', so everybody sees and updates the tasks they own. There is no server.
8. **Update.** The **Updater** checks **GitHub Releases**, downloads the new installer in the background, verifies it, and installs it when you choose **Reiniciar y actualizar** or close the app.

## Geko

Geko, the mascot, floats on screen and shows what the app is doing: recording, capturing, processing, done, or something went wrong. A click on Geko opens **Grabar**, **Capturar** and **OCR**; when a call starts, Geko asks whether to record it.

## Privacy

Recording and transcription run on your machine, with no GPU, no Node or Electron, and no private Microsoft Teams APIs. Only the minutes step sends the transcript text, never the audio or screenshots, to the AI CLI you choose.

## Get started

- **Download:** the installer for each version is on the [Releases](https://github.com/BastianMoyano/AstroMeet/releases) page. Once installed, Zenith Meet updates itself.
- **Develop:** the source, requirements, installation and tests are documented in [`teams-lite-mvp/README.md`](teams-lite-mvp/README.md).

Before 0.18.0 the app was called AstroMeet. Internal names such as `TeamsLite.exe`, the installer file and the releases repository keep the old names so updates keep working.

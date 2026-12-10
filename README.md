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

## Geko

Geko, the mascot, floats on screen and shows what the app is doing: recording, capturing, processing, done, or something went wrong. A click on Geko opens **Grabar**, **Capturar** and **OCR**; when a call starts, Geko asks whether to record it.

## Privacy

Recording and transcription run on your machine, with no GPU, no Node or Electron, and no private Microsoft Teams APIs. Only the minutes step sends the transcript text, never the audio or screenshots, to the AI CLI you choose.

## Get started

- **Download:** the installer for each version is on the [Releases](https://github.com/BastianMoyano/AstroMeet/releases) page. Once installed, Zenith Meet updates itself.
- **Develop:** the source, requirements, installation and tests are documented in [`teams-lite-mvp/README.md`](teams-lite-mvp/README.md).

Before 0.18.0 the app was called AstroMeet. Internal names such as `TeamsLite.exe`, the installer file and the releases repository keep the old names so updates keep working.

# Mascot spritesheets

Zenith Meet ships one character, **Geko**, a pixel-art chameleon (`src/teams_lite/assets/mascots/geko/`).
Your own drawings replace Geko state by state, or add a new character, without touching code. A state
with no drawing anywhere uses a simple code-drawn placeholder.

## Where the files go

```text
data/mascots/
  geko/             your own Geko drawings: each file replaces that state of the shipped Geko
    geko_recording.png
  nube/             a character of your own (letters, digits, "_" or "-")
    nube_idle.png   (or idle.png)
    ...
```

*Mascota › Abrir carpeta de personajes* opens `data/mascots/`. A character of your own appears in
*Personaje* (next to Geko) as soon as its folder holds a PNG; with Geko alone the picker is hidden.
A state without a file, or with a file that breaks the rules below, falls back to the shipped Geko
(in `geko/`) or to the placeholder (in a character of your own), and the Mascota section says which
file could not be used. Files named
`astro_<state>.png`, from earlier versions, are still read.

If the folder of the chosen character is removed, the mascot goes back to Geko.

## The eight states

| File | State | When it shows | Loop |
|------|-------|---------------|------|
| `<name>_idle.png` | IDLE | Nothing is recording: breathes, blinks now and then. | yes |
| `<name>_moving.png` | MOVING | While the mascot is dragged. | yes |
| `<name>_recording.png` | RECORDING | During the whole recording: focused face, red indicator. | yes |
| `<name>_stopping.png` | STOPPING | From "Detener" until the audio is stored. | yes |
| `<name>_capturing.png` | CAPTURING | About 2 s after a screenshot or an OCR read succeeded (camera flash). | yes |
| `<name>_processing.png` | PROCESSING | While the recording is transcribed. | yes |
| `<name>_success.png` | SUCCESS | About 3.5 s after the meeting is stored or transcribed. | yes |
| `<name>_error.png` | ERROR | About 6 s after something failed (worried face, warning sign). | yes |

## Rules for each PNG

- **One horizontal strip** of frames: frame 1, frame 2, … left to right, no gaps.
- **Square frames**: the image height is the frame size and the width must be a whole multiple of it
  (Geko uses 8 frames of 64 px = 512 × 64).
- **Transparent background** (PNG with alpha).
- **Same frame size, scale and position** of the character in every file and every frame, so the
  character does not jump when the state changes. 32, 48 or 64 px frames work well.
- Any number of frames; every state loops. Playback speed: idle 4 fps, error 4, recording 5,
  stopping, processing and success 6, moving and capturing 8.
- Draw at the final pixel size: Zenith Meet scales by whole numbers with no smoothing
  (Pequeña ×2, Mediana ×3, Grande ×4, Muy grande ×5), so pixels stay sharp.

## Prompt: Geko

> Pixel-art spritesheet, classic 16-bit game style, transparent background. Character: **Geko**, a
> small friendly chameleon, chibi proportions, bright green body with a lighter belly, a curled tail,
> big round expressive eyes, a laptop and a coffee mug as props. Same character, scale, palette and
> position in every frame. One horizontal strip of 8 square frames of 64×64 px, no gaps, for the
> animation **{STATE}**: {DESCRIPTION}. Loopable. No text, no background, no UI.

Replace `{STATE}` and `{DESCRIPTION}`:

| State | Description |
|-------|-------------|
| idle | sits by the laptop, breathes gently, blinks once, tail sways slightly, calm smile |
| moving | walks sideways, tail swinging, eyes looking around |
| recording | focused face typing on the laptop, a pulsing red record dot next to it |
| stopping | presses a red stop button, the red dot fades out, closes the eyes briefly |
| capturing | holds up a small camera, one bright flash frame |
| processing | looks at the laptop screen, three dots cycling above |
| success | big smile, waves a hand, a green check appears |
| error | worried face, color dims slightly, a yellow warning sign blinking |

Save a character of your own the same way, in `data/mascots/<name>/`.

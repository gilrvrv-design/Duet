# Basic Pitch as a listener (trial)

Whether [Basic Pitch](https://github.com/spotify/basic-pitch), Spotify's note model, can hear
the pianist in place of the [present listeners](../internals.md#hearing-the-pianist) and
learning the keyboard, for an electronic piano with the page's virtual bottles. It is tried
on simulated sound only; no practice uses it yet.

## How it works

The model (`src/duet/listener/basic_pitch_model/`, unchanged, Apache 2.0) runs behind
`BasicPitchListener` (`duet.listener.basic_pitch`), which adds what the model does not know:

- **When each bottle sounds.** The Hub knows when each is struck, but the page plays it
  later: by 150 ms on purpose in play and follow modes (`PLAYOUT_MS`), then by the network
  and the speaker. The present listeners allow 50 to 80 ms. `BottleDelay` learns the delay
  from the first three strikes or more that agree; until then, a note at a bottle's pitch
  up to 0.6 s after its strike is taken for the bottle.
- **The model's own mistakes.** An overtone of a note that starts with it, or a note still
  ringing, counts as a press only if the model is very sure of it.

## Result (2026-12-23)

`python tools/pitch_benchmark.py` (about 1.5 minutes): recordings of a grand piano out of a
simulated small speaker, and the page's own bottles, heard 220 to 250 ms after the time told.

| | Present | Basic Pitch |
|---|---|---|
| Twelve songs with bottles: notes found | 125/150 | **148/150** |
| ... and notes named that were not played | 69 | **3** |
| The same without bottles: notes found | 143/150 | **149/150** |
| ... and notes named that were not played | **0** | 6 |
| Wait: thin low keys, not learned | 0/12 | **12/12** |
| Wait: chords as a bottle sounds | 18/28 | **26/28** |
| Wait: a key as a bottle sounds | **52/52** | 47/52 |
| Wait: a wrong key (a semitone or an octave off) accepted | **0/62** | 2/62 |
| Delay after a press | 0.19 s | 0.15 s |
| One core of the test machine | about 2% | 55 to 72% |

The limits were set on four of the songs; on the other eight it found 68 of 69 notes with
bottles, and named none that was not played.

- **A key pressed just as its own bottle sounds is missed**, all 8 of 8.
- **It needs a bigger server** than the live site's shared core, to run as the sound arrives.
- Cutting the bottles' frequencies out of the sound first was tried: it lost more piano
  notes than it saved.

Not tried: a real keyboard through the piano board's microphone, a noisy room, speech.

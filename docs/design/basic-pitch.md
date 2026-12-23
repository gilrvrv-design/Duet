# Basic Pitch as a listener (trial)

Whether [Basic Pitch](https://github.com/spotify/basic-pitch), Spotify's note model, can hear
the pianist in place of the [present listeners](../internals.md#hearing-the-pianist) and
learning the keyboard, for an electronic piano with the page's virtual bottles. So far it
has heard simulated sound only.

## Trying it

With the optional extra `pitch` installed (`make install` has it; the site's image does not),
the Play page offers **Basic Pitch (trial)** for a piano heard by a board's microphone. The
API takes it as `hearing: "basic-pitch"`, the CLI as `--hearing basic-pitch`, and
`DUET_HEARING=basic-pitch` makes it the server's own way. It is off otherwise.

## How it works

The model (`src/duet/listener/basic_pitch_model/`, unchanged, Apache 2.0) runs in a thread
of its own (`BasicPitchKeys`) behind `BasicPitchListener` (`duet.listener.basic_pitch`),
which adds what the model does not know:

- **When each bottle sounds.** The page plays a bottle later than its strike: by 150 ms on
  purpose in play and follow modes (`PLAYOUT_MS`), then by the network and the speaker. The
  present listeners allow 50 to 80 ms. `BottleDelay` learns the delay from the first three
  strikes or more that agree; until then, a note at a bottle's pitch up to 0.6 s after its
  strike is taken for the bottle.
- **What each bottle sounds like.** The tone expected of the bottle is compared with what is
  heard: overtones left over are a key's, pressed with it (`BottleTone`). The page's bottles
  are known to have none of a key's; a real bottle's are learned as the least heard at its
  strikes.
- **The model's own mistakes.** An overtone of a note that starts with it, or a note still
  ringing, counts as a press only if the model is very sure of it.

## Result (2026-12-23)

`python tools/pitch_benchmark.py` (about 1.5 minutes): recordings of a grand piano out of a
simulated small speaker, and the page's own bottles, heard 220 to 250 ms after the time told.

| | Present | Basic Pitch |
|---|---|---|
| Twelve songs with bottles: notes found | 120/150 | **149/150** |
| ... and notes named that were not played | 71 | **4** |
| The same without bottles: notes found | 140/150 | **149/150** |
| ... and notes named that were not played | **0** | 6 |
| Wait: a bottle alone taken for its key | 8/8 | **0/8** |
| Wait: a key pressed as its own bottle sounds | 24/24, as the bottle alone is | **24/24** |
| Wait: thin low keys, not learned | 0/12 | **12/12** |
| Wait: chords as a bottle sounds | 21/28 | **26/28** |
| Wait: a wrong key (a semitone or an octave off) accepted | **0/62** | 2/62 |
| Delay after a press | 0.18 s | 0.14 s |
| One core of the test machine | about 2% | about 55 to 75% |

The limits were set on four of the songs; on the other eight it found 69 of 69 notes with
bottles, and named one that was not played.

- **It needs a bigger server** than the live site's shared core. Behind, it looks less
  often, so it answers later.
- Cutting the bottles' frequencies out of the sound first was tried: it lost more piano
  notes than it saved.

Not tried: a real keyboard through the piano board's microphone, a noisy room, speech, real
bottles.

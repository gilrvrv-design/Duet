# Basic Pitch as a listener (trial)

Whether [Basic Pitch](https://github.com/spotify/basic-pitch), Spotify's note model, can hear
the pianist in place of the [present listeners](../internals.md#hearing-the-pianist) and
learning the keyboard. Step 1, on synthesized scenes, is done; no practice uses it yet.

## How it is tried

The model (`src/duet/listener/basic_pitch_model/`, unchanged, Apache 2.0) runs behind
`BasicPitchListener` (`duet.listener.basic_pitch`), which takes the sound as it arrives and
leaves out the bottles by their strike times. `python tools/pitch_benchmark.py` (about a
minute) plays the same sound to it and to the present listeners: the Play page's
recorded grand piano, a synthesized one and a small speaker's thin low keys, with the
simulated rig's bottles.

## Result (2026-12-23)

| | Present | Basic Pitch |
|---|---|---|
| Wait: each key alone, grand piano | 37/37 | 37/37 |
| Wait: thin low keys, not learned | 0/12 | **12/12** |
| Wait: thin low keys, learned | 12/12 | needs no learning |
| Wait: chords | 6/7 | **7/7** |
| Wait: chords with a bottle struck | 5/28 | **27/28** |
| Wait: a wrong key (a semitone or an octave off) accepted | **0/62** | 4/62 |
| Play, follow: four songs, piano alone: notes found | 126/163 | **163/163** |
| ... and notes named that were not played | **0** | 44 |
| Play, follow: the same with bottles: notes found | 113/163 | **161/163** |
| ... and notes named that were not played | **6** | 136 |
| Delay after a press | 0.19 s | 0.15 s |
| One core of the test machine | about 2% | about 65% |

- **Wait mode suits it**: it hears thin keys and chords without learning.
- **Naming any note does not, yet**: it adds notes nobody played.
- **It needs a bigger server** than the live site's shared core, to run as the sound arrives.
- It does not replace the strike times: told 100 ms wrong, both take every bottle for a key.

Not tried: a real keyboard through the piano board's microphone, a noisy room, speech.

## Next

1. Record the real keyboard through the board, with and without bottles, and run the
   benchmark on it.
2. If wait mode's result holds, use it there only, and run it only after a rise in the
   sound, to save the processor.

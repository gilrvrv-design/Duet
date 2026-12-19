# Arranging a MIDI file for the duet

Status: step 1 built in part (2026-12-03), as a choice on MIDI import (`split=line`,
`songwriter/arrange_midi.py`): the melody line (a skyline that hides notes under a held
one and notes an octave below its register, where the tune rests), one transposition for
the song, and a new piano part from the chords (level 1 unless another is asked for),
then repair. It is also how a recording becomes a duet: its transcription is MIDI, and
that MIDI is arranged the same way. Measured against the melody track of POP909 songs
1-30 (used to choose the rules) and 31-60 (to check them), after repair, with today's
split in brackets: 88% and 95% of the melody notes found (97%, 99%); 55% and 61% of the
bottles' notes are melody (37%, 38%); 4% and 3% dropped (13%, 8%); no song slowed (3 of
30 in each). Closest-pitch, and leaving out softer notes, did worse. Octave per phrase,
simplifying, handing phrases over and step 2 are not built. A model that finds the
melody (MidiBERT) was the third option: its released weights are no longer online, and
no other was found with weights (ByteDance's ISMIR 2022 model publishes code only).

## The problem

A MIDI file is written for other players. Today it is fitted to the duet note by note:

- `songwriter/midi_io.py` gives the bottles the highest track (or, for one track, the
  top note of each onset: `music/track.skyline`), and the piano everything else.
- `orchestrator/repair.py` then fixes the bottles' notes one at a time: folds each
  unplayable pitch by octaves, keeps the top note of a chord, pushes or drops a note
  that comes too fast, and lowers the tempo when more than 20% would go.

The result keeps the notes the rig can reach and loses the music: a melody that jumps
octaves mid-phrase, holes where notes were dropped, a piano part that is "the rest" at
any difficulty, and both parts in the same register.

## How people arrange for two unequal players

Arrangers who reduce a piece for a limited instrument and a learner work by phrase:

1. Separate the layers: melody, bass, harmony, counter-line, rhythm.
2. Give each player what suits the instrument. The bottles are a glockenspiel with eight
   pitches, one note at a time and travel between them: the melody where it fits; the
   hook, the long notes, a counter-line or an ostinato where it does not.
3. Transpose the whole piece once, to the key that suits the limited instrument.
4. Change octave per phrase, never per note: the contour survives.
5. Simplify before dropping: ornaments and passing notes go first; strong beats and the
   first and last note of each phrase stay.
6. Hand the melody over at phrase boundaries: what the bottles cannot play, the piano
   plays whole.
7. Write the piano to the player's level: a bass note on beat 1, then root and fifth,
   block chords, broken chords; a beginner's hand stays in one position.
8. Keep the registers apart: the piano stays out of the bottles' octave while they play.
9. Lead with one voice at a time; leave space.
10. Write for the player's hands (here the carriage): fast passages on neighbouring bottles.

## The plan

Two steps. The first needs no judgment and helps every file; the second adds Claude
where judgment is needed. In both, the code keeps the last word on what the rig can play.

### Step 1: rules in the code

A new `songwriter/arrange_midi.py`, run by MIDI import before repair:

- **Analysis**: per bar, the melody (the existing track choice or skyline), the bass,
  the chord (`songwriter/accompaniment.bar_chords`, reused), and phrase boundaries
  (rests, long notes, repeated bars; a `Section` where the file marks one).
- **Key**: transpose the whole song to the key that puts most melody notes on the bottles
  (`music.pitch.best_transpose`).
- **Octave per phrase**: one fold for the whole phrase, the one that leaves the fewest
  notes off the bottles.
- **Simplify**: within a phrase, drop the notes the carriage cannot reach in time
  (`instruments.kinematics.reachability`) weakest first: off the beat, short, passing;
  never the first or last note of the phrase.
- **Hand over**: a phrase that keeps under a set share of its notes (say 70%) goes to the
  piano whole; the bottles rest or take its long notes.
- **Piano by level**: the piano part is rebuilt from the chords at the song's difficulty
  (`accompaniment.pianist_part`, reused), plus the melody phrases handed over, kept an
  octave or more below the bottles while they play.
- Repair then runs as now; it should find little left to fix. Its changes are reported
  as today.

### Step 2: Claude decides, the code checks

Reusing the composer's Claude client and prompts (`songwriter/compose/claude.py`,
`prompts.py`, built from the instrument profiles):

1. The code sends a summary per bar (melody, chord, bass, phrase, section) and the rig's
   limits (the bottles, the travel times, the pianist's level).
2. Claude returns a plan per phrase, as structured output: who has the melody, the
   octave, what to simplify, the piano's pattern, where the handoffs are.
3. The code renders the plan with step 1's functions, checks it (feasibility, repair)
   and scores it: melody notes kept, notes dropped, difficulty against the target.
4. The problems go back to Claude for up to two more rounds; the best-scoring version is
   kept. Without an API key, or if Claude fails, step 1's arrangement is used.

## How it is tested

- Each rule has a unit test on a small made-up song (a phrase that needs one octave, a
  run too fast for the carriage, a phrase handed over whole).
- A set of reference MIDI files (the xylophonebot songs and a few public-domain pieces)
  with numbers that must not get worse: share of melody notes the bottles play, notes
  dropped, octave changes inside a phrase, piano notes in the bottles' register.
- Step 2 is tested with a recorded Claude reply, so the tests make no API call.

## Open decisions

- Step 2 needs an Anthropic API key on the server, and costs one to three calls per
  file. On the public site, with read-only songs, it would run on "Load MIDI" (the
  session-only try): a rate limit and a spend cap come first (security item #65).
- Whether the bottles may also take a counter-line or ostinato when the melody does not
  fit, rather than resting.

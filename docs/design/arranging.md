# Arranging a MIDI file for the duet

Status: step 1 built in part (2026-12-03); step 2 built for MIDI import with ChatGPT (2026-12-20, `split=chatgpt`, `compose.arranging.arrange`); its command is not built; recordings are arranged the same way (2026-12-20). Step 1 is offered as a choice on MIDI import (`split=line`,
`songwriter/arrange_midi.py`): one transposition for the song, to the bottles' key; the
pianist plays the song, its tune (found note by note, `duet.songwriter.melody`) in the
right hand over a light left hand from the piece's other notes (level 1), the same both hands as on
the piano alone; and the bottles a second voice from the chords (`second_voice`: a chord
tone a third or a sixth from the tune on the strong beats, answers where the tune holds a
note or rests, never the tune itself); since 2026-12-25 the rig that plays it repairs it
(`orchestrator.fitting`), not the arranger. It is also how a recording becomes a
duet: its transcription is MIDI, and that MIDI is arranged the same way. Until
2026-12-24 the bottles took the tune's melody line (a skyline, measured on POP909: 88%
and 95% of the melody notes found) and the piano the chords at a level; a pianist who
asked to play the song felt they played its chords. Octave per phrase,
simplifying, handing phrases over and step 2 are not built. A model that finds the
melody (MidiBERT) was the third option: its released weights are no longer online, and
no other was found with weights (ByteDance's ISMIR 2022 model publishes code only).

The choices on MIDI import and on a recording (`split`): `top` (as written), `line`
(step 1, by the rules), `chatgpt` (step 2, falling back to `line`), and `piano` (built
2026-12-21): no duet, the piano alone, the tune in the right hand over a
left hand from its other notes at the level, and
`tune` (2026-12-23): the right hand alone, no left hand,
for playing a song alone on a small keyboard. Since 2026-12-24 both find the tune note
by note, whichever part or track has it (`duet.songwriter.melody`: since 2026-12-26
melodyline, 1.4.0 since 2026-12-28, learned and measured in its own repository,
github.com/gilrvrv-design/melodyline; the first trees:
[experiments/melody](../../experiments/melody/README.md)), because in Ode to
Joy, Brahms' Lullaby, Für Elise and The Entertainer the players share it, whatever their
labels say. Since 2026-12-28 a MIDI file's track named as the tune or the voice
("Melody", "Lead Vocal"; exactly one, of three players or more, with 60 notes or more;
not the first track, which is named after the song, nor an instrument such as "Synth
Voice") is a hint the finder leans towards and can overrule (`midi_io._named_lead`); any
other file, and every file of two players, has the tune it had. On the Play page the bottles choose: with them ("Bottle rig" or
"On screen" under "Bottles" in "Who plays") the song is the duet (`chatgpt`); "Off" (piano
solo; since 2026-12-25, in place of the "Arrangement" buttons) plays it on the piano alone. The "Difficulty"
buttons, section 3 ("Melody": the right hand alone, `tune`; Easy, Medium and Hard: a
left hand added, `piano` at levels 1, 2 and 4) are for both: since 2026-12-25 a duet
too, a site's or one made from an added file or a description, is played with its piano
part made so, the tune of the original MIDI file all the way through, also in the bars
where the duet gives it to the bottles, but for the bars it leaves the pianist
silent, where only the left hand may play (with no original, the tune of its own piano part,
found note by note), the left hand from the original MIDI file, and the bottles as written
(`orchestrator.for_piano.with_the_bottles`), so the
pianist chooses how much they play. A site duet with no original whose bottles carry the tune (Sunrise,
Rain) gives the pianist its own line, not the tune. Either is a way to
play the song chosen, adapted by the orchestrator (`orchestrator/for_piano.py`) when
chosen, that makes no other song: a duet is still made at no level, and a level chosen
asks ChatGPT for nothing. A site's song
is adapted from the stored song (`POST /v1/songs/{song_id}/piano`; with the bottles,
`bottles=true`), unless it is played on the piano alone and was arranged from a MIDI
file, which is kept with it and is then what the piano plays.

Since 2026-12-25 the left hand under the tune, on the piano alone, in the rules' duets
and in any duet played at a level, ChatGPT's too, is the orchestrator's choice from the MIDI file's own notes that are not the tune's
(`orchestrator/left_hand.py`); chords read from the notes, one a bar, wrote it before.
On 76 pop songs in 4/4 of POP909-CL (every twelfth), against the chords people marked in
them, at levels 1, 2 and 4: the lowest note on beat 1 was the marked bass in 94% of bars
(before: 32%, 30%, 27%), and 97%, 94% and 92% of its notes were in the marked chord
(before: 74%, 77%, 77%). A piece with no accompaniment, as every recording's
melody, has no left hand at any level: the rules never make up chords for a piece that has none.
ChatGPT is a songwriter, so the left hand it writes, in a duet of such a piece or in a song
of its own, stays, and the levels are chosen from it. Easy is offered where a song has any
left hand, its other bars left blank; Medium and Hard where at least half its bars have what
they add (`for_piano.levels`).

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

Two steps. The first needs no judgment and helps every file; the second adds ChatGPT
where judgment is needed. In both, the code keeps the last word on what the rig can play.

### Step 1: rules in the code

A new `songwriter/arrange_midi.py`, run by MIDI import before repair:

- **Analysis**: per bar, the melody (the existing track choice or skyline), the bass,
  the chord (`orchestrator/accompaniment.bar_chords`, reused), and phrase boundaries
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
- **Piano by level**: the piano part is chosen from the piece's accompaniment at the
  song's difficulty (`orchestrator/left_hand.py`), plus the melody phrases handed over, kept an
  octave or more below the bottles while they play.
- Repair then runs as now; it should find little left to fix. Its changes are reported
  as today.

### Step 2: ChatGPT writes the duet, the code checks it

Measured first (2026-12-20). The five pieces of the benchmark below were arranged by a
general chat model from a prompt with the bottles' limits and the four example duets
(Sunrise, Rain, Night walk, Rain on the Bottles) as the model to follow. With the
carriage's speed left out of the prompt:

| Piece | Tune kept, rules (level 5) | Tune kept, model | Clashes, rules | Clashes, model |
|---|---|---|---|---|
| Bach chorale BWV 66.6 | 69% | 82% | 3/36 | 0/42 |
| Greensleeves | 88% | 75% | 14/72 | 0/84 |
| Für Elise, bars 1-24 | 64% | 95% | 14/98 | 0/69 |
| The Entertainer, bars 1-20 | 71% | 92% | 6/80 | 0/76 |
| Mozart K. 458, bars 1-24 | 33% | 98% | 11/54 | 0/97 |

Every bottle note was on a bottle, never two at once, and the planner found nothing
the bot cannot play. The model's piano parts were all level 5 where intermediate was
asked. So the model writes the notes, rather than a plan per phrase for the rules to
render: its notes beat the rules, and the level is the code's to enforce.

How, reusing the composer (`songwriter/compose`: the ChatGPT client, the prompts built
from the instrument profiles, and `_Conversation`, which checks a draft, feeds the
problems back and repairs at the end):

1. **One more entry point**, `compose.arrange(source, level, composer)`, beside
   `compose` and `revise`. Its message holds:
   - the source's notes, track by track (`midi_io.midi_tracks`);
   - the example duets in the draft format (`song_to_draft`);
   - the usual request: level, pianist range, tempo, time signature.
   The answer is a draft, as for a composition.
2. **One more check** in the loop: how much of the source's tune the duet keeps (the
   top note of each onset, heard at its time in either part, any octave, under one
   transposition). Under a set share (80% to start), it goes back as a problem, like the
   copyright guard's. The other checks are the existing ones: the bot's part as written
   for the bottles (only their notes, one at a time; since 2026-12-25 not the travel
   times or the duty limit, which are the rig's: it fits the duet to itself,
   `orchestrator.fitting`) and the person's level.
   The bars where the tune rests and the piece plays on (an introduction, a break) must
   be the piece's too (`faithful.rests_lost`): some piano, and both parts on its chords.
   The composer is given the tune as a line, each note over as the next starts. What comes
   back has its short notes held (`lengths.held_as_written`): a note of the piece that the
   piano holds for less than half its written length gets that length back, until the
   piano needs the key again, or would hold more keys at once than the level allows, or a
   bottle would clash with it. ChatGPT once wrote a whole piece in notes of 0.1 beat.
3. **Last word with the code**: after up to two rounds of feedback, `written_for` (the
   bottles' part folded onto their notes, one at a time) and the level rules, as for any composition. With no API key, or when ChatGPT fails, step 1's
   arrangement is used, and the result says which arranger made it.
4. **Where it runs**:
   - on the command line, a new command, `arrange <midi> <out>` (planned, not built), with `--arranger rules|chatgpt`
     and `--difficulty`, and the same option on `duet transcribe --duet`;
   - an `arranger` choice (`rules` or `chatgpt`) on MIDI import, on the session-only
     "Load MIDI", and on the MIDI a recording is transcribed to.
   On the public site it needs the OpenAI API key on the Fly app, and a rate limit
   and spend cap first.
   Built (2026-12-20): `split=chatgpt` on `POST /v1/songs/try`, `/v1/songs/import` and
   `/v1/transcriptions/try`. The Play page offers no choice: every MIDI file and recording
   loaded there is arranged by ChatGPT, the rules only its fallback, and the page says
   which arranged it and why: its panel follows the job's steps (Read, Arrange with
   ChatGPT's try, Fit to bottles), then lists how the song was made. ChatGPT gives the pianist the whole tune, as written, over
   a light left hand, and the bottles a second voice that never plays the tune (a
   counter-melody, harmony notes a third or a sixth from it, answers in its gaps), as the
   chat test that ChatGPT passed asked (its prompt is the model): the pianist plays with both hands from C2 to C7, ChatGPT is
   shown four example duets (Sunrise, Rain, Night walk, Rain on the Bottles) for how the
   parts sound on the rig (all four give the bottles the tune, so the words say that
   here the piano plays it), the bottles play in every bar, and a bottle note a semitone, a tritone
   or a major seventh from the piano notes sounding with it is a clash: more than 5% of
   them sends the draft back. The rules, too, give the pianist the tune (step 1). ChatGPT (the OpenAI Responses API with the
   draft's JSON schema, `compose/chatgpt.py`) is the composer, with the key
   `CHATGPT_Midi_Converter`; at most `DUET_CHATGPT_PER_HOUR` arrangements an hour
   (`studio/api/arranger.py`). Past that, without the key, or when no playable duet comes
   back, the rules arrange and the warnings say why.
   Since 2026-12-24 ChatGPT is given the tune the melody finder finds
   (`midi_io.read_with_tune`, `duet.songwriter.melody`), not the top line, and the tune
   kept is measured against it: on Brahms' Lullaby the finder has 51 of the tune's 53
   notes and 3 others, the top line 42 and 15 others. Of a piece over 64 bars, its
   opening is arranged, at most 32 bars, to where the music comes home
   (`duet.songwriter.excerpt`); the piece itself is kept whole. Until 2026-12-24 the
   words said what goes under the tune at each level (at levels 1 and 2 the bottles had
   the harmony); Ode to Joy, Brahms' Lullaby (level 2), Für Elise and The Entertainer
   (level 5) then kept 100% of their tunes, with 1 clash in 225 bottle notes. Since then
   a duet is asked for at no level (`arranging.ARRANGED_LEVEL`): the tune is played as
   written, so it sets how hard the part is, and the words ask for a light left hand. Jumps are measured in each hand (`difficulty.by_hand`): measured from the
   tune down to a left-hand note struck alone, they left level 3 with no left hand.
5. **Tests**: recorded ChatGPT replies, so no test calls the API. The benchmark runs by
   hand (`make arrange-benchmark`), because each run costs API calls.
6. **Finding the words**: the arranging lab (`/v1/arrange-lab`) tries other words on the
   live site, with its key and in a minute, without a deploy for each: the style
   (`prompts.STYLE`) and the instructions (`arranging.ARRANGING`) are edited on the page,
   a piece is read once (a MIDI file, or a recording's tune as Play gives it), and each
   try is scored (`faithful.arrangement_scores`: the tune kept, the clashes, the bottles in
   every bar, the left hand, the piano's level) and heard, piano, bottles or both. Words
   that do better go into the code, and so to Play, with the next deploy.

## How it is tested

- Each rule has a unit test on a small made-up song (a phrase that needs one octave, a
  run too fast for the carriage, a phrase handed over whole).
- The benchmark: five pieces written for other instruments (the table above), each
  scored on tune kept, clashes with the piano, bars the bottles play in, the piano's
  level, and the bot's problems. The four example duets are the bar to reach: they keep
  no clashes in Sunrise and Rain. Numbers must not get worse from one version to the
  next.
- Step 2 is tested with a recorded ChatGPT reply, so the tests make no API call.

## Open decisions

- Step 2 needs an OpenAI API key on the server, and costs one to three calls per
  file. Its cost per file is measured on the benchmark before it goes live, against the
  spec's target. On the public site, with read-only songs, it would run on "Load MIDI"
  (the session-only try): a rate limit and a spend cap come first (security item #65).
- The benchmark's files and their licences: Bach and Mozart from the music21 corpus; Greensleeves,
  Für Elise and The Entertainer from the Mutopia Project, whose files are public domain
  or CC BY-SA, checked one by one before any goes in the repository.

## Ideas to evaluate later

Not decided, and nothing here is built.

- **A left hand that keeps the pulse.** Duets can feel slow at the right tempo. In two pop
  songs arranged by ChatGPT, a new sound started 1.4 and 2.7 times a second, against 3.7
  and 7.4 in their files: the strumming, the drums and the rolling piano under the voice
  were gone. The idea: where a song has a steady accompaniment, the pianist's left hand
  keeps it moving, within the piano's level. To evaluate: the same songs arranged with and
  without it, compared by ear and by new sounds a second, with the tune kept, the clashes
  and the piano's level no worse.

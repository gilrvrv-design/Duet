# Melody extraction: an experiment

Finds the tune in a MIDI file or a duet, note by note, whoever plays it. What it learned
is in `duet.orchestrator.melody`, which the Play page's "Piano: melody" uses: the method written again in
numpy, with the trees of the last version (`keep_trees.py` writes them there). `make`
does not check this folder: these are the scripts as they were run, kept so the results
can be made again.

## How it works

- **Two parts, or one** (`nb/`, `sh/`): each note gets numbers about itself, its line,
  its player's bar and the rest of the music. Boosted trees give the chance that it is the
  tune; a second pass looks at the first one's answers over the phrases around; the best
  path through the notes is the tune.
- **A band, three instruments or more** (`feat.py`, `lib*.py`, `try*.py`, `exam.py`):
  three tree models vote, bar by bar, for the instrument that has the tune.

It learns from CMU's labelled pop songs, POP909, and folk tunes with made-up
accompaniments (`nb/synth.py`). Folk tunes like the Hub's songs are left out
(`nb/folk.py`), and no Hub song is learned from.

## Results (2026-12-23)

Scores are F1 over notes, by time and note name in any octave, unless said otherwise.

| Test | Result |
|---|---|
| CMU's 22 test songs, bars with the right instrument (`exam.py`) | 95% (highest track: 29%) |
| 100 unseen POP909 songs, loudness, timing and length hints removed: one player / swapped by phrase / by bar / within bars (`sh/sealed.py`) | 99% / 99% / 99% / 97.5% |
| 49 unseen art songs: one player / by phrase / by bar (`sh/lied.py`) | 95% / 93% / 94% |
| The Hub's songs, without Night walk (looked at while developing) | 94% |

The two-part tests share the tune artificially, by swapping the players.

### With ragtime and classical piano added to the practice (2026-12-24)

`sh/build2.py` adds 7 Joplin rags and 122 classical pieces from the Mutopia Project (never
The Entertainer or Für Elise), as duets that share the tune; `sh/fit2.py` learns from all
of it. There the tune is taken to be the right hand's top line, a convention, not a
musician's marking.

| Test (shared tune) | Before | After |
|---|---|---|
| 6 unseen rags (`sh/sealc.py`) | 80% | 99% (highest note: 89%) |
| 30 unseen classical pieces (`sh/sealc.py`) | 76% | 96% (highest note: 83%) |
| 49 art songs, swapped by phrase / by bar, bars the voice sings in (seen once before) | 96% / 97% | **91% / 91%** |
| 50 POP909 songs, swapped by bar, hints removed (seen once before) | 99% | 98% |
| The Hub's songs, without Night walk | 94% | 96% |
| Of these, The Entertainer / Für Elise / Brahms' Lullaby | 74 / 85 / 86% | 84 / 89 / 88% |

The art songs got worse: there the piano often plays above the singer, which the new
practice teaches against. In The Entertainer 12 of the 25 wrong notes are not in the
original score at all (`sh/mp3.py`); its tune is all but whole, 97 of 99 notes.

In Ode to Joy, Brahms' Lullaby, Für Elise and The Entertainer the tune passes between the
players, so the `role` labels in `examples/` do not say where it is; `nb/truth.py` and
`nb/ours.py` hold the tunes they are scored against.

### Lines that play alone (2026-12-24)

Since then `tune_notes` keeps whole every stretch of a bar or more that one player plays
alone, one note at a time and more than one (a held bass is no line): before, only a piece that was so throughout was all tune, and a
stray second note in a recording's transcription, or a bar the piano answers in, lost notes.

| Test | Before | After |
|---|---|---|
| Jingle Bells, of the 301 notes of its transcription | 288 | 299 |
| Sunrise / Rain, bottles' line and the piano's bars alone | 68 of 72 / 65 of 73 | all / all |
| 40 of the unseen POP909 songs, bars with a labelled tune | 99.7% | 99.7% |
| 36 of the unseen rags and classical pieces, bars with a labelled tune | 95.2% | 95.2% |
| The same, all bars: POP909 / classical | 98.5 / 95.0% | 98.3 / 94.4% |

The last line counts as wrong what is played alone where the labels have no tune.

## Running it

`MELODY_WORK` is a folder holding a copy of this one and the data (none of it is kept
here: the CMU and POP909 files are well-known pop songs); `DUET_REPO` is this repository.
It needs numpy, scipy, scikit-learn, mido and music21.

- `cmu/x/`: [CMU's data set](https://www.cs.cmu.edu/~music/data/melody-identification/)
  (labels CC BY 4.0; Z. Jiang and R. B. Dannenberg, SMC 2019), unzipped.
- `blind/`: [POP909](https://github.com/music-x-lab/POP909-Dataset), unpacked.
- `lied/x/`: OpenScore Lieder scores from
  [When in Rome](https://github.com/MarkGotham/When-in-Rome), as `NN.mxl`.
- `mut/ent.mid`, `mut/elise.mid`: The Entertainer and Für Elise from the
  [Mutopia Project](https://www.mutopiaproject.org), public domain.

Then, in `nb/`: `folk.py`, `synth.py ../cmu/x 1200 synth.pkl`; in `sh/`:
`build.py ../cmu/x`, `fit.py`, `sealed.py 100`, `lied.py`; then, with the piano pieces in
`clas/m/` as `Composer__name.mid` and the first model kept as `m_before.pkl`,
`build2.py ../cmu/x`, `fit2.py`, `cmp.py`, `sealc.py ../cmu/x`, `mp3.py`.

The last version also did better than the rules it replaced on what it was not meant for:
bands (20 of CMU's 22 test songs, bars with the right instrument: 81%, highest track 27%)
and files with everything in one track (40 POP909 songs: 82%, the rules' line 75%), so
the band method above is not used. `sh/e2e.py` scores `duet.orchestrator.melody` itself.

The terms of the folk tune collection (music21's corpus) are to be checked before any of
this ships.

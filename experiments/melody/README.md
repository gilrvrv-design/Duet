# Melody extraction: an experiment

Finds the tune in a MIDI file or a duet, note by note, whoever plays it. Nothing in
`src/` uses it, and `make` does not check it: these are the scripts as they were run,
kept so the results can be made again.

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

The two-part tests share the tune artificially, by swapping the players. Weak: ragtime (The
Entertainer, 74%) and classical piano (Für Elise, 85%).

In Ode to Joy, Brahms' Lullaby, Für Elise and The Entertainer the tune passes between the
players, so the `role` labels in `examples/` do not say where it is; `nb/truth.py` and
`nb/ours.py` hold the tunes they are scored against.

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
`build.py ../cmu/x`, `fit.py`, `sealed.py 100`, `lied.py`.

The terms of the folk tune collection (music21's corpus) are to be checked before any of
this ships.

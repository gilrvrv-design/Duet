# Making a piano piece easier: a benchmark

How the Hub's "Piano: both hands" compares with an outside tool,
[piano-score-simplifier](https://github.com/zhenglimindesign-ing/piano-score-simplifier)
(MIT, v0.3.8, commit 4dd7a0f), on two openings, 2026-12-24. The tool does not arrange: it is
instructions for an AI, with a checker of hand span and notes at once. An AI that was told
nothing of the Hub's way followed them, once for each piece; its results are the
`-L1.musicxml` (easiest) and `-L2.musicxml` files here. The Hub uses none of this.

| | Tune kept | Left hand's notes found in the original's | Left hand's mean jump, semitones |
|---|---|---|---|
| The Entertainer, 20 bars: Hub, levels 1 / 2 / 4 | 100 / 100 / 100% | 35 / 15 / 23% | 0.4 / 2.0 / 0.4 |
| the tool, L1 / L2 (the original: 7.6) | 95 / 100% | 93 / 99% | 2.9 / 4.2 |
| Fur Elise, 24 bars: Hub, levels 1 / 2 / 4 | 100 / 100 / 100% | 17 / 23 / 8% | 0.3 / 2.6 / 1.7 |
| the tool, L1 / L2 (the original: 8.3) | 88 / 93% | 70 / 72% | 3.9 / 6.1 |

A note is found if the original has one of its name, in any octave, within an eighth of a
quarter note. The tune is the one `duet.orchestrator.melody` finds. It is one run on two
pieces, and nobody has played or judged the results. Neither tool's right hand gets slow:
every version still has 4 or 5 notes in its fastest second.

`toxml.py <midi> <out.musicxml> <title> <bars> <sharps>` writes the opening the tool was
given; `python compare.py` (with `music21`) measures.

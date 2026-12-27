# Basic Pitch as a listener

Whether [Basic Pitch](https://github.com/spotify/basic-pitch), Spotify's note model, can hear
the pianist in place of the [present listeners](../internals.md#hearing-the-pianist) and
learning the keyboard: any piano, acoustic or digital, with real or virtual bottles. It is
tuned for the page's virtual bottles, and has heard a real piano.

## Trying it

With the optional extra `pitch` installed (`make install` and the site's image have it), the Microphone page offers **Basic Pitch** beside the present ways: the one
chosen there listens in its test, and once saved there (**Save for the Play page**), in the practices started from that browser. The API takes it as `hearing: "basic-pitch"`, the CLI as `--hearing basic-pitch`, and
`DUET_HEARING=basic-pitch` makes it the server's own way. It is off otherwise.

## How it works

The model is Spotify's, unchanged and not retrained. Duet's own code feeds it and judges
what it answers; what Duet knows of the bottles never enters the model:

```mermaid
flowchart TB
    mic["Microphone<br/>any piano + bottles"]
    before["<b>Before the model</b><br/>keep the last 2 s of live sound"]
    model["<b>Basic Pitch model</b><br/>which of 88 keys are starting, and sounding"]
    after["<b>After the model</b><br/>drop bottles, overtones, ringing notes"]
    strikes["Conductor<br/>which bottle, and when"]
    notes["The pianist's notes<br/>to the conductor"]

    mic -->|"sound"| before
    before -->|"2 s of sound, the model's own input format"| model
    model -->|"its own answer: a likelihood per key"| after
    strikes -->|"bottle strikes"| after
    before -->|"the same sound, to compare with the bottle's tone"| after
    after --> notes

    classDef spotify fill:#fde68a,stroke:#b45309,color:#111
    classDef ours fill:#bfdbfe,stroke:#1d4ed8,color:#111
    class model spotify
    class before,after ours
```

Yellow is Spotify's, as is; blue is Duet's (`BasicPitchListener`). Spotify's own step that
turns the model's answer into notes is not used: Duet's replaces it, with stricter limits
(`STARTS`, `SOUNDS`), and the model's third output, the pitch's fine contour, is ignored.

What the listener asks of each key the model says is starting:

```mermaid
flowchart TB
    start(["A key is starting"]) --> new{"Named less than<br/>80 ms ago?"}
    new -->|"yes"| drop(["Not a press"])
    new -->|"no"| loud{"Louder than<br/>the quiet room?"}
    loud -->|"no"| drop
    loud -->|"yes"| due{"Bottle of that pitch<br/>due now?"}
    due -->|"yes"| over{"Overtones left over<br/>the bottle's tone?"}
    over -->|"no"| drop
    over -->|"yes"| press(["The pianist's note"])
    due -->|"no"| sure{"Model very sure?"}
    sure -->|"yes"| press
    sure -->|"no"| doubt{"Overtone of another key,<br/>or still ringing?"}
    doubt -->|"yes"| drop
    doubt -->|"no"| press
```

What the listener adds to the model (`src/duet/listener/basic_pitch_model/`, Apache 2.0) is
what it does not know:

- **When each bottle sounds.** The page plays a bottle later than its strike: by 150 ms on
  purpose in play and follow modes (`PLAYOUT_MS`), then by the network and the speaker. The
  present listeners allow 50 to 80 ms. `BottleDelay` learns the delay from the first three
  strikes or more that agree; until then, a note at a bottle's pitch up to 0.6 s after its
  strike is taken for the bottle.
- **What each bottle sounds like.** The tone expected of the bottle is compared with what is
  heard: overtones left over are a key's, pressed with it (`BottleTone`). The page's bottles
  are known to have none of a key's; a real bottle's are learned as the least heard at its
  strikes. One such overtone is enough for a key that wait mode waits for, two for any other.
- **How loud the room is.** A press is three times as loud as the quietest moment heard
  (`OVER_ROOM`): the model may hear notes in noise.
- **The model's own mistakes.** An overtone of a note that starts with it, or a note still
  ringing, counts as a press only if the model is very sure of it. Ringing is judged a
  moment before the start (`BEFORE`), as the model hears a press a little early. A key that
  clearly starts may sound faintly (`CLEARLY`, `FAINT`): a short or soft note.

## Result (2026-12-23)

`python tools/pitch_benchmark.py` (about 1.5 minutes): recordings of a grand piano out of a
simulated small speaker, and the page's own bottles, heard 220 to 250 ms after the time told.

| | Present | Basic Pitch |
|---|---|---|
| Twelve songs with bottles: notes found | 121/150 | **149/150** |
| ... and notes named that were not played | 68 | **4** |
| The same without bottles: notes found | 140/150 | **149/150** |
| ... and notes named that were not played | **0** | 6 |
| Wait: a bottle alone taken for its key | 8/8 | **0/8** |
| Wait: a key pressed as its own bottle sounds | 24/24, as the bottle alone is | **24/24** |
| Wait: thin low keys, not learned | 0/12 | **12/12** |
| Wait: chords as a bottle sounds | 21/28 | **25/28** |
| Wait: a wrong key (a semitone or an octave off) accepted | **0/62** | 2/62 |
| Delay after a press | 0.18 s | 0.14 s |
| One core of the test machine | about 2% | about 55 to 75% |

The limits were set on four of the songs; on the other eight it found 69 of 69 notes with
bottles, and named none that was not played. Played unevenly (loud, soft, a little early or
late), in recordings its later rules were not set on, it found 714 of 740 notes and named 5
that were not played; before those rules, 696 and 11.

- **It names every key**, where a rig's own ears name C3 to C6 (and hear C2 to C7 when waited for), as the Hub's own listeners did when this was measured (they now look at a key outside C3 to C6 for a time of its own length). On an acoustic grand, a
  digital piano's small speaker and a synthesized piano, it heard each key tried from C3 to
  C6, most from C2 to C7, and few of the lowest octave and a half.
- **The live site's shared core suits short practices**: it may burst for a while (an
  estimate: about 12 to 15 minutes from a full reserve), then gives too little. Behind, the
  listener looks less often, so it answers later. The memory fits.
- Cutting the bottles' frequencies out of the sound first was tried: it lost more piano
  notes than it saved.

Not tried: a real keyboard through the piano board's microphone, a noisy room, speech, real
bottles.

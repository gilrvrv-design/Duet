# Basic Pitch as a listener (trial)

Whether [Basic Pitch](https://github.com/spotify/basic-pitch), Spotify's note model, can hear
the pianist in place of the [present listeners](../internals.md#hearing-the-pianist) and
learning the keyboard: any piano, acoustic or digital, with real or virtual bottles. It is
tuned for the page's virtual bottles, and so far has heard simulated sound only.

## Trying it

With the optional extra `pitch` installed (`make install` has it; the site's image does not),
the Play page offers **Basic Pitch (trial)** for a piano heard by a board's microphone. The
API takes it as `hearing: "basic-pitch"`, the CLI as `--hearing basic-pitch`, and
`DUET_HEARING=basic-pitch` makes it the server's own way. It is off otherwise.

## How it works

The components, and what passes between them:

```mermaid
flowchart TB
    subgraph room["Room"]
        piano["Piano<br/>acoustic or digital"]
        bottles["Bottles<br/>real, or virtual from the page's speaker"]
        mic["Board with the microphone<br/>ESP32"]
    end

    page["Play page<br/>browser"]
    rig["Bottle rig<br/>ESP32, or simulated"]

    subgraph hub["Duet Hub"]
        subgraph module["duet.listener.basic_pitch, in a thread of its own"]
            keys["BasicPitchKeys<br/>the practice's key input"]
            listener["BasicPitchListener<br/>names the keys pressed"]
            model["BasicPitch<br/>note model, ONNX Runtime"]
            delay["BottleDelay<br/>how late bottles sound"]
            tone["BottleTone<br/>how each bottle sounds"]
        end
        conductor["Conductor<br/>play · wait · follow"]
    end

    piano -->|"sound"| mic
    bottles -->|"sound"| mic
    mic -->|"sound messages"| keys
    keys -->|"samples"| listener
    listener -->|"last 2 s"| model
    model -->|"starting, sounding:<br/>88 keys"| listener
    listener --- delay
    listener --- tone
    listener -->|"notes"| keys
    keys -->|"notes played"| conductor
    conductor -->|"each strike:<br/>time, pitch"| keys
    conductor -->|"move, strike"| rig
    rig -->|"strikes (real)"| bottles
    rig -->|"strike reports<br/>(simulated)"| conductor
    conductor -->|"practice stream"| page
    page -->|"plays (virtual)"| bottles
```

What the listener asks of each key the model says is starting:

```mermaid
flowchart TB
    start(["A key is starting"]) --> new{"Named less than<br/>80 ms ago?"}
    new -->|"yes"| drop(["Not a press"])
    new -->|"no"| due{"Bottle of that pitch<br/>due now?"}
    due -->|"yes"| over{"Overtones left over<br/>the bottle's tone?"}
    over -->|"no"| drop
    over -->|"yes"| press(["The pianist's note"])
    due -->|"no"| sure{"Model very sure?"}
    sure -->|"yes"| press
    sure -->|"no"| doubt{"Overtone of another key,<br/>or still ringing?"}
    doubt -->|"yes"| drop
    doubt -->|"no"| press
```

The model (`src/duet/listener/basic_pitch_model/`) is unchanged, Apache 2.0. What the
listener adds is what the model does not know:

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
| Twelve songs with bottles: notes found | 118/150 | **149/150** |
| ... and notes named that were not played | 74 | **6** |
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
bottles, and named one that was not played.

- **It names every key**, where the present listeners name C3 to C6. On an acoustic grand, a
  digital piano's small speaker and a synthesized piano, it heard each key tried from C3 to
  C6, most from C2 to C7, and few of the lowest octave and a half.
- **The live site's shared core suits short practices**: it may burst for a while (an
  estimate: about 12 to 15 minutes from a full reserve), then gives too little. Behind, the
  listener looks less often, so it answers later. The memory fits.
- Cutting the bottles' frequencies out of the sound first was tried: it lost more piano
  notes than it saved.

Not tried: a real keyboard through the piano board's microphone, a noisy room, speech, real
bottles.

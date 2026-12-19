# Command line

The `duet` commands, the server and its API, for anyone running Duet from a
checkout. How the parts fit together is in the [architecture](architecture.md).

Check whether the robot can play a song, and see the pianist's level:

```bash
duet check examples/rain-on-the-bottles.json
```

Perform it on the simulated rig:

```bash
duet play examples/rain-on-the-bottles.json --sim
```

Practise in wait mode: the robot pauses at each of your notes until you play it, then grades you.
Use `--midi-in "<port name>"` with a MIDI keyboard; without it a simulated pianist plays:

```bash
duet play examples/rain-on-the-bottles.json --sim --wait
```

Or in follow mode, where the robot keeps your tempo (here a simulated pianist plays 10% slower than written):

```bash
duet play examples/rain-on-the-bottles.json --sim --follow --stretch 1.1
```

With an acoustic piano, add `--mic` (`make install` installs it; on Linux it also needs PortAudio, `apt install libportaudio2`); the listener ignores the bottles:

```bash
duet play examples/rain-on-the-bottles.json --sim --wait --mic
```

On the rig, the same modes work with `--device` in place of `--sim` (Ctrl-C stops it, and
the rig goes quiet):

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 --wait --midi-in "<port name>"
```

A rig plugged into this computer over USB is `--device serial:///dev/cu.usbserial-0001`
(Mac; `serial:///dev/ttyUSB0` on Linux, `serial://COM3` on Windows). One ESP32 plays the
bottles and lights the piano; if the piano is too far from the xylophone for the strip's
data wire, its lights can have a board of their own, used only while the Hub plays:
`--lights serial:///dev/<port>` ([rig guide](rig-guide.md#optional-a-second-board-for-the-pianos-lights)).

Play one part alone: `--only robot` for the bottles solo, `--only pianist` to practise
your part with the light guide (and grading, in wait or follow mode):

```bash
duet play examples/rain-on-the-bottles.json --sim --only pianist --wait
```

Play without a PC: store a plan in the rig's setlist once, then press its play button. The
Hub plans the song at upload time; the ESP32 homes and plays it on its own:

```bash
duet upload examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 --slot 0
```

Or write a plan file, and load it from the rig's own page (`http://duet-rig-1.local`, "Load
a plan file"), with no Hub or server running:

```bash
duet plan examples/rain-on-the-bottles.json -o rain.plan
```

Make a variation: `slower`, `faster`, `easier` and `swap` are instant; anything else ("in a minor key") asks Claude to edit the duet:

```bash
duet vary examples/rain-on-the-bottles.json easier rain-easier.json
```

A digital piano can be played by a bot too: set a part's `"performer": "bot"` on `piano-88`
and the device sends that part to the piano over MIDI (the rig's MIDI FeatherWing), while the
carriage plays the bottles.

Play a multi-track MIDI file as an ensemble: each line goes to the instrument that fits it best
(bottles, a robot glockenspiel and the pianist here):

```bash
duet ensemble trio.mid --robots bottles-v1,glock-v1 --pianist C2-C5 --sim
```

Teach me this song: lesson steps from a recording, from the easiest part slowly up to your target level:

```bash
duet teach my-song.m4a --target 3 --out lesson
```

Jam in call and response: you play a two-bar phrase, the robot answers with a variation of it
(`--midi-in` or `--mic` for a real piano; without them a simulated pianist plays):

```bash
duet jam --turns 4 --tempo 90
```

Save a performance record while you play (`duet play ... --record take.json`), and grade it
later:

```bash
duet grade take.json
```

Or grade a MIDI recording of the pianist part against the song:

```bash
duet grade examples/rain-on-the-bottles.json my-take.mid
```

Make an unplayable song playable, or convert between song JSON and MIDI:

```bash
duet repair song.mid song-fixed.json
```

```bash
duet convert examples/rain-on-the-bottles.json rain.mid
```

Turn a recording (humming, a single instrument, or a song) into MIDI and a playable duet.
The MIDI is what was heard, a track per instrument; `--duet` arranges that MIDI as MIDI
import does with `split=line` (the tune to the bottles, moved to their key, a new piano
part at `--difficulty`, repaired), and prints the transposition, the melody's share on
the bottles, the chords, the repairs and any retuning tip:

```bash
duet transcribe hum.m4a hum.mid --duet hum-duet.json --difficulty 1
```

Calibrate the rig: play the sweep on the rig while recording it with a microphone, then measure the recording.
Every other command accepts the result with `--robot calibrated.yaml`, given before the
command (`duet --robot calibrated.yaml play song.json --sim`):

```bash
duet sweep sweep.json
```

```bash
duet calibrate sweep-recording.wav --out calibrated.yaml
```

Line up the LED strip with the keys: `duet calibrate-lights --device <link>` lights every C
([rig guide](rig-guide.md#the-led-strip-over-the-keys)).

Compose a duet from a text request with Claude (needs Anthropic credentials; set `DUET_MODEL` to change the model):

```bash
duet compose "a gentle lullaby in 3/4" lullaby.mid --difficulty 1 --bars 8
```

Measure composition quality (calls Claude for every case, so it costs money; `--limit` runs fewer).
Save a run as the baseline, then gate prompt or model changes against it:

```bash
duet eval --out evals/baseline.json
```

```bash
duet eval --baseline evals/baseline.json
```

## API

```bash
make serve
```

It serves the songs in `examples/`. Set `DUET_DB=duet.db` to keep data in SQLite (default: in memory). Then open http://127.0.0.1:8000/docs. Main endpoints: `/v1/songs`, `/v1/songs/import`, `/v1/compositions`,
`/v1/transcriptions`, `/v1/transcriptions/{tid}/arrangements` and `/v1/performances`
(grades a performance record).

The [firmware lab](../firmware/README.md#firmware-lab-try-your-own-firmware-code) builds,
tests and plays your own changes to the rig's firmware, from `duet firmware-test` or the
server's `/v1/firmware-lab` page. For the rig's page to use the server, see the
[device API](device-api.md#servers).

## Optional full-mix transcription

Separating full songs into instruments uses Demucs and Basic Pitch, which bring large ML frameworks:

```bash
uv pip install demucs basic-pitch
```

`make install` keeps the environment exactly as `uv.lock` says, so it removes them again:
install them after it.

Without them, songs are transcribed with the melody route and a warning.

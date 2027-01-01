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

With an acoustic piano, add `--mic`: the rig's own microphone hears the pianist (it
needs `--device`, below). With the piano rig (`--lights`, the SP805E), that
board's microphone listens, and the Hub tells it when each bottle sounds so the bottles
are not taken for the pianist.
Where the listening runs is a setting: `--hearing rig` (the default) hears the notes on the
rig's board; `--hearing hub` has the rig send the sound and the Hub hear it, for when the
board is too busy; `--hearing basic-pitch` hears by [Basic Pitch](design/basic-pitch.md).
`DUET_HEARING` sets the default ([configuration](configuration.md)).

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 \
  --lights ws://duet-piano-1.local:8765 --wait --mic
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
duet plan examples/rain-on-the-bottles.json -o rain.plan --device ws://duet-rig-1.local:8765
```

`--device` asks the rig how fast its carriage is, and its notes; without it the plan is made
by the instrument's file, and a slower carriage (the bench's) plays it late.

The Play page's "Save plan file" (under "More") writes the same file for the song it shows, planned for
one board (`POST /v1/songs/plan`): the board that opened the page, as it describes itself,
else the one chosen beside the button, the bottle rig or the piano rig (the
SP805E), as the firmware builds it. A file made for another board is refused by the board's
page, saying why (`bad plan line 2: no LED strip on channel 1`). `duet upload` plans for
the board it stores the plan on.

Make a variation: `slower`, `faster`, `easier` and `swap` are instant; anything else ("in a minor key") asks ChatGPT to edit the duet:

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
(`--midi-in` for a real piano; without it a simulated pianist plays):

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

Turn a recording (humming, singing, a single instrument, or a whole song) into MIDI and a
playable duet, with SheetSage2 ([below](#sheetsage2-audio-to-midi)). The MIDI is the
melody that was heard, with its tempo and key; `--duet` arranges that MIDI as MIDI
import does with `split=line` (the song moved to the bottles' key, the tune in the piano's
right hand over a left hand at `--difficulty`, a second voice for the bottles, repaired),
and prints the transposition, the chords' share on the bottles, the chords, the repairs
and any retuning tip:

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

Score the listeners on a recording of the Microphone page's script (its Record step,
keys only or keys with bottles: one zip of the rig microphone's sound and its labels).
The sound is replayed through the Hub's listeners as a practice hears the rig's
microphone: wait mode's (`ExpectedNotes`, waiting for each lit step's keys) and the
other modes' (`MicListener`, naming every note), each told of every bottle, as a typical
piano and, when the recording has the keyboard's learned sound, by it. For each lit key
it says heard, missed or heard as another note, and how long the listener took to say so;
each bottle taken for the pianist; the notes named in the silence; then totals. The page
tells the Hub of a bottle as it sounds it, so the speaker's own delay is found in the
bottles' onsets in the sound, and the bottles moved to them; the report says so.
`--rig-ears` also runs the rig's own ears (the firmware's `duet_hearing`, in its
command line tool), and `--totals` saves each listener's totals, for a regression test
([testing](testing.md#recordings-of-a-real-keyboard)):

```bash
duet hearing-check duet-hearing-keys-with-bottles-piano-1.zip --rig-ears firmware/build/duet_core_cli
```

Line up the LED strip with the keys: `duet calibrate-lights --device <link>` lights every C
([rig guide](rig-guide.md#the-led-strip-over-the-keys)).

Compose a duet from a text request with ChatGPT (needs its key, `CHATGPT_Midi_Converter`; set `DUET_CHATGPT_MODEL` to change the model):

```bash
duet compose "a gentle lullaby in 3/4" lullaby.mid --difficulty 1 --bars 8
```

Measure composition quality (calls ChatGPT for every case, so it costs money; `--limit` runs fewer).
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

## SheetSage2: audio to MIDI

Recordings become MIDI with one model, SheetSage2, on the CPU. It is an optional extra
(PyTorch for the CPU and transformers, about 1 GB):

```bash
make install-sheetsage
```

(`make install` keeps the environment exactly as `uv.lock` says without it, so run this
one after it.) The first transcription downloads the weights from Hugging Face, 2.6 GB
with the MERT-v2-FullSong model it is built on, into the Hugging Face cache
(`~/.cache/huggingface`). A song then takes about a minute on 4 cores and 3.7 GB of
memory at its peak; MP3, M4A and the like also need FFmpeg.

Without the extra, `duet transcribe`, `duet teach` and the server send recordings to a
transcription service when `DUET_TRANSCRIBER_URL` names one (as the live site does,
[below](#the-transcription-service-on-fly)), else say how to install it.

SheetSage2 is by Junyan Jiang, Ruibin Yuan et al. (m-a-p:
[model card](https://huggingface.co/m-a-p/SheetSage2),
[report](https://arxiv.org/abs/2610.05336)). Its weights and MERT-v2-FullSong's are
licensed [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/): for
non-commercial use only, with credit.

## Staging and production

Every change is seen on the staging server before the live site:

1. **Staging**: each push to the branch `staging` deploys the app in `fly.toml` as
   `duet-p8mykg-staging`, https://duet-p8mykg-staging.fly.dev, with its own machine and
   volume (`.github/workflows/staging.yml`). The workflow first runs the gate: `make
   changed` against the commit staging runs now (`GET /v1/deployed`), lint and the tests
   the change can affect but those that compile C++, on three GitHub runners side by side
   (a third of the test files each, shared out by their measured times) and the timing
   tests on a fourth; every test when that commit is not known or the change touches the
   build (`tools/changed_tests.py`). It deploys only if all pass, about five minutes after
   the push. Beside the gate and the deploy, the full check runs on the same commit
   (`ci.yml`: lint, every test with coverage and, only where the change since `main`
   can affect them, the firmware for every board, QEMU and fuzzing; about six minutes), while the change is tried on staging. Before pushing,
   `make precheck` (about a minute) runs lint, the changed test files and those named
   after a changed module, but the browser and timing tests; the gate is the real check.
2. **Production**: once the change is approved on staging, its full check has passed and
   a code review of everything since `main` has its findings fixed, the same commit is
   pushed to `main`. Main takes no other commit: its branch rule requires staging's one
   result on it (`staged`: the gate, the deploy and its site check, and the full check), so `main` only ever holds code that passed everything.
   `.github/workflows/production.yml` then deploys the live site, `duet-p8mykg`,
   https://duet-p8mykg.fly.dev, in about two minutes.

After each deploy, `tools/smoke.py` checks that the site runs the commit just deployed,
that its rig answers, and plays one system-check scenario on it; a failure fails the
run, and so does a restart of the site's server during the check (`started` in
`GET /v1/deployed` changed), which stops the rig under it. Both use the same transcription service. Each page's status bar shows the commit
its server runs (`GET /v1/deployed`).

One-time setup, in the browser:

1. The repository secret `FLY_API_TOKEN` is the one the transcription service uses
   ([below](#the-transcription-service-on-fly)). The staging app is made once, in the
   live site's organisation: `flyctl apps create duet-p8mykg-staging --org <the live
   app's organisation>`.
2. For ChatGPT on staging: in the Fly dashboard, open `duet-p8mykg-staging`, then
   **Secrets**, and add `CHATGPT_Midi_Converter` with an OpenAI key of its
   own, from a project with a spending limit.
   Without it, staging arranges by the rules and says so.
3. Main's branch rule (repository **Settings → Branches**, or the API): the check
   `staged` (staging's one result: its gate, deploy and site check, and the full check
   passed) is required, for administrators too.
4. The live site is deployed by `production.yml` only: in the Fly dashboard, the app
   `duet-p8mykg` has no GitHub connection deploying it on its own (it would deploy
   without the check that the site then runs the commit). Left on, it deploys each push
   to `main` too, beside `production.yml`, and its machine update can land while the
   check plays: the smoke check then says the site restarted during the check (the
   GitHub check run "Fly.io" on a `main` commit shows it is on).

## The transcription service on Fly

The live site's server (`fly.toml`, a 2 GB machine) does not run SheetSage2 itself: it
sends each recording to the transcription service, a second Fly app
(`fly.transcriber.toml`, `Dockerfile.transcriber`) on a performance-4x machine with
8 GB, reached at `DUET_TRANSCRIBER_URL` (set in `fly.toml`) over Fly's private network
(Flycast) and never from the internet. Fly starts its machine when a recording comes, in
a few seconds, and stops it once none has come for a few minutes. The image holds the
weights, so a start downloads nothing.

It is billed only while it runs: about $0.004 a song (a minute of the machine), plus
about $1–1.5 a month for its stopped machine's disk.

One-time setup, all in the browser:

1. In the Fly dashboard, open the organisation that runs `duet-p8mykg`, then **Tokens**,
   and create an organisation token (name it, for example, `github-transcriber`). Copy
   it: it is shown once.
2. On GitHub, in the repository's **Settings → Secrets and variables → Actions**, add a
   repository secret named `FLY_API_TOKEN` with that token.
3. In the repository's **Actions** tab, open **Transcription service** and choose **Run
   workflow** on `main`. It creates the app `duet-p8mykg-transcriber` in the Hub's
   organisation, gives it a private Flycast address (and releases any public one), and
   deploys it as one machine. The first build takes a while: the image holds the
   weights, 2.6 GB.

From then on the workflow deploys it on each push to main that changes what its image
holds, once the commit has passed on staging (`.github/workflows/transcriber.yml`). One
refused as not staged is not tried again by itself: run the workflow by hand on `main`
once it is staged.

The Hub's `DUET_TRANSCRIBER_URL` is in `fly.toml` (`http://duet-p8mykg-transcriber.flycast`).
To check that it works, add a short recording on the live site's Play page ("Add a
song"): the first one waits a few seconds for the machine to start.

The same from a terminal, with `flyctl` signed in to that organisation:

```bash
fly apps create duet-p8mykg-transcriber
fly ips allocate-v6 --private -a duet-p8mykg-transcriber
fly deploy -c fly.transcriber.toml --no-public-ips --ha=false
```

and a check that the Hub reaches the service (it starts it):

```bash
fly ssh console -a duet-p8mykg -C "/app/.venv/bin/python -c \"import httpx; print(httpx.get('http://duet-p8mykg-transcriber.flycast/v1/health', timeout=60).text)\""
```

Until the service is set up, a recording added on the Play page ("Load a song") is not
added, and the page says that the transcription service cannot be reached.

The service runs anywhere Docker does:

```bash
docker build -f Dockerfile.transcriber -t duet-transcriber .
docker run -p 8080:8080 duet-transcriber
DUET_TRANSCRIBER_URL=http://127.0.0.1:8080 make serve
```

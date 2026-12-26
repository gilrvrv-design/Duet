# Working on Duet

Read first by every Claude session. The docs say how the system works (README.md,
docs/); this file says how to work on it.

## Shipping a change

1. Commit after each step, on the session's working branch. While working, run
   `make precheck`: lint, the changed test files and those named after a changed module,
   no browser or timing tests, about a minute; the gate on staging is the real check (run
   a page's browser tests by name when changing it). Keep one heavy job (a full suite,
   firmware builds) at a time on this machine: it has 4 cores, and the timing tests fail
   when it is busy.
2. **Staging first**: once `make precheck` passes, push the commit to the branch `staging`.
   GitHub runs the gate there (`make changed` against the commit staging runs: the tests
   the change can affect, on three runners side by side and the timing tests on a fourth;
   everything when the build changed) and deploys
   https://duet-p8mykg-staging.fly.dev only if it passes, in about five minutes in all
   (`.github/workflows/staging.yml`); beside the gate and the deploy, the full check
   (`ci.yml`, about six minutes) runs on the same commit. Check the gate's and deploy's results (check runs
   on the commit) before telling the user it is on staging.
3. **Production only when approved**: push the commit that is on staging to `main` only
   after the user has approved it there and `/code-review` has reviewed everything since
   `main` (`origin/main...HEAD`), its findings fixed or reported to the user as skipped.
   Main's branch rule refuses a commit whose gate and full check have not passed, so
   `main` only holds code that passed everything; a push then deploys the live site,
   https://duet-p8mykg.fly.dev, in about two minutes (`.github/workflows/production.yml`).
   Check that run's result before telling the user it is live.
4. After each deploy, `tools/smoke.py` checks the site runs that commit and plays one
   system-check scenario. `GET /v1/deployed` (and every page's status bar) shows the
   commit a server runs.

Steps are in docs/cli.md#staging-and-production.

## The system

A person plays the piano part of a duet while a robot plays a bottle xylophone. The
**Hub** (Python, `src/duet/`, FastAPI) turns songs (MIDI, recordings, ChatGPT
arrangements) into duets, checks and repairs them for the rig, plans them and conducts a
practice. The **rig** is an ESP32 (C++, `firmware/`) that moves a carriage and strikes
bottles; the piano board lights the keys and listens. The live site runs the Hub with a
simulated rig on Fly; recordings go to a transcription service (SheetSage2) on a second
Fly app.

Read before changing a part:

| What | Where |
|---|---|
| The big picture, components and their contracts, where each runs | docs/architecture.md |
| One package per component, and which may import which (enforced by tests/test_architecture.py) | docs/modules.md |
| The song format, check → repair → plan, the conductor, jobs, time | docs/internals.md |
| Every route, setting and requirement (the spec; tests/test_docs.py checks its route table against the server) | docs/backend-functional-spec.md |
| Hub ↔ rig messages; the rig's own HTTP API | docs/device-protocol.md, docs/device-api.md |
| Settings (environment variables) | docs/configuration.md |
| How it is tested, and the stand-ins for hardware | docs/testing.md |
| Arranging: rules and ChatGPT | docs/design/arranging.md |
| The firmware, its boards, QEMU | firmware/README.md, firmware/QEMU.md |
| The KeyGlow Dock: the printed casing under the piano rig's keyboard (CAD scripts, print files) | hardware/keyglow-dock/README.md |

Packages in `src/duet/`: `music` and `instruments` (the shared vocabulary: pitches,
songs, instrument profiles); `orchestrator` (feasibility, difficulty, repair, plans);
`songwriter` (MIDI, recordings, ChatGPT composing and arranging); `conductor`
(performing live); `listener` (hearing the pianist); `teacher` (grading, lessons);
`repertoire` (storage); `rig_sim` (the simulated rig, the firmware lab); `studio` (the
API, its pages, the CLI).

## How the code is written

The Pragmatic Programmer, applied:

- **DRY: each piece of knowledge in one place.** Numbers come from the instrument
  profiles and the code that uses them (the prompts, the How-it-works page and the docs
  read them, never copy them). Shared page code is one file (`piano.js`, `calls.js`,
  `kept.js`, `sound.js`, `lab_style.html`) put in by placeholders; the Play and
  Microphone pages' scripts are split by concern in `studio/api/play/` and `mic/`.
- **One function does one thing**, named for what it gives (`tune_kept`, `clashes`,
  `rig_robot`). Long functions are split.
- **Good abstractions over shortcuts**: a composer is anything with `write(system,
  messages)`; transcribers, arrangers and links are swappable, so tests use fakes.
- **No defensive programming**: no checks for what cannot happen; errors are raised
  where they are known, as one error model per layer (API: `Problem` codes in
  `duet/errors.py`, answered as RFC 9457).
- **Docstrings say what a thing is or gives, in plain words**, and comments say why.
- **Tests with every change**: unit and property tests, browser tests (Playwright) for
  pages, conformance tests between the firmware and the Python simulator. No test calls
  a paid API (recorded or scripted replies). A new route goes in the spec's route table.

## Rules

- Never commit secrets. `secrets.h` stays gitignored. Never put the home Wi-Fi password
  in the repository: it keeps the placeholder.
- No model identifiers in commits, code comments or PRs (the configurable default model
  setting in code is fine). Commit messages end with the session's attribution lines.
- The site and the docs use a neutral voice, never "you". Use they/them for people.
- The bench wiring is fixed: never suggest rewiring; change the code instead. The bottle
  rig's bench has no microphone wired; the piano rig's SP805E has one built in, and it has
  heard a real piano. Never say something works on hardware unless it was run on
  hardware.
- Arduino sketches: each change gets a new sketch name and a top line saying what
  changed, given as one `cpp` block (the user uses the Arduino IDE).
- Do not change the xylophone code when working on the piano board (SP805E).
- No copyrighted recordings from the web; use public-domain material.
- The user is often on a phone: keep answers short; do not ask questions unless truly
  blocked.

## Open items

- Main's branch rule (require `staged`, admins included; docs/cli.md one-time setup 3)
  is not set yet: until it is, check that the commit's `staged` check run succeeded
  before pushing `main`.
- Fly's own GitHub connection for `duet-p8mykg` should be off (Fly dashboard → the app →
  its GitHub deploys): `main` holds only checked code, but Fly's own deploy skips the
  check that the site then runs it. Not yet confirmed by the user.
- Firmware, for later: the bottle rig giving its own numbers when asked (`describe`,
  docs/device-protocol.md). The Hub is ready for it and uses the profile file's numbers
  until then. To do: write it in the firmware (a first version is in the history, commit
  a5d90d4), flash the bottle rig and check it on hardware, then measure its carriage and
  store the measured numbers on the rig. The piano board needs no update.
- Bug, firmware: the bottle rig's distance sensor should find the bottles, and does not. It
  only refuses a strike where it sees none (`OFF_BOTTLE`, `DUET_BOTTLE_SENSOR` builds). To
  do: after homing, sweep the rail, take each bottle's position from the sensor, check
  there are as many as the profile has, and play by those positions (they are what the rig
  would give in `describe`, above). Check it on hardware.
- ChatGPT's arranging words are being tuned in the arrange lab (`/v1/arrange-lab`,
  docs/design/arranging.md step 6). The target is the duet ChatGPT wrote in the chat
  test, which sounds best: piano carries the tune over both hands across the keyboard,
  bottles a varied second voice. Words that win go into `prompts.STYLE` and
  `arranging.ARRANGING`, then through staging to main.

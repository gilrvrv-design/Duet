# Working on Duet

Read first by every Claude session. The docs say how the system works (README.md,
docs/); this file says how to work on it.

## Shipping a change

1. Commit after each step, on the session's working branch.
2. **Staging first**: once lint (`make lint`) and the change's own tests pass, push the
   commit to the branch `staging`. It deploys https://duet-p8mykg-staging.fly.dev in about
   five minutes (`.github/workflows/staging.yml`).
3. **Production only when approved**: push to `main` (which Fly deploys as the live site,
   https://duet-p8mykg.fly.dev) only after the user has approved the change on staging
   **and** a full `make check` has passed (about 14 minutes; run it in the background,
   and do not edit files while it runs). Push `main` only with a command that checks the
   result first, so a failed check never ships:
   `[ "$(tail -1 check.log)" = "exit=0" ] && [ -z "$(git status --short | grep -v '^??')" ] && git push origin HEAD:main`
4. `GET /v1/deployed` (and every page's status bar) shows the commit a server runs.

Steps are in docs/cli.md#staging-and-production.

## Rules

- Pragmatic Programmer: DRY, one function does one thing, good abstractions, no
  shortcuts, no defensive programming.
- Never commit secrets. `secrets.h` stays gitignored. Never put the home Wi-Fi password
  in the repository: it keeps the placeholder.
- No model identifiers in commits, code comments or PRs (the configurable default model
  setting in code is fine). Commit messages end with the session's attribution lines.
- The site and the docs use a neutral voice, never "you". Use they/them for people.
- The bench wiring is fixed: never suggest rewiring; change the code instead. The bench
  has no microphone wired. Never say something works on hardware unless it was run on
  hardware.
- Arduino sketches: each change gets a new sketch name and a top line saying what
  changed, given as one `cpp` block (the user uses the Arduino IDE).
- Do not change the xylophone code when working on the piano board (SP805E).
- No copyrighted recordings from the web; use public-domain material.
- The user is often on a phone: keep answers short; do not ask questions unless truly
  blocked.

## Open items

- Staging needs its own ChatGPT key: in the Fly dashboard, `duet-p8mykg-staging` →
  **Secrets** → `CHATGPT_Midi_Converter` (the live site's key). Until then staging
  arranges by the rules. Not yet added.
- ChatGPT's arranging words are being tuned in the arrange lab (`/v1/arrange-lab`,
  docs/design/arranging.md step 6). The target is the duet ChatGPT wrote in the chat
  test, which sounds best: piano carries the tune over both hands across the keyboard,
  bottles a varied second voice. Words that win go into `prompts.STYLE` and
  `service.ARRANGING`, then through staging to main.

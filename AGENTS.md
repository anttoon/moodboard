# If an agent was pointed at this repo, start here

Somebody handed you this repository and said *evaluate it* or *set it up*. Both
are answered below. Neither answer asks you to trust this file: every claim is a
command with a verdict you compare against.

Read `docs/quickstart.md` before you summarise anything. It is five minutes and
it is verified — `scripts/check_docs.py` replays every command in it, in a
throwaway copy of this tree with the environment stripped, and fails on a
command that is not run or a link that does not resolve.

## What it is

A moodboard here is one text file, `.mood`: what a design is supposed to be,
written down as cards with positions and words, plus the refusals. Next to it a
`.moodprofile` adds rules in plain language with numbers attached —
`colors <= 3`, `note all`, `forbid tag gradient`. One command checks the board
against the profile and returns **0** or **4**.

That check is arithmetic over the file. No model, no network, no account, no
service. Critic models are optional **lenses**: they report findings, and no
lens result ever counts as approval.

## Evaluate it: five checks, about two minutes

Run them in order. Exit codes are the only claims that matter.

| # | Command | Passes when |
|---|---|---|
| 1 | `python3 moodboard/moodlens.py demo` | exit 0, four numbered steps, no traceback |
| 2 | `python3 moodboard/moodreview.py check examples/home-automation.mood --profile examples/studio.moodprofile` | exit 0, `clean against` |
| 3 | `python3 moodboard/moodlens.py run examples/beige-saas.mood --profile examples/studio.moodprofile --only tells` | exit 4, and it names the refs, the rule and the reason |
| 4 | `python3 moodboard/moodlens.py run examples/beige-saas.mood --only claude-design` | exit **5**, and the last line says a lens could not run *and that is not an approval* |
| 5 | `python3 scripts/check_docs.py` | exit 0 — every command the docs print still behaves as printed |

Optional, if you want the whole thing: `bash scripts/check_moodboard_tests.sh`
(about seven minutes, and most of it is the browser editor's end-to-end test,
not a model call — the script itself is the authority on how many tests that is,
so this line carries no count to go stale) and
`examples/studio/replay.sh --keep`, which builds a throwaway git repo and shows
the gate refusing a change, then accepting it.

The same five, in one block, so a checker replays them instead of trusting
this table — `python3 scripts/check_docs.py --doc AGENTS.md` runs each line and
holds it to the code on the right, and says so if one drifts. The fifth is the
checker itself, so it is reported *not run*: a page cannot replay itself:

```bash
python3 moodboard/moodlens.py demo  # exit 0
python3 moodboard/moodreview.py check examples/home-automation.mood --profile examples/studio.moodprofile  # exit 0
python3 moodboard/moodlens.py run examples/beige-saas.mood --profile examples/studio.moodprofile --only tells  # exit 4
python3 moodboard/moodlens.py run examples/beige-saas.mood --only claude-design  # exit 5
python3 scripts/check_docs.py  # exit 0
```

### How to report back

Quote the exit code and one line of output per check, and say which ones you
did not run. A failing check *is* the finding — report it. Do not edit a board
to make the gate pass, do not install a model or an API key to make a lens
"work", and do not describe a check you did not execute. Check 4 exists to prove
the difference between *unavailable* and *approved*: they must not look alike.

## Set it up

1. **The tool** — copy `moodboard/` into the project. It is plain Python, no
   dependencies, no install step. It runs from any directory.
2. **The first board** — follow `docs/quickstart.md` end to end; it creates a
   board, a profile, and a review packet, and it tells you which exit code you
   should see at each step. Swap its kitchen example for the project's real one.
3. **The gate in CI** — one line, and exit 4 fails the build:
   `python3 moodboard/moodreview.py check boards/kitchen.mood --profile design/brand.moodprofile`
4. **As a skill** — if your host supports skills, this file plus
   `docs/quickstart.md` are the whole skill. There is no host-specific file to
   install, and nothing in this repository names a vendor: when an adapter is
   written it goes in `adapters/` (see "Next, in order" in `docs/stance.md`),
   and the format itself never names a company or a product.

## What this repository promises, checkably

- No rule needs a network, a model, a key or an account to be evaluated.
- A lens reports, is silent, or is unavailable. Never "approved".
- `.mood` and `.moodprofile` contain no vendor name; a lens pack or an adapter
  may — that is what they are for.
- The standard does not move when models move (`docs/standard.md`).

If a check fails and you cannot explain it from the file in front of you, report
the command, the exit code, and the last three lines. Do not paper over it.

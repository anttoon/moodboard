# Provenance — the studio review fixtures

These files are a frozen copy of the demo repository that builds the review
packets in `docs/board-review/`. They are test data: they must not change,
because the packaging tests and the docs quote their findings.

| fixture | what it is |
|---|---|
| `main.mood` | `main` at the start of the demo — the board as it ships |
| `red.mood` | the commit on `feat/headline-depth` that the profile rejects (3 findings) |
| `green.mood` | the same branch after the fix (0 findings; byte-identical to `main.mood`) |
| `brand.moodprofile` | `design/brand.moodprofile` at that commit — seven rules |

Source: the throwaway repository built by `examples/studio/replay.sh`,
snapshotted 2026-12-01 from `git show main:boards/invitation.mood`,
`git show feat/headline-depth:boards/invitation.mood` and the fix commit on the
same branch.

To regenerate, run `zsh examples/studio/replay.sh` and copy the files it leaves
in its temp directory — but a fixture that changes silently is a broken test, so
if the replay produces different bytes, say so instead of copying.

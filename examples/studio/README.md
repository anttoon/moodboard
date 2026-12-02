# The studio example

Two things live here: a script that builds the whole review story from nothing,
and the boards the published walkthrough was made from.

## Run it

```bash
examples/studio/replay.sh --keep
```

Needs `python3` and `git`. It creates a throwaway repository, writes
`design/brand.moodprofile`, commits a board to `main`, makes a change on
`feat/headline-depth` that the profile rejects, fixes it, and renders both
review packets. `--keep` leaves the temp directory so you can read the packets;
without it the directory is deleted.

Expected shape of the run:

```text
feat/headline-depth, before the fix (expect exit 4)   → 3 findings
feat/headline-depth, after the fix  (expect exit 0)   → clean
out/1-changes-requested.html                          → the "before" packet
out/2-approved.html                                   → the "after" packet
```

The two published packets in `docs/board-review/` were produced by this script.
If they ever disagree with it, the script is right and the packets are stale.

## Files

| File | What it is |
| --- | --- |
| `replay.sh` | the whole story, idempotent, no network |
| `boards/doser.mood` | a board for a physical product: printed shell, turned dial, BOM |
| `design/hardware.moodprofile` | the constraints that board is held to |
| `../../tests/fixtures/studio/` | frozen copies of the demo boards, with `PROVENANCE.md` |

## The boards are text-only on purpose

`boards/doser.mood` has no image files beside it: its `text` refs quote photographs
of real objects ("photo: chrome doser on a café counter…"). That keeps the
example runnable anywhere and keeps the repository free of other people's
pictures. In a real project those would be `img` refs pointing at `media/`, with
the same notes.

## Read next

- `docs/quickstart.md` — the five-minute path.
- `docs/hardware.md` — why a physical product needs different evidence.
- `docs/profiles.md` — the rule language and the reviewer contract.

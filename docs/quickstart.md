# Five minutes, one board, one honest review

You need `python3` and nothing else. No account, no service, no build step.

Run every command below **from the root of a clone of this repo**. The paths are
relative to that root (`moodboard/moodfmt.py`, `design/`, `board.mood`); a shell
anywhere else fails with `can't open file '.../moodboard/moodfmt.py'`. The board
you write is an ordinary file and can live wherever you point `--out`.
`python3 scripts/check_docs.py` replays this page inside a throwaway copy of the
tree, so it proves the commands still run from that root.

## 1. Make a board

```bash
mkdir -p design
python3 moodboard/moodfmt.py new invitation \
  --title "Kitchen — the wall behind the stove" \
  --scope "feature kitchen/wall" \
  --intent "warm, quiet, nothing that dates" \
  --out board.mood
```

`board.mood` is now the only file that matters. Open it in any editor: it is
text, one reference per line.

## 2. Put something in it

```bash
python3 moodboard/moodfmt.py add board.mood \
  r1 color 0,0 420x280 "#EFE6D8" \
  --note "the paper I keep coming back to" --by human --tags ground

python3 moodboard/moodfmt.py add board.mood \
  r2 color 440,0 420x280 "#2B2B28" \
  --note "ink, not black — it goes brown against the plaster" --by human --tags ink

python3 moodboard/moodfmt.py add board.mood \
  r3 text 0,320 420x120 "plaster, not paint; the light falls before it hits the tile" \
  --by llm --tags material

python3 moodboard/moodfmt.py add board.mood \
  r4 text 440,320 860x120 "no confetti, no balloon type, no stock kitchen" \
  --by human --tags anti
```

Four kinds carry almost everything: `img` (a file or URL), `color`, `text` (a
sentence in the note), `url`. The note is not decoration — it is the part a
builder can act on. "Warm" is not a note. "Warm paper, a shade deeper, flat —
never a wash" is.

One card can also carry your words about part of it. A box is a flag, not a
point — it is written before the note, in permille of the picture:

```bash
python3 moodboard/moodfmt.py annot board.mood a1 r2 --box 40,60,280,180 \
  --note "the ink should go brown against plaster, never blue-grey"
```

An id that already exists is never overwritten quietly. `annot` refuses it and
names both ways out — `--replace` to rewrite the words, `unannot` to remove the
annotation and leave the card alone:

```bash
python3 moodboard/moodfmt.py annot board.mood a1 r2 --box 40,60,280,180 \
  --note "the ink should go brown, never blue-grey" --replace
python3 moodboard/moodfmt.py unannot board.mood a1
```

## 3. Look at it

```bash
python3 moodboard/moodview.py board.mood -o board.html
```

Open `board.html` in a browser. One self-contained file, no network, no fonts to
download: send it to anyone.

## 4. Write down what "good" means

Save this as `design/brand.moodprofile`:

```bash
cat > design/brand.moodprofile <<'EOF'
.moodprofile kitchen@1

[require]
note      all      "a ref without words is a picture"
refs      >= 4     "four cards is the floor for a decision"
colors    <= 2     "this wall has paper and ink, nothing else"
by.human  >= 2     "at least two refs are mine, not the model's"

[forbid]
tag       gradient "the 2021 tell; we ship flat colour"
brief     elegant  "a word that means nothing to a builder"
EOF
```

Rules are counted, not argued. `note all` means every ref needs words.
`forbid tag gradient` fails any ref carrying that tag. The profile is a file in
your repo, versioned next to the board it judges.

## 5. Check it

```bash
python3 moodboard/moodreview.py check board.mood --profile design/brand.moodprofile
echo $?     # 0 clean · 2 unparseable · 4 breaks the profile
```

Exit 4 is not a style opinion. It names the line and the rule:

```bash
python3 moodboard/moodfmt.py add board.mood \
  r5 color 900,0 200x200 "#C4703F" \
  --note "a gradient, why not" --by llm --tags gradient
python3 moodboard/moodreview.py check board.mood --profile design/brand.moodprofile
echo $?     # 4 — forbid tag gradient [r5]
```

```bash
python3 moodboard/moodfmt.py rm board.mood r5
python3 moodboard/moodreview.py check board.mood --profile design/brand.moodprofile
echo $?     # 0 — clean again
```

That is the whole gate: text in, a number out, no model and no network in the
path.

## 6. Review a change

A review compares two versions of the board and speaks in the formats your tools
already understand:

```bash
cp board.mood main.mood

# the comment a pull request carries
python3 moodboard/moodreview.py review --new board.mood --old main.mood \
  --profile design/brand.moodprofile --file boards/kitchen.mood --format markdown

# the JSON a bot posts: verdict + one inline comment per finding
python3 moodboard/moodreview.py review --new board.mood --old main.mood \
  --profile design/brand.moodprofile --file boards/kitchen.mood --format github

# the page a human reads: both boards side by side, findings on the diff
python3 moodboard/moodreview.py packet main.mood board.mood \
  --profile design/brand.moodprofile --file boards/kitchen.mood -o packet.html
```

`--file` is the path the review *claims* the board will have in your repo, so a
pull-request comment lands on the right line.

## 7. Watch the whole story

```bash
python3 moodboard/moodlens.py demo
```

Four steps in one command: two boards, the tells lens, a model critic, and a
pack that cannot run here — including what the report says when it cannot.

With git in it, there is also a scripted run — a board committed, a change the
profile rejects, the fix, both packets:

```bash
examples/studio/replay.sh --keep
```

It builds a throwaway repository, so it needs `git`. Read
`examples/studio/README.md` for what each step is asserting.

## Where to go next

- **`docs/hardware.md`** — the same board for a physical product, where process,
  tolerance and budget do the work a palette does on a page.
- **`docs/standard.md`** — why the board is a file and not a chat message.
- **`docs/profiles.md`** — the rule language, the CI gate, the reviewer contract.
- **`docs/workflows.md`** — discovery → review → build, and how a model is kept
  inside the budget.
- **`docs/glossary.md`** — every word used above, defined once.

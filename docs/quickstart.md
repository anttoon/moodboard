# Five minutes, one board, one honest review

You need `python3` and nothing else. No account, no service, no build step.

## 1. Make a board

```bash
python3 moodboard/moodfmt.py new invitation \
  --title "Kitchen — the wall behind the stove" \
  --scope feature kitchen/wall \
  --intent "warm, quiet, nothing that dates" \
  --out board.mood
```

`board.mood` is now the only file that matters. Open it in any editor: it is
text, one reference per line.

## 2. Put something in it

```bash
python3 moodboard/moodfmt.py add board.mood \
  r1 img 0,0 420x280 media/wall.jpg 1600x1200 \
  --note "plaster, not paint; the light falls before it hits the tile" --by human --tags material

python3 moodboard/moodfmt.py add board.mood \
  r2 color 440,0 420x280 "#EFE6D8" \
  --note "the paper I keep coming back to" --by llm --tags ground
```

Four kinds carry almost everything: `img` (a file or URL), `color`, `text` (a
sentence in the note), `url`. The note is not decoration — it is the part a
builder can act on. "Warm" is not a note. "Warm paper, a shade deeper, flat —
never a wash" is.

## 3. Look at it

```bash
python3 moodboard/moodview.py board.mood -o board.html
open board.html
```

One self-contained file. Send it to anyone; it works offline.

## 4. Write down what "good" means

Save this as `design/brand.moodprofile`:

```
.moodprofile brand@1

[require]
note      all       "a ref without words is a picture"
refs      >= 6      "six cards is the floor for a decision"
colors    <= 3      "a palette is three colours"

[forbid]
tag       gradient  "the 2021 tell; we ship flat colour"
brief     elegant   "a word that means nothing to a builder"
```

Rules are counted, not argued. `note all` means every ref and every group needs
words. `forbid tag gradient` fails any ref carrying that tag.

## 5. Check it

```bash
python3 moodboard/moodreview.py check board.mood --profile design/brand.moodprofile
echo $?     # 0 clean · 2 unparseable · 4 breaks the profile
```

Every finding names the line that caused it:

```
board.mood:12: forbid tag gradient [r2] r2 is tagged 'gradient' — the 2021 tell; we ship flat colour
```

## 6. Review a change

A review compares two versions of the board and speaks in the formats your
tools already understand:

```bash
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

`--format json` gives the whole review as data — verdict, findings with line
numbers, structural changes, the rules applied and why each exists.

## 7. Replay the whole story

```bash
examples/studio/replay.sh --keep
```

It builds a repository from nothing, commits a board, makes a change the profile
rejects, fixes it, and writes both packets. Read `examples/studio/README.md`.

## Where to go next

- **`docs/hardware.md`** — the same board for a physical product, where process,
  tolerance and budget do the work a palette does on a page.
- **`docs/standard.md`** — why the board is a file and not a chat message.
- **`docs/profiles.md`** — the rule language, the CI gate, the reviewer contract.
- **`docs/workflows.md`** — discovery → review → build, and how a model is kept
  inside the budget.
- **`docs/glossary.md`** — every word used above, defined once.

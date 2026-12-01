#!/usr/bin/env bash
# Replay the studio review story end to end, in a throwaway repository.
#
#   examples/studio/replay.sh            build two review packets in a temp dir
#   examples/studio/replay.sh --keep     leave the temp dir for inspection
#
# What it does: writes a board and a `.moodprofile`, commits them to `main`,
# makes a change on a branch that the profile rejects, fixes it, and renders the
# two packets a pull request would carry. Nothing outside the temp dir is
# touched, and it needs nothing but python3 and git.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd -P)
ROOT=$(cd "$HERE/../.." && pwd -P)
B="$ROOT/moodboard"
KEEP=0
[ "${1:-}" = "--keep" ] && KEEP=1

TMPROOT="${TMPDIR:-/tmp}"
TMPROOT="${TMPROOT%/}"
W=$(mktemp -d "$TMPROOT/moodreview.XXXXXX")
export W
trap '[ "$KEEP" = 1 ] || rm -rf "$W"' EXIT

git init -q -b main "$W"
git -C "$W" config user.email you@example.com
git -C "$W" config user.name "Replay"
mkdir -p "$W/boards" "$W/design" "$W/out"

# --- the rules the board will be judged by ---------------------------------
cat > "$W/design/brand.moodprofile" <<'EOF'
.moodprofile invitation@1
# Reviewed like code, versioned with the branch, applied by `moodreview check`.

[require]
note         all            "a ref without words is a picture"
refs         >= 6           "six cards is the floor for a decision"
colors       <= 3           "a palette is three colours"
tags.anti    >= 1           "say what it must not become"
by.human     >= 2           "at least two refs are theirs, not the model's"

[forbid]
tag          gradient       "the 2021 tell; we ship flat colour"
brief        elegant        "a word that means nothing to a builder"
EOF

# --- v1: the board as it ships ---------------------------------------------
python3 "$B/moodfmt.py" new invitation --title "Inbjudan 75" \
  --scope "one invitation page, phone-first" \
  --intent "an invitation worth sending, with depth behind the type" \
  --out "$W/boards/invitation.mood" --force >/dev/null
add() { python3 "$B/moodfmt.py" add "$W/boards/invitation.mood" "$@" >/dev/null; }
add r1 text  0,0   420x280 -         --note "one sheet, generous margins, nothing to scroll" --by human --tags form
add r2 color 440,0 420x280 "#EFE6D8" --note "warm paper, a shade deeper; flat, never a wash" --by human --tags ground
add r3 text  880,0 420x280 -         --note "serif with a cut edge; no script, no gold" --by llm --tags type
add r4 color 0,300 420x280 "#9E3B2E" --note "the red of an envelope liner, once" --by human --tags accent
add r5 text  440,300 420x280 -       --note "date, place, by when: plain words, big" --by llm --tags copy
add r6 text  880,300 420x280 -       --note "not: foil, confetti, clip-art, anything called elegant" --by human --tags anti
rm -f "$W"/boards/*.bak
git -C "$W" add -A
git -C "$W" commit -qm "board: invitation v1, plus the brand profile"

# --- the change under review ------------------------------------------------
git -C "$W" checkout -qb feat/headline-depth
python3 - "$W" <<'PY'
import sys, pathlib
w = pathlib.Path(sys.argv[1])
p = w / "boards/invitation.mood"
s = p.read_text()
s = s.replace(
    "r2 color @440,0 420x280 #EFE6D8 by=human tags=ground \"warm paper, a shade deeper; flat, never a wash\"",
    "r2 color @440,0 420x280 #E7DFF2 by=llm tags=ground,gradient",
)
s = s.replace(
    "intent an invitation worth sending, with depth behind the type",
    "intent a warm, elegant invitation with depth behind the type",
)
p.write_text(s)
PY
git -C "$W" add -A
git -C "$W" commit -qm "board: cooler paper, a lilac veil, more depth"

echo "=== feat/headline-depth, before the fix (expect exit 4) ==="
python3 "$B/moodreview.py" check "$W/boards/invitation.mood" --profile "$W/design/brand.moodprofile" || true

# --- the fix ----------------------------------------------------------------
python3 - "$W" <<'PY'
import sys, pathlib
w = pathlib.Path(sys.argv[1])
p = w / "boards/invitation.mood"
s = p.read_text()
s = s.replace(
    "r2 color @440,0 420x280 #E7DFF2 by=llm tags=ground,gradient",
    "r2 color @440,0 420x280 #EFE6D8 by=human tags=ground \"warm paper, a shade deeper; flat, never a wash\"",
)
s = s.replace(
    "intent a warm, elegant invitation with depth behind the type",
    "intent an invitation worth sending, with depth behind the type",
)
p.write_text(s)
PY
python3 "$B/moodfmt.py" fmt "$W/boards/invitation.mood" >/dev/null
rm -f "$W"/boards/*.bak
git -C "$W" add -A
git -C "$W" commit -qm "board: warmer paper, flat colour, drop the word"

echo
echo "=== feat/headline-depth, after the fix (expect exit 0) ==="
python3 "$B/moodreview.py" check "$W/boards/invitation.mood" --profile "$W/design/brand.moodprofile"

# --- the two packets --------------------------------------------------------
git -C "$W" show main:boards/invitation.mood > "$W/out/before.mood"
git -C "$W" show 'feat/headline-depth~1:boards/invitation.mood' > "$W/out/red.mood"

echo
echo "=== reviews, one per format ==="
python3 "$B/moodreview.py" review --new "$W/out/red.mood" --old "$W/out/before.mood" \
  --profile "$W/design/brand.moodprofile" --file boards/invitation.mood \
  --branch feat/headline-depth --title "Add depth behind the headline" --format markdown || true

python3 "$B/moodreview.py" packet "$W/out/before.mood" "$W/out/red.mood" \
  --profile "$W/design/brand.moodprofile" --file boards/invitation.mood \
  --branch feat/headline-depth --title "Add depth behind the headline" \
  -o "$W/out/1-changes-requested.html" || true

python3 "$B/moodreview.py" packet "$W/out/red.mood" "$W/boards/invitation.mood" \
  --profile "$W/design/brand.moodprofile" --file boards/invitation.mood \
  --branch feat/headline-depth --title "Follow-up: flat ink, not a gradient" \
  -o "$W/out/2-approved.html" || true

echo
echo "Packets:"
for f in "$W/out"/*.html; do
  printf "  %7s bytes  %s\n" "$(wc -c < "$f" | tr -d ' ')" "$(basename "$f")"
done
if [ "$KEEP" = 1 ]; then
  echo "Kept the throwaway repository at: $W"
else
  echo "Deleted the throwaway repository (rerun with --keep to inspect it)."
fi

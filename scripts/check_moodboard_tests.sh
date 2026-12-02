#!/usr/bin/env bash
# The moodboard test modules, and only those.
#
# Named one module at a time, so a failure points at a file instead of at the
# suite, and a module that stops being collected is visible here. This is the
# set the quality page scores.
#
#   bash scripts/check_moodboard_tests.sh          # quiet
#   bash scripts/check_moodboard_tests.sh -v       # per test
set -euo pipefail
cd "$(dirname "$0")/.."

modules=(
  tests.test_moodfmt
  tests.test_cli_text_refs
  tests.test_moodview
  tests.test_moodreview
  tests.test_moodmerge
  tests.test_check_profile
  tests.test_profile_rules
  tests.test_review_formats
  tests.test_demo
  tests.test_doc_examples
  tests.test_doc_checker
  tests.test_hardware_board
  tests.test_lens_contract
  tests.test_standalone_path
  tests.test_moodboard_tooling
  tests.test_reviewer_contract
  tests.test_work_spine
  tests.test_editor_e2e
)

# This list is the one place a runner can go quietly stale. In the published
# tree nothing else belongs in tests/, so a module that is here but unnamed is a
# module this runner would skip while `unittest discover` ran it — two different
# greens from one clone. In the source tree the extra modules are private to
# mia-hermes and never ship, which is why the publisher's own list, not this
# directory, decides what arrives.
if [[ ! -f scripts/publish_moodboard.py ]]; then
  for file in tests/test_*.py; do
    module="tests.$(basename "$file" .py)"
    case " ${modules[*]} " in
      *" $module "*) ;;
      *) echo "scripts/check_moodboard_tests.sh: $file is in this tree but not in this runner — add it, or discover and this script disagree." >&2
         exit 1 ;;
    esac
  done
fi

exec python3 -m unittest "${modules[@]}" "$@"

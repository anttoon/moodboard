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

exec python3 -m unittest \
  tests.test_moodfmt \
  tests.test_cli_text_refs \
  tests.test_moodview \
  tests.test_moodreview \
  tests.test_moodmerge \
  tests.test_check_profile \
  tests.test_profile_rules \
  tests.test_review_formats \
  tests.test_demo \
  tests.test_doc_examples \
  tests.test_doc_checker \
  tests.test_hardware_board \
  tests.test_lens_contract \
  tests.test_standalone_path \
  tests.test_moodboard_tooling \
  tests.test_reviewer_contract \
  tests.test_work_spine \
  tests.test_editor_e2e \
  "$@"

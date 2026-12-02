#!/usr/bin/env bash
# The moodboard test modules, and only those.
#
# `python3 -m unittest discover -s tests` also picks up the Mia plugin suites,
# which talk to Ollama, the gateway and the gaming PC. Those failures say
# nothing about the board, and their runtime buries the ones that do. This is
# the set the quality page scores.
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

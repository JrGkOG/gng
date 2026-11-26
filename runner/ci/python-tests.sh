#!/usr/bin/env bash
set -euo pipefail

requirements=(-r runner/requirements.txt)
for file in deploy/requirements.txt sample_service/requirements.txt flagsmith_integration/requirements-dev.txt; do
  if [[ -f "$file" ]]; then requirements+=(-r "$file"); fi
done

extra_suites=()
for suite in tests/service tests/reducer tests/experiments; do
  if find "$suite" -name 'test_*.py' -print -quit | grep -q .; then extra_suites+=("$suite"); fi
done

if (( ${#extra_suites[@]} )); then requirements+=('pytest==9.2.0'); fi
python -m pip install "${requirements[@]}"
python -m unittest discover -s tests/runner -v
if (( ${#extra_suites[@]} )); then python -m pytest -q "${extra_suites[@]}"; fi

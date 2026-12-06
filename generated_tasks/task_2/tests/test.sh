#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
cd /app
if pytest -q -o markers=requirement /tests/test_*.py; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi

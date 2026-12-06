#!/bin/bash
set -euo pipefail
cd /app
git apply --ignore-whitespace /solution/solution.patch

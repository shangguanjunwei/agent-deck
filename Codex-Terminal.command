#!/bin/sh
set -eu
cd "$(dirname "$0")/app"
export PYTHONUTF8=1
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v python3 >/dev/null 2>&1; then
  echo "需要 Python 3.9 或更高版本。"
  exit 1
fi
exec python3 -IB -X utf8 terminal.py --pick -C "$HOME" "$@"

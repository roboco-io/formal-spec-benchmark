#!/usr/bin/env bash
# Install the EXP-003 checkers that are missing (user-level only) and print versions.
set -euo pipefail
ALLOY_VERSION=6.2.0
ALLOY_JAR="$HOME/.local/share/alloy/alloy.jar"

command -v tlc >/dev/null || { echo "tlc is not on PATH" >&2; exit 1; }
command -v z3 >/dev/null || brew install z3
if ! command -v quint >/dev/null; then
  npm install -g @informalsystems/quint
  # npm under asdf needs a reshim before the new command is visible
  if command -v asdf >/dev/null; then asdf reshim nodejs; fi
fi
[ -x "$HOME/.dotnet/tools/p" ] || dotnet tool install --global P
if [ ! -s "$ALLOY_JAR" ]; then
  mkdir -p "$(dirname "$ALLOY_JAR")"
  curl -fsSL -o "$ALLOY_JAR.part" \
    "https://github.com/AlloyTools/org.alloytools.alloy/releases/download/v$ALLOY_VERSION/org.alloytools.alloy.dist.jar"
  mv "$ALLOY_JAR.part" "$ALLOY_JAR"
fi

python3 "$(dirname "$0")/tools.py"

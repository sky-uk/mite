#!/bin/bash

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV=/tmp/mite-bare

echo "##### Core-only install check #####"

# Remove any existing virtual environment to start fresh
rm -rf "$VENV"
python3 -m venv "$VENV" || exit 1

# Install the project in a fresh virtual environment with only core dependencies
if ! "$VENV/bin/pip" install --quiet "$REPO_ROOT"; then
    echo "FAIL: pip install . failed with only [project].dependencies declared" >&2
    exit 1
fi

# Verify that the installed mite command works as expected
if ! "$VENV/bin/mite" --help >/dev/null; then
    echo "FAIL: mite --help failed on a core-only install" >&2
    exit 1
fi

# mite_convert is a plugin command that needs jinja2, which Flask installs.
# A plain install must therefore list the command and convert a HAR. The
# fixture comes from the repo checkout, not from the installed wheel.
if ! "$VENV/bin/mite" --help | grep -q '^    convert '; then
    echo "FAIL: mite --help does not list convert on a core-only install" >&2
    exit 1
fi

tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
if ! "$VENV/bin/mite" convert --allow-host=api.shop.example \
    "$REPO_ROOT/test/har/sample.har" "$tmp/journey.py"; then
    echo "FAIL: mite convert failed on a core-only install" >&2
    exit 1
fi
if [ ! -f "$tmp/journey.py" ]; then
    echo "FAIL: mite convert wrote no file on a core-only install" >&2
    exit 1
fi
if ! "$VENV/bin/python" -m py_compile "$tmp/journey.py"; then
    echo "FAIL: the file mite convert wrote does not compile" >&2
    exit 1
fi

# Verify stats loading doesn't crash. Integration processors needing a
# missing extra (httpperf, aiokafka, etc.) are EXPECTED to log a warning and
# be skipped here — assert non-empty, not that every processor loaded.
if ! "$VENV/bin/python" -c '
from mite.stats import load_stats_entry_points as f
assert f(), "no stats processors loaded"
'; then
    echo "FAIL: load_stats_entry_points() failed on a core-only install" >&2
    exit 1
fi

echo "Core-only install check passed"

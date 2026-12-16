#!/bin/sh
set -eu
CDPATH='' cd -- "$(dirname -- "$0")/.."
command -v uv >/dev/null || { echo 'Please install uv first.' >&2; exit 1; }
python=trainer/.venv/bin/python
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) python=trainer/.venv/Scripts/python.exe ;;
esac
if [ ! -x "$python" ]; then uv venv --python 3.12 trainer/.venv; fi
exec "$python" -B -m trainer.src.cli "$@"

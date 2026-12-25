#!/bin/sh
set -eu
CDPATH='' cd -- "$(dirname -- "$0")"

if ! uv --version >/dev/null 2>&1; then
    echo 'uv is required. Install uv and run this script again.' >&2
    exit 1
fi

if [ ! -e .venv ]; then
    echo 'Creating the Python 3.12 virtual environment...'
    uv venv --python 3.12 .venv
fi
export VIRTUAL_ENV="$PWD/.venv"
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) bin_dir="$VIRTUAL_ENV/Scripts"; python="$bin_dir/python.exe" ;;
    *) bin_dir="$VIRTUAL_ENV/bin"; python="$bin_dir/python" ;;
esac
export PATH="$bin_dir:$PATH"
if [ ! -x "$python" ]; then
    echo "No executable Python found at $python. Check the existing .venv." >&2
    exit 1
fi
"$python" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 'Expected Python 3.12 in .venv.')"

echo 'Installing and checking backend dependencies...'
uv pip install --python "$python" -r requirements.txt -c requirements.lock
uv pip check --python "$python"
exec "$python" -m server.main --build-dashboard

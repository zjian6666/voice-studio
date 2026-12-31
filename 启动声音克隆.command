#!/bin/zsh
set -e
cd -- "${0:A:h}"
umask 077
export PYTHONNOUSERSITE=1
exec "$PWD/.runtime/venv/bin/python" -u "$PWD/app/server.py" --open

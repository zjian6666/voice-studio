#!/bin/zsh
# Run this script from a fresh checkout. It never imports the user's voice library.
set -euo pipefail
cd -- "${0:A:h}/.."
umask 077
usage='Usage: zsh mac/setup.command --from-app "/path/to/声音工作台.app" | --download [--mirror]'
[[ "$(uname -sm)" == "Darwin arm64" ]] || { echo "Apple silicon required"; exit 1; }
if [[ "${1:-}" == "--from-app" && $# == 2 ]]; then
    app="${2:A}"
    resources="$app/Contents/Resources"
    [[ -x "$resources/python/bin/python3.12" && -x "$resources/core/.runtime/sovits/env/bin/python3.12" ]] || {
        echo "Use a trusted, complete Voice Studio app build."; exit 1
    }
    # An ad-hoc signature verifies integrity, not the publisher. Use only your own build.
    codesign --verify --deep --strict "$app"
    mkdir -p .runtime/{python,sovits}
    function install_studio_runtime() {
        local source_path="$1" target_path="$2"
        if [[ ! -e "$target_path" ]]; then
            local stage="$(mktemp -d .runtime/import-XXXXXXXX)"
            /bin/cp -cR "$source_path" "$stage/env"
            ln -s python3.12 "$stage/env/bin/python"
            mv "$stage/env" "$target_path"
            rmdir "$stage"
        elif [[ ! -x "$target_path/bin/python3.12" ]]; then
            echo "Incomplete runtime at $target_path. Use a clean checkout."
            exit 1
        fi
    }
    install_studio_runtime "$resources/python" .runtime/venv
    install_studio_runtime "$resources/core/.runtime/sovits/env" .runtime/sovits/env
    prefix=".runtime/python/cpython-3.12-macos-aarch64-none"
    [[ -e "$prefix" ]] || ln -s ../venv "$prefix"
    .runtime/venv/bin/python -I -B tools/assets.py --from-app "$app"
elif [[ "${1:-}" == "--download" && ( $# == 1 || ( $# == 2 && "${2:-}" == "--mirror" ) ) ]]; then
    command -v uv >/dev/null || { echo "Install uv first. See README."; exit 1; }
    export UV_PYTHON_INSTALL_DIR="$PWD/.runtime/python" UV_CACHE_DIR="$PWD/.runtime/uv-cache"
    export UV_NO_CONFIG=1 UV_MANAGED_PYTHON=1
    mkdir -p .runtime/sovits
    uv python install --no-bin 3.12.16
    for folder in .runtime/venv .runtime/sovits/env; do
        lock=requirements.lock
        [[ "$folder" == .runtime/venv ]] || lock=sovits/requirements.lock
        [[ -x "$folder/bin/python" ]] || uv venv --python 3.12.16 "$folder"
        uv pip install --python "$folder/bin/python" -r "$lock"
        uv pip check --python "$folder/bin/python"
    done
    .runtime/venv/bin/python -I -B tools/assets.py "$@"
else
    echo "$usage"
    exit 2
fi
echo "Setup complete. Run: zsh 启动声音克隆.command"

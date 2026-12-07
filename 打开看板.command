#!/bin/bash
# Finder supplies a shorter PATH than a login shell.
set -u
here="$(cd "$(dirname "$0")" && pwd -P)" || exit 1
export PATH="${PATH:-/usr/bin:/bin}:/opt/homebrew/bin:/usr/local/bin"
fallback=""
python=""
if [ -n "${DREAM_KV_PYTHON:-}" ]; then
    if ! "$DREAM_KV_PYTHON" -c 'import sys, sqlite3; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
        printf '%s\n' 'DREAM_KV_PYTHON 需要指向带 SQLite 的 Python 3.11 或更新版本。' >&2
        exit 1
    fi
    exec "$DREAM_KV_PYTHON" -X utf8 "$here/scripts/macos_start.py" "$@"
fi
for candidate in "$(command -v python3 || :)" /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /Library/Frameworks/Python.framework/Versions/3.*/bin/python3 /opt/homebrew/bin/python3.* /usr/local/bin/python3.*; do
    [ -n "$candidate" ] && [ -x "$candidate" ] || continue
    case "$candidate" in *-config) continue ;; esac
    if [ "$candidate" = /usr/bin/python3 ] && [ "$(uname -s)" = Darwin ]; then
        /usr/bin/xcode-select -p >/dev/null 2>&1 || continue
    fi
    "$candidate" -c 'import sys, sqlite3; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1 || continue
    [ -n "$fallback" ] || fallback="$candidate"
    if "$candidate" -c 'from PIL import Image; Image.Resampling.LANCZOS' >/dev/null 2>&1; then
        python="$candidate"
        break
    fi
done
python="${python:-$fallback}"
if [ -z "$python" ]; then
    printf '%s\n' '看板需要 Python 3.11 或更高版本。可从 https://www.python.org/downloads/macos/ 安装 macOS 通用版，然后重新打开看板。' >&2
    exit 1
fi
exec "$python" -X utf8 "$here/scripts/macos_start.py" "$@"

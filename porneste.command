#!/bin/bash
# Pornire HookLab pe macOS
cd "$(dirname "$0")" || exit 1

fail() {
  echo
  echo "Ceva nu a mers: $1"
  [ ! -t 0 ] || read -r -p "Apasa Enter ca sa inchizi."
  exit 1
}

if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    [ -x "$b" ] && eval "$("$b" shellenv)"
  done
fi
command -v brew >/dev/null 2>&1 || fail "instaleaza intai Homebrew de pe https://brew.sh"

# ffmpeg-full are filtrul de subtitrari (libass); pachetul simplu ffmpeg nu il are
brew list ffmpeg-full >/dev/null 2>&1 || brew install ffmpeg-full || fail "instalarea FFmpeg"
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
ffmpeg -hide_banner -filters 2>/dev/null | grep -qw subtitles || fail "FFmpeg fara filtrul subtitles"

brew list python@3.11 >/dev/null 2>&1 || brew install python@3.11 || fail "instalarea Python 3.11"
PY="$(brew --prefix python@3.11)/bin/python3.11"

if ! .venv/bin/python -c "import pip" >/dev/null 2>&1; then
  echo "=== Creez mediul virtual ==="
  "$PY" -m venv --clear .venv || fail "creare mediu virtual"
fi

echo "=== Instalez dependentele ==="
.venv/bin/python -m pip install --prefer-binary -r requirements.txt || fail "instalarea dependentelor"

mkdir -p assets/backgrounds assets/fonts

echo "=== HookLab pe http://127.0.0.1:8000  (Ctrl+C pentru oprire) ==="
(sleep 6; open "http://127.0.0.1:8000/") &
.venv/bin/python -m uvicorn app.server:app --port 8000 || fail "serverul s-a oprit cu eroare"

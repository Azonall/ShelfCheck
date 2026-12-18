#!/bin/zsh
set -eu
cd "$(dirname "$0")"
url='http://127.0.0.1:8092/'
if curl -fsS "${url}api/library" 2>/dev/null | grep -q '"following"'; then
  open "$url"
  exit 0
fi
export PYTHONPATH="$PWD/vendor" TZ=Europe/London
echo "ShelfCheck is running at $url"
echo "Leave this window open. Press Control-C to stop the server."
( for i in {1..25}; do
   if curl -fsS -o /dev/null "$url" 2>/dev/null; then open "$url"; break; fi
   sleep .25
  done ) &
exec python3 -Bu app.py

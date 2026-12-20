#!/bin/zsh
set -eu
cd "$(dirname "$0")"
url='http://127.0.0.1:8092/'
if curl -fsS -o /dev/null "${url}health" 2>/dev/null; then
  open "$url"
  exit 0
fi
if [[ -z "${SHELFCHECK_PASSWORD:-}" ]]; then
  read -rs "SHELFCHECK_PASSWORD?Set this session's password for username shelfcheck: "
  echo
  export SHELFCHECK_PASSWORD
fi
export PYTHONPATH="$PWD/vendor" TZ=Europe/London
echo "ShelfCheck is running at $url"
echo "Leave this window open. Press Control-C to stop the server."
( for i in {1..25}; do
   if curl -fsS -o /dev/null "${url}health" 2>/dev/null; then open "$url"; break; fi
   sleep .25
  done ) &
exec python3 -Bu app.py

#!/usr/bin/env bash
# Test the same image, mount and restrictions used by the Unraid template.
set -euo pipefail
image=${1:?Specify the image to test}
data=$(mktemp -d)
name="shelfcheck-test-$$"
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  sudo rm -rf -- "$data"
}
trap cleanup EXIT
sudo chown 99:100 "$data"

docker run --rm --network none -v "$PWD/test_app.py:/app/test_app.py:ro" "$image" python -m unittest -v
docker run --rm --network none "$image" cat /app/unraid/my-ShelfCheck.xml | python3 -c '
import sys, xml.etree.ElementTree as ET
root = ET.parse(sys.stdin).getroot()
assert root.findtext("Repository") == "ghcr.io/azonall/shelfcheck:latest"
assert root.findtext("WebUI") == "http://[IP]:[PORT:8092]/"
assert root.find("./Config[@Target=\"8092\"]").get("Mode") == "tcp"
assert root.find("./Config[@Target=\"/data\"]").get("Mode") == "rw"
'

start() {
  docker run -d --name "$name" --read-only --cap-drop=ALL --security-opt=no-new-privileges:true \
    -v "$data:/data" -p 127.0.0.1::8092 "$image"
  base="http://$(docker port "$name" 8092/tcp)"
  # Docker can open the port before Python is listening, resetting the first request.
  curl --retry 10 --retry-all-errors --retry-delay 1 --max-time 5 -fsS "$base/api/library" >/dev/null || {
    docker logs "$name"
    exit 1
  }
}
start
curl -fsS "$base/" | grep -q ShelfCheck
for asset in app.js style.css icons.svg mark.svg geist.woff2; do
  curl -fsS "$base/$asset" >/dev/null
done
curl -fsS -H 'Content-Type: application/json' -d '{"id":"alya","number":1,"on":true}' "$base/api/watch" >/dev/null
docker rm -f "$name"
start
curl -fsS "$base/api/library" | python3 -c '
import json,sys
records = json.load(sys.stdin)["library"]
assert records == {"watched":["alya-1"], "following":[], "owned":[]}
'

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
  docker run -d -e SHELFCHECK_PASSWORD=smoke-test-only --name "$name" --read-only --cap-drop=ALL --security-opt=no-new-privileges:true \
    -v "$data:/data" -p 127.0.0.1::8092 "$image"
  base="http://$(docker port "$name" 8092/tcp)"
  # Docker can open the port before Python is listening, resetting the first request.
  curl -u shelfcheck:smoke-test-only --retry 10 --retry-all-errors --retry-delay 1 --max-time 5 -fsS "$base/api/library" >/dev/null || {
    docker logs "$name"
    exit 1
  }
}
seed='{"format":"shelfcheck","format_version":1,"series":{"smoke":{"title":"Smoke Test","kind":"manga","books":[],"seasons":[{"number":1,"image":"https://example.test/smoke.jpg","dub":null,"al":1}]}},"library":{"following":["smoke"],"owned":[],"watched":[]}}'
start
curl -u shelfcheck:smoke-test-only -fsS "$base/" | grep -q ShelfCheck
for asset in offline/index.html offline/sw.js offline/list.js offline/app.webmanifest offline/icon.svg app.js style.css icons.svg mark.svg geist.woff2; do
  curl -u shelfcheck:smoke-test-only -fsS "$base/$asset" >/dev/null
done
curl -u shelfcheck:smoke-test-only -fsS -H 'Content-Type: application/json' -d "$seed" "$base/api/import" >/dev/null
curl -u shelfcheck:smoke-test-only -fsS -H 'Content-Type: application/json' -d '{"id":"smoke","number":1,"on":true}' "$base/api/watch" >/dev/null
docker rm -f "$name"
start
curl -u shelfcheck:smoke-test-only -fsS "$base/api/library" | python3 -c '
import json,sys
records = json.load(sys.stdin)["library"]
assert records == {"watched":["smoke-1"], "following":["smoke"], "owned":[]}
'

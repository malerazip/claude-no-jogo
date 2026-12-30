#!/usr/bin/env bash
# Publish a new version: test, package, and put claude-no-jogo.zip and
# update.json in release/ on main. The plugin reads
# https://raw.githubusercontent.com/malerazip/claude-no-jogo/main/release/update.json
# Usage: NOTES="o que mudou" scripts/release.sh   (version comes from package.json)
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import json;print(json.load(open('package.json'))['version'])")
RAW="https://raw.githubusercontent.com/malerazip/claude-no-jogo/main/release"

make test
make package
mkdir -p release
cp claude-no-jogo.zip release/claude-no-jogo.zip
SHA=$(sha256sum release/claude-no-jogo.zip | cut -d' ' -f1)
cat > release/update.json <<JSON
{
  "version": "$VERSION",
  "url": "$RAW/claude-no-jogo.zip",
  "sha256": "$SHA",
  "notes": "${NOTES:-Versão $VERSION do Claude no Jogo.}"
}
JSON
git add -A
git commit -m "Versão $VERSION" -m "${NOTES:-}"
git push origin HEAD:main
echo "Publicada a versão $VERSION (sha256 $SHA)"

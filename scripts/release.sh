#!/usr/bin/env bash
# Publish a new version to GitHub: build, test, package, then create the
# release with claude-no-jogo.zip and update.json (what the plugin checks).
# Usage: scripts/release.sh   (version comes from package.json)
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION=$(python3 -c "import json;print(json.load(open('package.json'))['version'])")
TAG="v$VERSION"
REPO="malerazip/claude-no-jogo"

make test
make package

SHA=$(sha256sum claude-no-jogo.zip | cut -d' ' -f1)
cat > update.json <<JSON
{
  "version": "$VERSION",
  "url": "https://github.com/$REPO/releases/download/$TAG/claude-no-jogo.zip",
  "sha256": "$SHA"
}
JSON

NOTES=${NOTES:-"Versão $VERSION do Claude no Jogo."}
gh release create "$TAG" claude-no-jogo.zip update.json \
  --repo "$REPO" --title "Claude no Jogo $VERSION" --notes "$NOTES"
echo "Publicado $TAG (sha256 $SHA)"

#!/bin/bash
# usage: build.sh <world-dir>
SRC="$1"
rm -rf /home/claude/preview/out && mkdir -p /home/claude/preview/out/node_modules/pixi.js
cp /home/claude/preview/pixi-shim.js /home/claude/preview/out/node_modules/pixi.js/index.js
echo '{"name":"pixi.js","main":"index.js"}' > /home/claude/preview/out/node_modules/pixi.js/package.json
tsc --outDir /home/claude/preview/out --module commonjs --target es2022 --skipLibCheck --noResolve false \
  --moduleResolution node10 --ignoreDeprecations 6.0 "$SRC/officeScene.ts" "$SRC/characters/PixelEmployee.ts" 2>&1 | grep -v "pixi.js" | head -20

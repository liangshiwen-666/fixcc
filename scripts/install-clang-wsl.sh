#!/bin/bash
# Download clang debs (no sudo) and extract them into ~/clang-root.
set -u
ROOT="$HOME/clang-root"
DL="$HOME/clang-dl"
rm -rf "$ROOT" "$DL"
mkdir -p "$ROOT" "$DL"
cd "$DL" || exit 1

echo "== resolving uris =="
apt-get install --print-uris -y clang 2>/dev/null \
  | grep -oE 'http[^ ]+\.deb' | sort -u > uris.txt
echo "packages: $(wc -l < uris.txt)"

echo "== downloading =="
fail=0
while read -r url; do
  name="${url##*/}"
  name="${name//%2b/+}"
  if [ ! -s "$name" ]; then
    curl -sS -L -m 180 -o "$name" "$url" || { echo "FAILED $url"; fail=1; }
  fi
done < uris.txt
[ "$fail" = 0 ] || echo "some downloads failed"

echo "== extracting =="
for deb in *.deb; do
  dpkg -x "$deb" "$ROOT" 2>/dev/null || echo "extract failed: $deb"
done

echo "== result =="
ls "$ROOT/usr/bin" 2>/dev/null | grep -i '^clang' | head
find "$ROOT" -name 'clang-?*' -type f 2>/dev/null | head -3
du -sh "$ROOT" 2>/dev/null
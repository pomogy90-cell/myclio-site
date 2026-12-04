#!/bin/bash
set -euo pipefail
umask 077
cd "$HOME/myclio_test"
D="$(pwd -P)/public_html"
test "$D" = /home/c/ca904736/myclio_test/public_html
test "$(realpath "$D")" = "$D"
test -d "$D/api/data"
R="$(cd "$(dirname "$0")/.." && pwd -P)"
test "$R" != "$D"
TESTED=ed700a42c009709fbfaf5ac48f66325b044afb3d
BASE=12434ca13674dddb136ae40653fdd5a68effa7ca
FILES=(admin/index.php api/master-card.php api/master-catalog.php app/index.html app/manage.html app/photo.js app/profile.css app/sw.js booking-catalog.js index.html manage/manage.js)
git -C "$R" fetch --depth 1 origin "$TESTED" "$BASE"
git -C "$R" diff --quiet "$TESTED" HEAD -- "${FILES[@]}"
for f in "${FILES[@]}"; do
  test -f "$D/$f"
  test "$(realpath "$D/$f")" = "$D/$f"
  test -f "$R/$f"
  test ! -L "$R/$f"
  if ! git -C "$R" show "$BASE:$f" | cmp -s - "$D/$f" && ! cmp -s "$R/$f" "$D/$f"; then
    echo "VERSION MISMATCH: $f"
    exit 1
  fi
  case "$f" in *.php) php -l "$R/$f";; esac
done
B=$(mktemp -d "$PWD/masterflow-backup.XXXXXX")
tar -czf "$B/files.tar.gz" -C "$D" "${FILES[@]}"
gzip -t "$B/files.tar.gz"
tar -dzf "$B/files.tar.gz" -C "$D"
echo "BACKUP VERIFIED: $B"
ok=0
trap 'if [ "$ok" = 0 ]; then tar -xzf "$B/files.tar.gz" -C "$D" && echo "ROLLBACK OK"; fi' EXIT
for f in "${FILES[@]}"; do
  cp -- "$R/$f" "$D/$f"
  cmp "$R/$f" "$D/$f"
done
curl -fsS --max-time 20 -o /dev/null https://klio-test.tw1.ru/
curl -fsS --max-time 20 -o /dev/null https://klio-test.tw1.ru/admin/index.php
curl -fsS --max-time 20 'https://klio-test.tw1.ru/manage/manage.js?v=18.6-masterflow2' -o "$B/http-manage.js"
cmp "$D/manage/manage.js" "$B/http-manage.js"
curl -fsS --max-time 20 https://klio-test.tw1.ru/api/masters.php -o "$B/masters-check.json"
php -r '$j=json_decode(file_get_contents($argv[1]),true); if(!is_array($j)||empty($j["ok"]))exit(1); echo "PUBLIC CATALOG OK\n";' "$B/masters-check.json"
for f in booking-catalog.js app/index.html app/manage.html app/sw.js; do
  curl -fsS --max-time 20 "https://klio-test.tw1.ru/$f?v=masterflow2" -o "$B/http-check"
  cmp "$D/$f" "$B/http-check"
done
php -r '$j=json_decode(file_get_contents($argv[1]),true); if(!isset($j["version"],$j["services"],$j["masters"]))exit(1); echo "CATALOG VERSION: ".$j["version"]." SERVICES: ".count($j["services"])." MASTERS: ".count($j["masters"]).PHP_EOL;' "$B/masters-check.json"
ok=1
echo "MASTER FLOW DEPLOYED OK"
echo "BACKUP: $B"

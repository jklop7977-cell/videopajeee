#!/usr/bin/env bash
# Выкладывает файл в релиз «latest» (создаёт релиз, если его нет; файл с тем же именем заменяется).
set -euo pipefail
f="$1"
notes="Windows: SlopMaker.exe — запустите, установка не нужна.
Mac (M1–M4): SlopMaker-mac-apple-silicon.dmg. Mac на Intel: SlopMaker-mac-intel.dmg (на M1–M4 тоже работает, через Rosetta).
На Mac: откройте .dmg, перетащите SlopMaker в «Программы». При первом запуске: правый клик по SlopMaker → «Открыть».
Файлы выкладываются по мере сборки, у каждого своя дата в списке ниже."
for i in 1 2 3; do
  if gh release view latest --repo "$GITHUB_REPOSITORY" >/dev/null 2>&1; then
    gh release upload latest "$f" --clobber --repo "$GITHUB_REPOSITORY" && break
  else
    gh release create latest "$f" --repo "$GITHUB_REPOSITORY" --target "$GITHUB_SHA" --latest \
      --title "SlopMaker — последняя сборка" --notes "$notes" && break
  fi
  sleep $((i * 5))
done
# рядом — коммит этой сборки: по нему программа понимает, что вышла новая версия
sha="$(basename "$f").sha"
echo "$GITHUB_SHA" > "$sha"
for i in 1 2 3; do gh release upload latest "$sha" --clobber --repo "$GITHUB_REPOSITORY" && break; sleep $((i * 5)); done
echo "Выложено: $f (${GITHUB_SHA::7})"

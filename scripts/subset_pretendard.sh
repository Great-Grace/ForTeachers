#!/usr/bin/env bash
# Rebuilds src/fonts/FTSansSubset-*.woff2 from server/fonts/Pretendard-*.otf (offline; fonttools + brotli from the uv cache).
# Coverage: Latin, common punctuation and symbols, circled numbers/Hangul, compatibility jamo and the
# 2,350 KS X 1001 syllables. Rarer syllables fall back to the system Korean font in --font-sans.
# A subset is a Modified Version under the OFL and 'Pretendard' is a Reserved Font Name, so the output is
# renamed to "FT Sans Subset" (scripts/rename_subset_font.py) and ships with the OFL text.
set -euo pipefail
cd "$(dirname "$0")/.."

hangul=$(python3 -c "print(','.join('%04X' % c for c in range(0xAC00, 0xD7A4) if len(chr(c).encode('euc-kr', 'ignore')) == 2))")
ranges="0020-007E,00A0-00FF,2010-2027,2030-203A,20A9,2190-2193,2212,2215,2460-2473,3000-303F,3131-318E,3200-321E,3260-327E,FF01-FF5E"

for weight in Regular Medium SemiBold Bold; do
  uvx --offline --from fonttools --with brotli pyftsubset "server/fonts/Pretendard-$weight.otf" \
    --unicodes="$ranges,$hangul" --flavor=woff2 --name-IDs='*' --layout-features='*' \
    --output-file="src/fonts/FTSansSubset-$weight.woff2"
done
uvx --offline --from fonttools --with brotli python scripts/rename_subset_font.py src/fonts/FTSansSubset-*.woff2
cp server/fonts/Pretendard-OFL.txt src/fonts/OFL.txt

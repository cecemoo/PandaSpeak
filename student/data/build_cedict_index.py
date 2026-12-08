#!/usr/bin/env python3
"""Build the compact Word Chain fallback-dictionary index from CC-CEDICT.

Word Chain validates plays against the site's own Vocabulary first; this
index is the fallback for real Traditional words the site has not taught
yet (see student/word_chain_dict.py).

Source: CC-CEDICT, community-maintained Chinese-English dictionary,
published by MDBG (https://www.mdbg.net/chinese/dictionary /
https://cc-cedict.org), licensed under the Creative Commons
Attribution-ShareAlike 4.0 International License
(https://creativecommons.org/licenses/by-sa/4.0/). The generated index
is a derivative work and carries the same attribution.

Usage:
    curl -O https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz
    python student/data/build_cedict_index.py cedict_1_0_ts_utf-8_mdbg.txt.gz

Output: cedict_word_chain.tsv.gz next to this script — one line per word:
    traditional <TAB> pinyin (tone-numbered, as in CC-CEDICT) <TAB> first English sense
Only multi-character (2-5) all-CJK Traditional entries are kept, first
entry wins for heteronyms, so the runtime loader stays a single pass.
"""
import gzip
import re
import sys
from pathlib import Path

LINE_RE = re.compile(r'^(\S+) (\S+) \[([^\]]+)\] /(.+)/$')
MAX_GLOSS = 90


def is_cjk_word(word):
    return all(0x3400 <= ord(ch) <= 0x4DBF or 0x4E00 <= ord(ch) <= 0x9FFF
               for ch in word)


def main(source_path):
    out_path = Path(__file__).with_name('cedict_word_chain.tsv.gz')
    seen = {}
    with gzip.open(source_path, 'rt', encoding='utf-8') as fh:
        for line in fh:
            if line.startswith('#'):
                continue
            match = LINE_RE.match(line.strip())
            if not match:
                continue
            traditional, _simplified, pinyin, glosses = match.groups()
            if not (2 <= len(traditional) <= 5) or not is_cjk_word(traditional):
                continue
            if traditional in seen:
                continue
            gloss = glosses.split('/')[0].strip().rstrip(';').strip()
            if not gloss:
                continue
            # CC-CEDICT writes ü as "u:" — normalize to the character so
            # the site's Pinyin tooling (and learners) see real Pinyin.
            pinyin = pinyin.replace('u:', 'ü')
            seen[traditional] = (pinyin, gloss[:MAX_GLOSS])
    header = (
        '# Word data derived from CC-CEDICT (https://cc-cedict.org), '
        'published by MDBG, licensed CC BY-SA 4.0 '
        '(https://creativecommons.org/licenses/by-sa/4.0/).\n'
    )
    with gzip.open(out_path, 'wt', encoding='utf-8') as fh:
        fh.write(header)
        for word in sorted(seen):
            pinyin, gloss = seen[word]
            fh.write(f'{word}\t{pinyin}\t{gloss}\n')
    print(f'wrote {out_path} with {len(seen)} entries '
          f'({out_path.stat().st_size} bytes)')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])

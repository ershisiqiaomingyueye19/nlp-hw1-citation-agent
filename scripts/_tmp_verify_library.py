"""核验全文库：报出的数字是不是真的、磁盘上有没有对应文件、文件是不是那篇论文。"""

from __future__ import annotations

import collections
import csv
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FT = ROOT / 'data' / 'fulltext'
RUN = ROOT / 'outputs' / 'live_1218_network_verify'


def attempts_for(run_id: str):
    out = {}
    with (FT / 'attempts.jsonl').open(encoding='utf-8', errors='replace') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get('run_id') == run_id:
                out[rec['source_id']] = rec
    return out


run_id = RUN.name
att = attempts_for(run_id)
status = collections.Counter(r.get('status') for r in att.values())
print(f'{run_id}: attempts 行 {len(att)}，状态 {dict(status)}')
full = [sid for sid, r in att.items() if r.get('status') == 'fulltext']
fixtures = [sid for sid in full if att[sid].get('fixture')]

missing = []
kinds = collections.Counter()
for sid in full:
    files = [p for p in (FT).glob(f'{sid}.*') if p.suffix in {'.pdf', '.xml', '.json'}]
    if not files:
        missing.append(sid)
        continue
    for p in files:
        kinds[p.suffix] += 1
print('本轮 fulltext 去重来源', len(full), '其中 fixture', len(fixtures))
print('磁盘上找不到对应文件的', len(missing), missing[:5])
print('文件类型分布', dict(kinds))

# 全库规模
pdfs = sorted(FT.glob('src-*.pdf'))
xmls = sorted(FT.glob('src-*.xml'))
metas = sorted((FT / 'meta').glob('src-*.json'))
print(f'全库 PDF {len(pdfs)} 个 / {sum(p.stat().st_size for p in pdfs)/1048576:.1f} MB')
print(f'全库 TEI/XML {len(xmls)} 个')
print(f'meta 侧车 {len(metas)} 个')
ids_pdf = {p.stem for p in pdfs}
ids_xml = {p.stem for p in xmls}
print('只有 PDF 无 XML', len(ids_pdf - ids_xml), '只有 XML 无 PDF', len(ids_xml - ids_pdf))

# 真实下载 vs 生成物：看 PDF 头与页数
import pymupdf

sample = random.Random(7).sample(sorted(ids_pdf), 8)
print('\n抽样 8 个 PDF：')
for sid in sample:
    p = FT / f'{sid}.pdf'
    try:
        doc = pymupdf.open(str(p))
        first = doc[0].get_text().strip().replace('\n', ' ')[:110]
        meta = json.loads((FT / 'meta' / f'{sid}.json').read_text(encoding='utf-8'))
        print(f'  {sid[:18]} {p.stat().st_size//1024:>6}KB {doc.page_count:>3}页 | meta题名: {meta.get("title","")[:60]}')
        print(f'      首页: {first}')
        doc.close()
    except Exception as exc:  # noqa: BLE001
        print(f'  {sid[:18]} 打不开: {type(exc).__name__}')

# 证据表里被引用的全文数量（跨所有运行）
ev_sources = set()
for ev in (ROOT / 'outputs').glob('*/evidence.csv'):
    with ev.open(encoding='utf-8-sig', errors='replace', newline='') as fh:
        for row in csv.DictReader(fh):
            if row.get('source_id'):
                ev_sources.add(row['source_id'])
print('\n所有运行证据表涉及的来源', len(ev_sources))
print('其中在库里有 PDF 或 XML 的', len({s for s in ev_sources if s in ids_pdf or s in ids_xml}))

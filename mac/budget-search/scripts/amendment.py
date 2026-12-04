#!/usr/bin/env python3
"""국회 본회의 예산안·기금운용계획안 수정안(범정부 공통 참고자료) 분석·조회.

수정안 조정 표에는 사업코드가 없다. 그래서 사업설명자료 색인(budget_core.py)과 자동으로 잇지 않고,
소관·회계·사업명으로 찾아 원문 행과 함께 '참고'로 보여 준다. 금액을 사업설명자료 금액에 더하지 않는다.

  python3 amendment.py build                       # references/amendment-<연도>/source/*.md → rows.json·요약.md
  python3 amendment.py verify                      # 원문 해시와 표 합계 재확인
  python3 amendment.py search "AI 허브" [--ministry 과학기술정보통신부] [--type 감액|증액] [--part 세출|세입|기금지출|기금수입]
  python3 amendment.py ministry 과학기술정보통신부   # 소관의 조정 행·합계·부대의견
  (모든 명령에 --year 2027 기본, --data 로 자료 폴더 직접 지정 가능)

build 는 표마다 행 합계를 문서의 '합계(총계)'와 대조하고, 하나라도 0.5(백만원) 넘게 어긋나면 아무것도 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = {  # 자료 폴더의 source/ 안 파일 → 문서 종류
    'budget-amendment.md': 'budget',
    'fund-amendment.md': 'fund',
    'btl-amendment.md': 'btl',
}
DOC_LABEL = {'budget': '예산안 수정안', 'fund': '기금운용계획안 수정안', 'btl': 'BTL 한도액안 수정안'}
PARTS = [  # (제목에 들어 있는 글, 구분 이름)
    ('세입예산안 조정내역', '세입'),
    ('세출예산안 조정내역', '세출'),
    ('기금수입계획안 조정내역', '기금수입'),
    ('기금지출계획안 조정내역', '기금지출'),
]
END_OF_TABLES = re.compile(r'^[ⅡⅢ]\.\s*기\s*타')
TR = re.compile(r'<tr>(.*?)</tr>')
TD = re.compile(r'<t[dh][^>]*>(.*?)</t[dh]>')
TOLERANCE = Decimal('0.5')  # 표 합계는 백만원 정수로 반올림돼 있다(행에는 9.8 같은 소수가 있다)


def fail(msg):
    print(f'오류: {msg}', file=sys.stderr)
    sys.exit(1)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def clean(cell: str) -> str:
    cell = re.sub(r'<br\s*/?>', ' ', cell)
    cell = re.sub(r'<[^>]+>', '', cell)
    return re.sub(r'\s+', ' ', html.unescape(cell)).strip()


def norm(s: str) -> str:
    """검색용 정규화: 호환 문자·공백·가운뎃점·하이픈을 없애고 소문자로."""
    s = unicodedata.normalize('NFKC', html.unescape(s or ''))
    return re.sub(r'[\s·ㆍ‧･∙\-–—_]', '', s).lower()


def amount(raw: str):
    s = raw.replace(',', '').replace(' ', '')
    if s in ('', '-', '－'):
        return None
    neg = s.startswith('△')
    try:
        v = Decimal(s.lstrip('△'))
    except InvalidOperation:
        return None
    return -v if neg else v


def num(v):
    """JSON 용 숫자: 정수면 int, 아니면 float."""
    if v is None:
        return None
    return int(v) if v == v.to_integral_value() else float(v)


# ---------------------------------------------------------------- build

def parse_adjustments(doc: str, path: Path):
    """조정 표(소관·회계·사업/목명·정부안·감액/증액·비고 6칸)를 행으로 읽고 표 합계를 대조한다."""
    lines = path.read_text(encoding='utf-8').splitlines()
    rows, checks = [], []
    part = kind = None
    ministry = account = parent = None
    pending = []  # 지금 표(합계 전)의 행
    for n, line in enumerate(lines, 1):
        if END_OF_TABLES.search(line):
            break
        for text, name in PARTS:
            if text in line:
                part, kind, ministry, account, parent = name, None, None, None, None
        if part is None:
            continue
        if '가. 감액' in line:
            kind = '감액'
        elif '나. 증액' in line:
            kind = '증액'
        for m in TR.finditer(line):
            c = [clean(x) for x in TD.findall(m.group(1))]
            if len(c) != 6 or not any(c) or c[0] == '소관':
                continue
            head = c[0].replace(' ', '')
            if head.startswith('합계(총계)'):
                total = amount(c[4])
                got = sum((r['change_value'] for r in pending if r['change_value'] is not None), Decimal(0))
                ok = total is not None and abs(abs(got) - abs(total)) <= TOLERANCE
                checks.append({'doc': doc, 'part': part, 'type': kind, 'rows': len(pending),
                               'row_sum': num(got), 'document_total': c[4], 'line': n, 'ok': ok})
                pending = []
                continue
            if head.startswith(('합계', '총지출', '총수입', '소계')):
                continue
            if kind is None:
                fail(f'{path.name}:{n} 감액/증액 구분 전에 표 행이 나옴')
            if c[0]:
                ministry, account = c[0], None
            if c[1]:
                account = c[1]
            name = c[2]
            is_sub = name.startswith('(') and name.endswith(')')
            if not is_sub:
                parent = name
            change = amount(c[4])
            row = {
                'doc': doc, 'part': part, 'type': kind,
                'ministry': ministry, 'account': account,
                'name': name, 'parent': parent if is_sub else None,
                'role': 'sub' if is_sub else ('parent' if change is None else 'single'),
                'government_raw': c[3], 'change_raw': c[4], 'note': c[5],
                'government_value': num(amount(c[3])), 'change_value': change,
                'unit': '백만원', 'source': f'source/{path.name}', 'line': n,
            }
            pending.append(row)
            rows.append(row)
    if pending:
        fail(f'{path.name}: 합계(총계) 행 없이 끝난 표가 있음({len(pending)}행)')
    for r in rows:
        r['change_value'] = num(r['change_value'])
    return rows, checks


def section_text(path: Path, start: str, stop: re.Pattern | None):
    """start 가 든 줄부터 stop 에 맞는 줄 전까지의 원문과 시작 행 번호."""
    lines = path.read_text(encoding='utf-8').splitlines()
    for i, l in enumerate(lines):
        if start in l:
            out = []
            for l2 in lines[i:]:
                if out and stop and stop.search(l2):
                    break
                out.append(l2)
            return '\n'.join(out).strip(), i + 1
    return None, None


def parse_opinions(paths):
    """부대의견 '(번호) 문장'. 예산안·기금안에 같은 목록이 실려 있으면 하나로 합치고 출처를 둘 다 남긴다."""
    by_text = {}
    for doc, path in paths:
        lines = path.read_text(encoding='utf-8').splitlines()
        on = False
        for n, l in enumerate(lines, 1):
            if '부대의견' in l and l.strip().startswith('**'):
                on = True
                continue
            if not on:
                continue
            m = re.match(r'^\((\d+)\)\s*(.+)$', l)
            if m:
                key = (int(m.group(1)), m.group(2).strip())
                by_text.setdefault(key, []).append(f'source/{path.name}:{n}')
    return [{'no': no, 'text': text, 'sources': src} for (no, text), src in sorted(by_text.items())]


def build(data: Path):
    src = data / 'source'
    files = {name: src / name for name in SOURCES}
    missing = [n for n, p in files.items() if not p.is_file()]
    if missing:
        fail('원문 없음: ' + ', '.join(missing))
    rows, checks = [], []
    for name, doc in SOURCES.items():
        if doc == 'btl':
            continue
        r, c = parse_adjustments(doc, files[name])
        rows += r
        checks += c
    bad = [c for c in checks if not c['ok']]
    if bad or len(checks) != 8:
        for c in bad:
            print(f"  합계 불일치: {c['doc']} {c['part']} {c['type']} 행합 {c['row_sum']} / 문서 {c['document_total']} (행 {c['line']})", file=sys.stderr)
        fail(f'표 합계 대조 실패(표 {len(checks)}개 중 {len(bad)}개 불일치, 표는 8개여야 함). 아무것도 쓰지 않음')
    # 원문 띄어쓰기만 다른 소관('농림축산 식품부')은 띄어쓰기 없는 이름으로 묶고 원문 표기는 남긴다
    names = {r['ministry'] for r in rows}
    for i, r in enumerate(rows, 1):
        r['id'] = f"{r['doc'][0]}{i:04d}"
        r['ministry_raw'] = r['ministry']
        compact = r['ministry'].replace(' ', '')
        if compact != r['ministry'] and compact in names:
            r['ministry'] = compact
    ministries = sorted({r['ministry'] for r in rows})
    opinions = parse_opinions([(d, files[n]) for n, d in SOURCES.items() if d != 'btl'])
    for o in opinions:
        # 주어로 쓰인 소관만: '과학기술정보통신부는', '교육부와' (… '국회에 보고' 의 국회는 아님)
        o['ministries'] = [m for m in ministries if re.search(re.escape(m) + r'(?:는|은|가|이|와|과|및|·|,)', o['text'])]
    meta = {
        'title': '2027년도 예산안·기금운용계획안·BTL 한도액안 국회 본회의 수정안',
        'fiscal_year': int(re.search(r'amendment-(\d{4})', data.name)[1]) if re.search(r'amendment-(\d{4})', data.name) else None,
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'generator': 'budget-search/scripts/amendment.py',
        'sources': [{'path': f'source/{n}', 'doc': d, 'label': DOC_LABEL[d], 'sha256': sha(files[n]),
                     'lines': len(files[n].read_text(encoding='utf-8').splitlines())} for n, d in SOURCES.items()],
        'total_checks': checks,
        'counts': {'rows': len(rows), 'ministries': len(ministries), 'opinions': len(opinions)},
        'caution': '조정 표에 사업코드가 없어 사업설명자료 색인과 자동 연결하지 않는다. 정부안 칸은 세부사업 금액인 행과 내역사업 금액인 행이 섞여 있어 정부안+증감을 확정액으로 계산하지 않는다.',
    }
    (data / 'rows.json').write_text(json.dumps({'meta': meta, 'rows': rows, 'opinions': opinions},
                                               ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    (data / '요약.md').write_text(summary_md(meta, rows, opinions, files), encoding='utf-8')
    return {'rows': len(rows), 'ministries': len(ministries), 'opinions': len(opinions),
            'tables_checked': len(checks), 'written': [str(data / 'rows.json'), str(data / '요약.md')]}


def fmt(v):
    if v is None:
        return '-'
    d = Decimal(str(v))
    s = f'{abs(d):,.1f}'.rstrip('0').rstrip('.') if d != d.to_integral_value() else f'{abs(int(d)):,}'
    return ('△' + s) if d < 0 else s


def summary_md(meta, rows, opinions, files):
    out = [f"# {meta['title']}", '',
           '> 범정부 공통 참고자료. 원문은 `source/` 의 Markdown(HWP 변환본)이고, 행 번호는 그 파일 기준이다.',
           '> 조정 표에는 사업코드가 없다. 사업설명자료의 사업과 같은지는 원문으로 확인해야 하며, 정부안+증감을 확정액으로 쓰지 않는다.', '']
    out += ['## 원문', '', '| 문서 | 파일 | 줄 수 | SHA-256 |', '|---|---|---|---|']
    out += [f"| {s['label']} | `{s['path']}` | {s['lines']} | `{s['sha256'][:16]}…` |" for s in meta['sources']]
    out += ['', '## 표 합계 대조 (build 시 자동 확인)', '', '| 문서 | 구분 | 감액/증액 | 행 수 | 행 합계 | 문서 합계(총계) |', '|---|---|---|---|---|---|']
    out += [f"| {DOC_LABEL[c['doc']]} | {c['part']} | {c['type']} | {c['rows']} | {fmt(c['row_sum'])} | {c['document_total']} |" for c in meta['total_checks']]
    out += ['', '단위: 백만원. 행에는 소수(예: △9.8)가 있어 행 합계와 문서 합계가 0.5 미만 차이 날 수 있다.', '']

    for name, doc in SOURCES.items():
        text, line = section_text(files[name], '수정이유', re.compile(r'^\*\*\d{4}년도.*수정안\*\*\s*$|^\*\*한도액안에 대한 수정안\*\*'))
        if text:
            out += [f"## {DOC_LABEL[doc]} — 수정이유·주요내용 (`source/{name}`:{line})", '', text, '']

    out += ['## 소관별 조정 합계 (행 합산, 분석기 계산)', '',
            '세출·기금지출만. 부모 행(금액 없음)은 빼고 합산한다. 총계 기준이라 회계·기금 간 전출입(예: 농특 농업발전기금 전출)이 그대로 들어 있어, 사업비 증감과 같지 않다.', '',
            '| 소관 | 세출 감액 | 세출 증액 | 기금지출 감액 | 기금지출 증액 | 행 수 |', '|---|---|---|---|---|---|']
    agg = defaultdict(lambda: defaultdict(Decimal))
    cnt = defaultdict(int)
    for r in rows:
        if r['part'] in ('세출', '기금지출'):
            cnt[r['ministry']] += 1
            if r['change_value'] is not None:
                agg[r['ministry']][(r['part'], r['type'])] += Decimal(str(r['change_value']))
    for m in sorted(cnt):
        a = agg[m]
        cells = [fmt(num(a[k])) if k in a else '' for k in (('세출', '감액'), ('세출', '증액'), ('기금지출', '감액'), ('기금지출', '증액'))]
        out.append(f"| {m} | " + ' | '.join(cells) + f" | {cnt[m]} |")
    out += ['']

    out += ['## 부대의견', '', '예산안·기금운용계획안 수정안에 같은 목록이 실려 있다.', '']
    out += [f"({o['no']}) {o['text']}  \n  — `{', '.join(o['sources'])}`" for o in opinions]
    out += ['']

    for name, doc in (('budget-amendment.md', 'budget'), ('fund-amendment.md', 'fund')):
        text, line = section_text(files[name], '1. 항목 및 내역변경', re.compile(r'^\s*\*\*3\.\s*부대의견'))
        if text:
            out += [f"## {DOC_LABEL[doc]} — 항목·내역·명칭 변경 (`source/{name}`:{line})", '', text, '']

    text, line = section_text(files['btl-amendment.md'], '1. 2027년도 임대형 민자사업(BTL) 총한도액', None)
    if text:
        out += [f"## BTL 한도액안 수정안 본문 (`source/btl-amendment.md`:{line})", '', text, '']
    return '\n'.join(out) + '\n'


# ---------------------------------------------------------------- 조회

def load(data: Path):
    p = data / 'rows.json'
    if not p.is_file():
        fail(f'{p} 없음 — 먼저 build')
    d = json.loads(p.read_text(encoding='utf-8'))
    stale = [s['path'] for s in d['meta']['sources'] if not (data / s['path']).is_file() or sha(data / s['path']) != s['sha256']]
    if stale:
        fail('원문이 바뀌었거나 없음: ' + ', '.join(stale) + ' — build 를 다시 실행')
    return d


def match_ministry(row_ministry: str, query: str) -> bool:
    return norm(query) in norm(row_ministry)


def view(r):
    keys = ('id', 'doc', 'part', 'type', 'ministry', 'ministry_raw', 'account', 'name', 'parent', 'role',
            'government_raw', 'change_raw', 'note', 'unit', 'source', 'line')
    return {k: r[k] for k in keys}


def search(d, query, ministry=None, kind=None, part=None, limit=30):
    q = norm(query)
    if not q and not ministry:
        fail('검색어나 --ministry 가 필요함')
    hits = []
    for r in d['rows']:
        if ministry and not match_ministry(r['ministry'], ministry):
            continue
        if kind and r['type'] != kind:
            continue
        if part and r['part'] != part:
            continue
        hay = norm(r['name']) + '|' + norm(r['parent'] or '')
        if q and q not in hay:
            continue
        hits.append(view(r))
    ops = [o for o in d['opinions'] if q and q in norm(o['text']) and (not ministry or any(match_ministry(m, ministry) for m in o['ministries']) or norm(ministry) in norm(o['text']))]
    return {'total': len(hits), 'shown': min(len(hits), limit) if limit else len(hits),
            'results': hits[:limit] if limit else hits, 'opinions': ops,
            'note': '수정안 조정 행은 사업코드가 없다. 사업설명자료 사업과 같은지는 원문 행으로 확인하고 "국회 수정안 참고(사업 일치 미확인)"로 표시한다.',
            'corpus': d['meta']['title']}


def ministry_view(d, name):
    rows = [r for r in d['rows'] if match_ministry(r['ministry'], name)]
    if not rows:
        names = sorted({r['ministry'] for r in d['rows']})
        fail(f'해당 소관 없음: {name}. 소관 목록 일부: ' + ', '.join(names[:15]) + ' …')
    totals = defaultdict(Decimal)
    for r in rows:
        if r['change_value'] is not None:
            totals[f"{r['part']} {r['type']}"] += Decimal(str(r['change_value']))
    ops = [o for o in d['opinions'] if any(match_ministry(m, name) for m in o['ministries'])]
    return {'ministry': sorted({r['ministry'] for r in rows}), 'rows': len(rows),
            'totals_million_won': {k: num(v) for k, v in sorted(totals.items())},
            'results': [view(r) for r in rows], 'opinions': ops,
            'note': '합계는 행 합산(분석기 계산)이다. 사업설명자료 금액에 더하지 않는다.'}


def verify(data: Path):
    d = load(data)
    rows, checks = [], []
    for name, doc in SOURCES.items():
        if doc != 'btl':
            r, c = parse_adjustments(doc, data / 'source' / name)
            rows += r
            checks += c
    if len(rows) != len(d['rows']) or not all(c['ok'] for c in checks):
        fail('원문을 다시 읽은 결과가 rows.json 과 다름 — build 를 다시 실행')
    return {'ok': True, 'rows': len(rows), 'tables_checked': len(checks), 'sources': [s['path'] for s in d['meta']['sources']]}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--year', type=int, default=2027)
    p.add_argument('--data', type=Path, help='자료 폴더(기본: 스킬의 references/amendment-<연도>)')
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('build')
    sub.add_parser('verify')
    s = sub.add_parser('search')
    s.add_argument('query', nargs='*')
    s.add_argument('--ministry')
    s.add_argument('--type', choices=['감액', '증액'])
    s.add_argument('--part', choices=['세입', '세출', '기금수입', '기금지출'])
    s.add_argument('--limit', type=int, default=30)
    m = sub.add_parser('ministry')
    m.add_argument('name')
    a = p.parse_args()
    data = (a.data or HERE.parent / 'references' / f'amendment-{a.year}').resolve()
    if a.cmd == 'build':
        res = build(data)
    elif a.cmd == 'verify':
        res = verify(data)
    elif a.cmd == 'search':
        res = search(load(data), ' '.join(a.query), a.ministry, a.type, a.part, a.limit)
    else:
        res = ministry_view(load(data), a.name)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

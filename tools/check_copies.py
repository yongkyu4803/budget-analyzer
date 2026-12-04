#!/usr/bin/env python3
"""저장소 안에 여러 벌 복사해 둔 파일이 서로 같은지, 윈도우 MANIFEST 해시가 맞는지 확인한다.

사용: python3 tools/check_copies.py   (저장소 어디서 실행해도 된다)

같은 스크립트가 mac/budget-index, mac/budget-search, windows/skills/budget-index,
windows/skills/budget-search 에 각각 들어 있다. 한 곳만 고치면 사본끼리 어긋나는데,
테스트(windows/developer/test_*.py)는 윈도우 사본만 실행하므로 맥 사본이 어긋나도 잡지 못한다.
SKILL.md 처럼 운영체제마다 내용이 일부러 다른 파일은 검사하지 않는다.

문제가 있으면 종료 코드 1.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SHARED = ['budget_core.py', 'review_core.py', 'review_adapter.py', 'msit_adapter.py']
INDEX_ONLY = ['validate_index.py', 'negative_control.py', 'miniyaml.py']
COPIES = (
    [[f'{os}/{s}/scripts/{f}' for os in ('mac', 'windows/skills') for s in ('budget-index', 'budget-search')] for f in SHARED]
    + [[f'mac/budget-index/scripts/{f}', f'windows/skills/budget-index/scripts/{f}'] for f in INDEX_ONLY]
    + [['mac/kordoc/engine/package-lock.json', 'windows/app/package-lock.json']]
    # 국회 수정안 참고자료(budget-search 에만 있음)
    + [[f'mac/budget-search/{f}', f'windows/skills/budget-search/{f}'] for f in (
        'scripts/amendment.py',
        'references/amendment-2027/rows.json',
        'references/amendment-2027/요약.md',
        'references/amendment-2027/source/budget-amendment.md',
        'references/amendment-2027/source/fund-amendment.md',
        'references/amendment-2027/source/btl-amendment.md',
    )]
)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    problems = []
    for group in COPIES:
        missing = [g for g in group if not (ROOT / g).is_file()]
        if missing:
            problems.append('파일 없음: ' + ', '.join(missing))
            continue
        digests = {g: sha(ROOT / g) for g in group}
        if len(set(digests.values())) > 1:
            first = group[0]
            diff = [g for g in group[1:] if digests[g] != digests[first]]
            problems.append(f'사본이 다름: {first} ≠ ' + ', '.join(diff))

    # 저장소에 있는 윈도우 키트 파일은 MANIFEST.json 의 해시와 같아야 check.cmd 를 통과한다.
    # (runtime/, node_modules/ 등 릴리스 zip 에만 있는 파일은 저장소에 없으므로 건너뛴다.)
    kit = ROOT / 'windows'
    manifest = json.loads((kit / 'MANIFEST.json').read_text(encoding='utf-8'))['files']
    checked = 0
    for name, expected in manifest.items():
        p = kit / name
        if p.is_file():
            checked += 1
            if sha(p) != expected:
                problems.append(f'MANIFEST 해시 불일치: windows/{name}')

    print(f'사본 묶음 {len(COPIES)}개, MANIFEST 항목 {checked}개 확인')
    if problems:
        print('문제:\n- ' + '\n- '.join(problems))
        sys.exit(1)
    print('통과: 사본이 모두 같고 MANIFEST 해시가 맞음')


if __name__ == '__main__':
    main()

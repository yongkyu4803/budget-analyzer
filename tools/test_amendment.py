#!/usr/bin/env python3
"""amendment.py 시험. 사용: python3 tools/test_amendment.py

가상 수정안(표 8개)으로 표 읽기·합계 대조·조회를 확인하고, 실제 2027 자료가 다시 만들어도 같은지 본다.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'mac/budget-search/scripts/amendment.py'
REAL = ROOT / 'mac/budget-search/references/amendment-2027'


def table(kind_label, head, rows, total):
    body = '\n'.join(f"<tr>{''.join(f'<td>{c}</td>' for c in r)}</tr>" for r in rows)
    return (f"|  | {kind_label} |\n\n<table>\n<tr><th colspan=\"6\">(단위 : 백만원)</th></tr>\n"
            f"<tr><td>소관</td><td>회계</td><td>{head}</td><td>정부안</td><td>{kind_label[3:]}</td><td>비고</td></tr>\n"
            f"{body}\n<tr><td>합계(총계)</td><td></td><td></td><td></td><td>{total}</td><td></td></tr>\n</table>\n")


BUDGET = f"""수정이유

가상 수정안이다.

**2027년도 예산안에 대한 수정안**

**1. 세입예산안 조정내역**

{table('가. 감액', '목명', [['가상부', '일반', '재산수입', '100', '△10', '']], '△10')}
{table('나. 증액', '목명', [['가상부', '일반', '기타수입', '50', '5', '']], '5')}
**2. 세출예산안 조정내역**

{table('가. 감액', '사업명', [
    ['가상부', '일반', 'GPU 임차 지원(클라우드)', '1,500', '△300', ''],
    ['', '', '연구기관 지원(R&amp;D)', '900', '', ''],
    ['', '', '(기본연구)', '400', '△9.8', ''],
    ['다른 부', '농특', '양수장 시설개선', '2,000', '△100', '이관'],
], '△410')}
{table('나. 증액', '사업명', [['가상부', '일반', 'NPU 구매 지원', '-', '700', '']], '700')}
Ⅲ. 기 타

**1. 항목 및 내역변경 등**

 **3. 부대의견**

(1) 가상부는 GPU 임차 성과지표를 마련한다.

(2) 정부는 국회에 보고한다.
"""

FUND = f"""수정이유

가상 기금 수정안이다.

**2027년도 기금운용계획안에 대한 수정안**

I. 기금운용계획안 수정안

**1. 기금수입계획안 조정내역**

{table('가. 감액', '목명', [['가상부', '가상기금', '여유자금회수', '30', '△3', '']], '△3')}
{table('나. 증액', '목명', [['가상부', '가상기금', '일반회계전입금', '40', '4', '']], '4')}
**2. 기금지출계획안 조정내역**

{table('가. 감액', '사업명', [['가상부', '가상기금', '기금 사업', '80', '△8', '']], '△8')}
{table('나. 증액', '사업명', [['가상부', '가상기금', '기금 신규', '-', '9', '']], '9')}
Ⅱ. 기 타

**1. 항목 및 내역변경 등**

 **3. 부대의견**

(1) 가상부는 GPU 임차 성과지표를 마련한다.

(2) 정부는 국회에 보고한다.
"""

BTL = """수정이유

가상 BTL.

**한도액안에 대한 수정안**

**1. 2027년도 임대형 민자사업(BTL) 총한도액**

없음
"""


def run(data, *args):
    return subprocess.run([sys.executable, str(SCRIPT), '--data', str(data), *args], capture_output=True, text=True)


class AmendmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / 'amendment-2027'
        src = self.data / 'source'
        src.mkdir(parents=True)
        (src / 'budget-amendment.md').write_text(BUDGET, encoding='utf-8')
        (src / 'fund-amendment.md').write_text(FUND, encoding='utf-8')
        (src / 'btl-amendment.md').write_text(BTL, encoding='utf-8')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self):
        r = run(self.data, 'build')
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads((self.data / 'rows.json').read_text(encoding='utf-8'))

    def test_rows_carry_forward_and_sub_rows(self):
        d = self.build()
        rows = [r for r in d['rows'] if r['part'] == '세출' and r['type'] == '감액']
        self.assertEqual([r['role'] for r in rows], ['single', 'parent', 'sub', 'single'])
        self.assertEqual(rows[1]['ministry'], '가상부')          # 빈 소관 칸은 위에서 채움
        self.assertEqual(rows[1]['account'], '일반')
        self.assertEqual(rows[2]['parent'], '연구기관 지원(R&D)')  # &amp; 풀림, 괄호 내역행은 부모에 묶임
        self.assertEqual(rows[2]['change_value'], -9.8)
        self.assertEqual(rows[3]['ministry'], '다른 부')
        self.assertEqual(rows[3]['account'], '농특')
        self.assertEqual(len(d['meta']['total_checks']), 8)

    def test_new_program_dash_kept(self):
        d = self.build()
        npu = next(r for r in d['rows'] if r['name'] == 'NPU 구매 지원')
        self.assertEqual(npu['government_raw'], '-')
        self.assertIsNone(npu['government_value'])

    def test_total_mismatch_writes_nothing(self):
        p = self.data / 'source' / 'budget-amendment.md'
        p.write_text(p.read_text(encoding='utf-8').replace('<td>△410</td>', '<td>△999</td>'), encoding='utf-8')
        r = run(self.data, 'build')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('합계 대조 실패', r.stderr)
        self.assertFalse((self.data / 'rows.json').exists())

    def test_opinions_merged_and_tagged(self):
        d = self.build()
        self.assertEqual(len(d['opinions']), 2)                    # 두 문서의 같은 목록은 하나로
        self.assertEqual(len(d['opinions'][0]['sources']), 2)
        self.assertEqual(d['opinions'][0]['ministries'], ['가상부'])
        self.assertEqual(d['opinions'][1]['ministries'], [])       # '국회에 보고' 는 소관 아님

    def test_search_ministry_and_stale_source(self):
        self.build()
        r = json.loads(run(self.data, 'search', 'gpu임차').stdout)
        self.assertEqual(r['total'], 1)
        self.assertEqual(r['results'][0]['line'] > 0, True)
        self.assertEqual(len(r['opinions']), 1)
        m = json.loads(run(self.data, 'ministry', '가상부').stdout)
        self.assertEqual(m['totals_million_won']['세출 감액'], -309.8)
        p = self.data / 'source' / 'fund-amendment.md'
        p.write_text(p.read_text(encoding='utf-8') + '\n', encoding='utf-8')
        r = run(self.data, 'search', 'gpu')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('원문이 바뀌었거나', r.stderr)

    def test_real_2027_data_is_current(self):
        r = run(REAL, 'verify')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)['tables_checked'], 8)


if __name__ == '__main__':
    unittest.main(verbosity=2)

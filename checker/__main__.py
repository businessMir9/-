"""수출바우처 정산 검수 프로그램

  검수      : python3 -m checker 검수 <파일...> [--정산요청일 2026-12-10] [--업종 식품] [--출력 리포트폴더]
  승인등록  : python3 -m checker 승인등록 <파일...> --업종 식품 [--영문명 "A,B"] [--고유문구 "문구1|문구2"]
  재구축    : python3 -m checker 재구축
  자체검증  : python3 -m checker 자체검증      (승인 자료를 한 건씩 빼고 검사 → 오탐 확인)
"""
import argparse
import datetime as dt
import json
import os
import shutil
import sys
import warnings

warnings.filterwarnings("ignore")

from . import corpus as cp
from . import engine, parsers, report, rules


def cmd_check(a):
    results, unknown = engine.run(a.files, 기준일=a.정산요청일, ocr=not a.ocr끄기, 업종=a.업종)
    for u in unknown:
        print(f"[건너뜀] 지원하지 않는 파일: {u}")
    if not results:
        print("검수할 보고서가 없습니다.")
        return 1
    os.makedirs(a.출력, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    hp = os.path.join(a.출력, f"검수리포트_{stamp}.html")
    open(hp, "w", encoding="utf-8").write(report.render(results))
    open(hp.replace(".html", ".json"), "w", encoding="utf-8").write(report.to_json(results))
    pdf_ok = False
    if not a.pdf끄기:
        try:
            pdf_ok = report.to_pdf(hp, hp.replace(".html", ".pdf"))
        except Exception as e:
            print(f"[PDF 생성 실패] {e}")
    for r in results:
        m = r["main"] or {}
        print(f"\n■ {m.get('참여기업') or r['group']['pdfs']}  →  {r['verdict'][0]} ({r['verdict'][1]})")
        for f in r["findings"]:
            if f["level"] != "참고":
                print(f"   [{f['level']}] {f['category']} · {f['title']}")
    print(f"\n리포트: {hp}" + (f"\nPDF: {hp.replace('.html', '.pdf')}" if pdf_ok else ""))
    return 0


def cmd_register(a):
    man = json.load(open(cp.MANIFEST, encoding="utf-8"))
    ids = [int(c["id"][1:]) for c in man["cases"]]
    cid = f"C{max(ids) + 1:02d}"
    names = []
    first = parsers.parse(a.files[0], ocr=False)
    comp = parsers.norm_company(first.get("참여기업")) or "기업"
    for f in a.files:
        dst = f"{cid}_{comp}_{os.path.basename(f)}"
        shutil.copy(f, os.path.join(cp.SRC, dst))
        names.append(dst)
    entry = {"id": cid, "files": names, "업종": a.업종,
             "영문명": [x.strip() for x in (a.영문명 or "").split(",") if x.strip()],
             "고유문구": [x.strip() for x in (a.고유문구 or "").split("|") if x.strip()]}
    man["cases"].append(entry)
    json.dump(man, open(cp.MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{cid} 등록: {', '.join(names)}")
    cp.build(verbose=False)
    print("기준 데이터 갱신 완료")
    return 0


def cmd_rebuild(a):
    cp.build()
    print("기준 데이터 재구축 완료:", cp.CORPUS)
    return 0


def cmd_selftest(a):
    corpus = cp.load()
    man = json.load(open(cp.MANIFEST, encoding="utf-8"))["cases"]
    results = []
    for m in man:
        gs, _ = engine.group_files([os.path.join(cp.SRC, f) for f in m["files"]])
        r = engine.run_one(gs[0], corpus, ocr=not a.ocr끄기, exclude_id=m["id"], 업종=m.get("업종"))
        results.append(r)
        cnt = {k: sum(1 for f in r["findings"] if f["level"] == k) for k in rules.LEVELS}
        print(f"{m['id']} {str((r['main'] or {}).get('참여기업'))[:14]:14} {r['verdict'][0]:6} "
              + " ".join(f"{k}{v}" for k, v in cnt.items() if v and k != "참고"))
    os.makedirs(a.출력, exist_ok=True)
    hp = os.path.join(a.출력, "자체검증_리포트.html")
    open(hp, "w", encoding="utf-8").write(report.render(results, title="자체검증 – 최종 승인 자료 재검사"))
    print("리포트:", hp)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="checker", description="수출바우처 정산 검수")
    sub = p.add_subparsers(dest="cmd", required=True)
    default_out = os.path.join(os.path.dirname(cp.BASE), "리포트")
    c = sub.add_parser("검수", help="새 자료 검수")
    c.add_argument("files", nargs="+")
    c.add_argument("--정산요청일", help="YYYY-MM-DD (없으면 증빙 서류 날짜로 추정)")
    c.add_argument("--업종", help="참여기업 업종 (예: 식품, 금속주조, 전자통신 …)", choices=list(rules.INDUSTRY_KEYWORDS))
    c.add_argument("--출력", default=default_out)
    c.add_argument("--ocr끄기", action="store_true", help="증빙 이미지 OCR 생략(빠름)")
    c.add_argument("--pdf끄기", action="store_true", help="PDF 리포트 생략")
    c.set_defaults(fn=cmd_check)
    r = sub.add_parser("승인등록", help="최종 승인된 자료를 기준 데이터에 추가")
    r.add_argument("files", nargs="+")
    r.add_argument("--업종", required=True, choices=list(rules.INDUSTRY_KEYWORDS))
    r.add_argument("--영문명")
    r.add_argument("--고유문구")
    r.set_defaults(fn=cmd_register)
    b = sub.add_parser("재구축", help="기준 데이터 다시 만들기")
    b.set_defaults(fn=cmd_rebuild)
    s = sub.add_parser("자체검증", help="승인 자료로 오탐 점검")
    s.add_argument("--출력", default=default_out)
    s.add_argument("--ocr끄기", action="store_true")
    s.set_defaults(fn=cmd_selftest)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())

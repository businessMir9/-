"""파일 묶음 → 검수 결과."""
import datetime as dt
import os

from . import checks, parsers, rules
from . import corpus as cp


def group_files(paths):
    """보고서(xlsx/hwp) 1개 + 결과물 PDF 묶음으로 나눔.
    보고서가 1개면 PDF는 모두 그 보고서에, 여러 개면 파일명에 구매번호·기업명이 들어간 보고서에 붙임."""
    docs = [(p, parsers.detect(p)) for p in paths]
    mains = [(p, t) for p, t in docs if t in ("KIDP", "KODA", "HWP")]
    pdfs = [p for p, t in docs if t == "PDF"]
    unknown = [p for p, t in docs if t is None]
    groups = [{"main": p, "type": t, "pdfs": []} for p, t in mains]
    if len(groups) == 1:
        groups[0]["pdfs"] = pdfs
    else:
        parsed = {g["main"]: parsers.parse(g["main"], ocr=False) for g in groups}
        for pdf in pdfs:
            name = os.path.basename(pdf)
            hit = None
            for g in groups:
                c = parsed[g["main"]]
                keys = [str(c.get("구매번호") or ""), parsers.norm_company(c.get("참여기업"))]
                if any(k and k in parsers.norm_company(name) for k in keys):
                    hit = g
            if hit:
                hit["pdfs"].append(pdf)
            else:
                groups.append({"main": None, "type": "PDF", "pdfs": [pdf]})
    return groups, unknown


def run_one(group, corpus, 기준일=None, ocr=True, exclude_id=None, 업종=None):
    corp = [c for c in corpus if c["id"] != exclude_id]
    pdfs = [parsers.parse_pdf(p) for p in group["pdfs"]]
    main = parsers.parse(group["main"], ocr=ocr) if group["main"] else None
    findings = []
    기준일_출처 = "지정"
    if not 기준일:
        ev = (main or {}).get("증빙") or {}
        dep = [i.get("거래일") or i.get("발급일") for v in ev.values() for i in v]
        dep = [x for x in dep if x]
        if dep:
            기준일, 기준일_출처 = max(dep), "증빙 서류 중 가장 늦은 날짜(OCR) – 정산요청일을 지정하면 더 정확"
        else:
            기준일, 기준일_출처 = dt.date.today().isoformat(), "오늘"
    if group["type"] == "KIDP":
        findings += checks.check_kidp(main, pdfs, corp, 기준일)
    elif group["type"] == "KODA":
        findings += checks.check_koda(main, corp, 기준일)
    elif group["type"] == "HWP":
        findings += checks.check_hwp(main, pdfs, corp, 기준일)
    else:
        for p in pdfs:
            findings += checks.check_pdf(p, None, corp)
    # 공통: 표절·재사용
    texts = {}
    if main:
        texts.update({k: str(v) for k, v in (main.get("텍스트") or {}).items() if v})
    for p in pdfs:
        texts[f"결과물PDF:{p['파일']}" if len(pdfs) > 1 else "결과물PDF"] = p["텍스트전체"]
    sub = {"기업키": parsers.norm_company(main.get("참여기업")) if main else "",
           "구매번호": main.get("구매번호") if main else None, "텍스트": texts, "업종": 업종}
    findings += checks.check_entities(sub, corp)
    findings += checks.check_similarity(sub, corp)
    findings += checks.check_typos(sub, corp)
    findings += checks.check_industry(sub, corp)
    findings += checks.check_plag_rate(sub, corp)
    typos = [t for t in rules.KNOWN_TYPOS if any(t in v for v in texts.values())]
    findings.sort(key=lambda f: -rules.LEVELS[f["level"]])
    return {"group": group, "main": main, "pdfs": pdfs, "findings": findings,
            "추정업종": sub.get("추정업종"), "texts": texts, "marks": sub.get("marks", {}), "typos": typos, "verdict": verdict(findings), "기준일": 기준일, "기준일_출처": 기준일_출처}


def verdict(findings):
    lv = {f["level"] for f in findings}
    if "고위험" in lv:
        return ("고위험", "다른 기업 정보 혼입·증빙 재사용 등 – 정산 불가 및 부정 의심 위험")
    if "오류" in lv:
        return ("정산 불가", "정산 기준 위반 – 수정·보완 후 제출")
    if "경고" in lv:
        return ("보완 권고", "다른 기업과 같은 문장 등 강화된 기준에서 지적될 수 있음 – 수정 권장")
    if "주의" in lv:
        return ("확인 필요", "정산 기준은 충족, 일부 항목 확인 필요")
    return ("적합", "정산 기준 충족")


def run(paths, 기준일=None, ocr=True, 업종=None):
    corpus = cp.load()
    groups, unknown = group_files(paths)
    return [run_one(g, corpus, 기준일, ocr=ocr, 업종=업종) for g in groups], unknown

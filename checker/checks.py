"""검수 규칙. 각 함수는 Finding 목록을 돌려줍니다."""
import datetime as dt
import re
from collections import defaultdict

from . import corpus as cp
from . import parsers, rules


def F(level, cat, title, detail="", ref=None):
    return {"level": level, "category": cat, "title": title, "detail": detail, "ref": ref}


def d(s):
    return dt.date.fromisoformat(s) if s else None


def workdays(a, b):
    if not a or not b or b < a:
        return 0
    return sum(1 for i in range((b - a).days + 1) if (a + dt.timedelta(i)).weekday() < 5)


# ════════════════════════════════════════════════════════════
# KIDP 디자인개발
# ════════════════════════════════════════════════════════════
def check_kidp(c, pdfs, corpus, 기준일):
    out = []
    C = "기재사항"
    # 필수 기재
    req = {"과제명": c["과제명"], "구매번호": c["구매번호"], "계약시작일": c["계약기간"][0], "계약종료일": c["계약기간"][1],
           "개발필요성": c["텍스트"]["개발필요성"], "최종결과물": c["텍스트"]["최종결과물"], "기대효과": c["텍스트"]["기대효과"],
           "참여기업사업명": c["참여기업사업명"], "계약금액": c["계약금액"]}
    miss = [k for k, v in req.items() if v in (None, "", 0, "-")]
    if not c["구분"] or c["구분"] in ("선택", "-"):
        miss.append("계약범위 구분")
    if miss:
        out.append(F("오류", C, "필수 항목 미기재", ", ".join(miss) + " – 결과보고서 내용 미기입 시 정산 불가"))
    if c["양식버전"] != "2026":
        out.append(F("참고", C, "이전 연도 양식 사용", "구양식으로도 승인된 사례가 있음(C14). 최신 양식 사용 권장"))
    s, e = d(c["계약기간"][0]), d(c["계약기간"][1])
    if s and e and e < s:
        out.append(F("오류", C, "계약종료일이 시작일보다 빠름", f"{s} ~ {e}"))
    m = re.match(r"B(\d{8})-", str(c["구매번호"] or ""))
    if m and s:
        bd = dt.datetime.strptime(m[1], "%Y%m%d").date()
        if abs((s - bd).days) > 7:
            out.append(F("주의", C, "구매번호 날짜와 계약시작일 차이", f"구매번호 {bd} / 계약시작 {s}"))
    if c["분야"] and c["분야"] not in [x for x in c["선정분야목록"] if x]:
        out.append(F("오류", "정산범위", "선정되지 않은 분야로 수행", f"분야 '{c['분야']}' / 선정분야 {c['선정분야목록']}"))

    # ── 정산 범위 ──
    C = "정산범위"
    kind = c["구분"]
    if kind and kind not in rules.RATE_TABLE_BY_TYPE:
        out.append(F("오류", C, "서비스 구분이 디자인개발 범위가 아님", f"구분 '{kind}'"))
    allt = " ".join(str(v or "") for v in c["텍스트"].values())
    if not re.search(r"영문|영어|일문|일본어|중문|중국어|다국어|외국어|해외|글로벌|English|global", allt, re.I):
        out.append(F("참고", C, "보고서에 외국어·해외 결과물이라는 표현이 없음",
                     "외국어 결과물(외국어 카탈로그·포장·홈페이지·상세페이지)만 정산 범위"))
    if not pdfs:
        out.append(F("참고", "결과물", "결과물 원본(PDF) 미제출",
                     "보고서에 들어간 이미지는 해상도가 낮아 문구 검사를 할 수 없음. 원본 PDF를 같이 넣으면 언어·쪽수·문구 혼입까지 검사"))

    # ── 금액 산출 ──
    C = "금액산출"
    L, D, G, T = c["인건비"], c["직접비합계"], c["일반관리비합계"], c["계약금액"]
    if T and L + D + G != T:
        out.append(F("오류", C, "계약금액 ≠ 인건비+직접비+일반관리비", f"{L:,}+{D:,}+{G:,} = {L+D+G:,} / 계약금액 {T:,}"))
    if L and G > int(L * rules.KIDP_GA_MAX):
        out.append(F("오류", C, "일반관리비 15% 한도 초과", f"일반관리비 {G:,} > 인건비×15% {int(L*0.15):,}"))
    lim = rules.kidp_limit(kind, c["수량"])
    if lim and T > lim:
        out.append(F("오류", C, "정산한도 초과", f"{kind} {c['수량'] or ''} → 한도 {lim:,} / 계약 {T:,}"))
    if kind == "카탈로그" and not c["수량"]:
        out.append(F("오류", C, "카탈로그 페이지 수 미기재", "페이지 수로 정산한도가 정해짐"))
    if kind == "카탈로그" and c["수량"] and c["수량"] < 8:
        out.append(F("오류", "정산범위", f"카탈로그 {c['수량']}p – 최소 8p 미만", "가이드: 최소 8p, 1p당 25만원, 최대 24p"))
    if kind == "카탈로그" and c["수량"] and c["수량"] % 4:
        out.append(F("주의", "정산범위", f"카탈로그 {c['수량']}p – 4의 배수가 아님", "종이 카탈로그는 4의 배수"))
    if kind == "패키지" and c["수량"] and c["수량"] > 3:
        out.append(F("오류", "정산범위", f"패키지 {c['수량']}종 – 최대 3종"))
    if c["인력합계"] is not None and c["인력합계"] != L:
        out.append(F("오류", C, "인건비 소계 ≠ 전문인력 인건비 상세내역 합계", f"{L:,} / {c['인력합계']:,}"))
    if sum(p["금액"] for p in c["투입"]) != L:
        out.append(F("오류", C, "인력별 인건비 합 ≠ 인건비 소계",
                     f"인력별 합 {sum(p['금액'] for p in c['투입']):,} / 소계 {L:,}"))
    if T and c["부가세"] and c["부가세"] != int(T * 0.1):
        out.append(F("오류", C, "부가세가 계약금액의 10%가 아님", f"{c['부가세']:,}"))
    if [x for x in c["직접비항목명"]] != rules.KIDP_DIRECT_ITEMS and any(c["직접비항목명"]):
        out.append(F("오류", C, "직접비 항목명 임의 수정", str(c["직접비항목명"])))
    if [x for x in c["일반관리비항목명"]] != rules.KIDP_GA_ITEMS and any(c["일반관리비항목명"]):
        out.append(F("오류", C, "일반관리비 항목명 임의 수정", str(c["일반관리비항목명"])))
    for k, v in c["직접비"].items():
        if not v["업체"] or "기재" in str(v["업체"]):
            out.append(F("오류", C, f"직접비({k}) 지급 업체명 미기재"))
        if not v["내역"] or "기재" in str(v["내역"]):
            out.append(F("오류", C, f"직접비({k}) 세부내역 미기재"))
    if T and L:
        share = L / T
        lo, hi = rules.KIDP_LABOR_SHARE
        if D == 0 and not lo <= share <= hi:
            out.append(F("주의", C, f"인건비 비중 {share:.1%} – 승인 사례 범위(87.0~87.6%) 밖",
                         "일반관리비 과다/과소 또는 산출 오류 가능성"))

    # ── 전문인력 ──
    C = "전문인력"
    prefer = rules.RATE_TABLE_BY_TYPE.get(kind, "시각")
    names_in_items = set()
    for it in c["인건비항목"].values():
        names_in_items |= {n for n in re.split(r"[,\s/]+", str(it["인력"] or "")) if n and "기재" not in n}
    used = {p["성명"] for p in c["투입"]}
    if names_in_items and names_in_items != used:
        out.append(F("주의", C, "세부산출내역 참여인력과 인건비 산출 인력이 다름",
                     f"세부산출내역: {', '.join(sorted(names_in_items))} / 금액 있는 인력: {', '.join(sorted(used))}"))
    for p in c["투입"]:
        if p["일수"] is None:
            out.append(F("오류", C, f"{p['성명']} 인건비가 노임단가×일수로 맞지 않음", f"{p['등급']} {p['금액']:,}원"))
        elif p["단가표"] != prefer:
            out.append(F("주의", C, f"{p['성명']} 적용 단가표가 '{p['단가표']}' (일반적으로 {kind}는 '{prefer}')",
                         f"{p['단가']:,}원 × {p['일수']}일"))
    in_field = sum(1 for p in c["전문인력"] if p["분야"] == c["분야"])
    if c["분야"] and c["전문인력"] and in_field < 3:
        out.append(F("오류", C, f"'{c['분야']}' 분야 전문인력 {in_field}명 – 최소 3명", "가이드: 해당 분야 전문인력 3인 이상"))
    if kind == "홈페이지 B안":
        dev = str(c["텍스트"]["최종결과물"] or "").split("[개발내용]")
        n = len(re.findall(r"^\s*\d+\s*\.", dev[1], re.M)) if len(dev) > 1 else 0
        if n < 2:
            out.append(F("주의", "정산범위", f"홈페이지 B안 개발 시스템 {n}개 기재", "가이드: B안은 필수 시스템 2개 이상"))
    seen = defaultdict(set)
    for p in c["전문인력"]:
        seen[p["성명"]].add(p["분야"])
    for n, fs in seen.items():
        if len(fs) > 1:
            out.append(F("오류", C, f"{n} 수행분야 중복(1인 1분야)", ", ".join(map(str, fs))))
    for p in c["투입"]:
        st = next((x for x in c["전문인력"] if x["성명"] == p["성명"]), {})
        if st.get("분야") and st["분야"] != c["분야"]:
            out.append(F("주의", C, f"{p['성명']} 수행분야({st['분야']})가 과제 분야({c['분야']})와 다름"))
        y = _career(st.get("경력"))
        if y is not None and p["등급"] in rules.GRADE_MIN_YEARS and y < rules.GRADE_MIN_YEARS[p["등급"]]:
            out.append(F("오류", C, f"{p['성명']} 등급({p['등급']})보다 경력({st.get('경력')})이 짧음",
                         "등급 상향 기재 → 인건비 과다 청구"))
        nb = str(st.get("비고") or "")
        if nb:
            out += _staff_period(p, nb, c["계약기간"])
    out += _ledger(c, corpus)

    # ── 증빙 ──
    C = "증빙"
    ev = c["증빙"]
    need = ["전문인력확인서", "4대보험 자격확인서", "용역대가 산출내역서", "부가세 입금증"]
    if D:
        need.insert(0, "직접비 증빙")
    for k in need:
        if not ev.get(k):
            out.append(F("오류", C, f"{k} 미첨부", "미첨부 시 정산 불가"))
    ref = d(기준일)
    for k in ("전문인력확인서", "4대보험 자격확인서"):
        lst = ev.get(k, [])
        if not lst or "발급일" not in lst[0]:
            continue
        iss = [i["발급일"] for i in lst if i.get("발급일")]
        if not iss:
            out.append(F("참고", C, f"{k} 발급일을 읽지 못함(OCR)", "발급일 30일 이내 여부 육안 확인"))
            continue
        last = d(max(iss))
        if (ref - last).days > rules.EVIDENCE_MAX_AGE_DAYS:
            out.append(F("오류", C, f"{k} 발급일 {last} – 기준일({기준일})보다 30일 넘게 이전(OCR)",
                         "정산요청일 기준 30일 이내 발급 서류만 인정"))
        else:
            out.append(F("참고", C, f"{k} 발급일 {last} (기준일 {기준일}, {(ref-last).days}일 전)"))
    for i in ev.get("부가세 입금증", []):
        if "발급일" not in i:
            continue
        dep = i.get("거래일") or i.get("발급일")
        if dep and s and dep < c["계약기간"][0]:
            out.append(F("주의", C, f"부가세 입금일({dep})이 계약시작일 이전(OCR)", "서비스 완료 후 송금한 입금증 필요"))
        elif dep:
            out.append(F("참고", C, f"부가세 입금일 {dep}"))
        if c["부가세"] and c["부가세"] not in i.get("ocr_amounts", []):
            out.append(F("참고", C, f"부가세 입금증에서 금액 {c['부가세']:,}원을 읽지 못함(OCR)",
                         f"읽은 금액: {', '.join(f'{a:,}' for a in i['ocr_amounts'][:6]) or '없음'} – 육안 확인"))
    # 다른 건의 증빙 재사용 (용역대가·부가세는 건마다 달라야 함)
    for k in ("용역대가 산출내역서", "부가세 입금증", "직접비 증빙"):
        for i in ev.get(k, []):
            for oc in corpus:
                if oc.get("구매번호") == c["구매번호"]:
                    continue
                if i["md5"] in (oc.get("증빙이미지", {}).get(k) or []):
                    out.append(F("고위험", C, f"{k} 이미지가 다른 승인 건과 동일", f"{oc['id']} {oc['참여기업']}", oc["id"]))
    # 중복 청구
    for oc in corpus:
        if c["구매번호"] and oc.get("구매번호") == c["구매번호"]:
            out.append(F("경고", "기재사항", "이미 승인된 구매번호", f"{oc['id']} {oc['참여기업']} – 중복 청구 여부 확인", oc["id"]))
    # 결과물 이미지 재사용
    out += _image_reuse(c, corpus)
    # 결과물 PDF
    for p in pdfs:
        out += check_pdf(p, c, corpus)
    return out


def _career(v):
    if v in (None, ""):
        return None
    sv = str(v)
    y, _, m = sv.partition(".")
    try:
        return int(y) + (int(m) if m else 0) / 12
    except ValueError:
        return None


def _staff_period(p, nb, period):
    out = []
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{2})\s*[-~]\s*(?:(\d{2})\.)?(\d{2})\.(\d{2})", nb)
    if m:
        a = dt.date(2000 + int(m[1]), int(m[2]), int(m[3]))
        b = dt.date(2000 + int(m[4]) if m[4] else a.year, int(m[5]), int(m[6]))
        s, e = d(period[0]), d(period[1])
        a2, b2 = max(a, s) if s else a, min(b, e) if e else b
        wd = workdays(a2, b2)
        if p["일수"] and p["일수"] > wd:
            out.append(F("오류", "전문인력", f"{p['성명']} 근무기간 중 근무일({wd}일)보다 투입일수({p['일수']}일)가 많음", nb))
        else:
            out.append(F("주의", "전문인력", f"{p['성명']} 계약기간 중 일부만 근무 – 근무일 {wd}일 중 {p['일수']}일 투입", nb))
        return out
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{2})\s*(입사|까지|퇴사)", nb)
    if m:
        dd = f"20{m[1]}-{m[2]}-{m[3]}"
        s, e = period
        if m[4] == "입사" and s and dd > s:
            out.append(F("주의", "전문인력", f"{p['성명']} 계약기간 중 입사({dd})", "입사 이후 투입분만 인정"))
        if m[4] != "입사" and e and dd < e:
            if s and dd < s:
                out.append(F("오류", "전문인력", f"{p['성명']} 계약시작 전 퇴사({dd})한 인력에 인건비 청구", nb))
            else:
                out.append(F("주의", "전문인력", f"{p['성명']} 계약기간 중 퇴사({dd})", "퇴사 전 투입분만 인정"))
    return out


def _ledger(c, corpus):
    """같은 인력의 동시 투입 과다"""
    out = []
    s, e = d(c["계약기간"][0]), d(c["계약기간"][1])
    if not s or not e:
        return out
    for p in c["투입"]:
        rows = [(s, e, p["일수"] or 0, "이번 건")]
        for oc in corpus:
            if oc.get("구매번호") == c["구매번호"] or not oc.get("계약기간") or not oc["계약기간"][0]:
                continue
            os_, oe = d(oc["계약기간"][0]), d(oc["계약기간"][1])
            if os_ <= e and oe >= s:
                for q in oc.get("투입", []):
                    if q["성명"] == p["성명"]:
                        rows.append((os_, oe, q["일수"] or 0, f"{oc['id']} {oc['참여기업']}"))
        if len(rows) < 2:
            continue
        a, b = min(r[0] for r in rows), max(r[1] for r in rows)
        wd = workdays(a, b)
        tot = sum(r[2] for r in rows)
        detail = f"{a}~{b} 근무일 {wd}일 / 겹치는 {len(rows)}건 합계 {tot:.1f}일: " + \
                 ", ".join(f"{r[3]} {r[2]}일" for r in rows)
        if tot > wd:
            out.append(F("오류", "전문인력", f"{p['성명']} 동시 투입일수가 근무일수 초과", detail))
        elif tot > wd * 0.7:
            out.append(F("주의", "전문인력", f"{p['성명']} 동시 투입 비율 {tot/wd:.0%}", detail))
    # 월 22일·연 264일 (투입일수를 계약기간 근무일에 고르게 배분)
    for p in c["투입"]:
        rows = [(s, e, p["일수"] or 0)]
        for oc in corpus:
            if oc.get("구매번호") == c["구매번호"] or not (oc.get("계약기간") or [None])[0]:
                continue
            for q in oc.get("투입", []):
                if q["성명"] == p["성명"]:
                    rows.append((d(oc["계약기간"][0]), d(oc["계약기간"][1]), q["일수"] or 0))
        mon, yr = defaultdict(float), defaultdict(float)
        for a, b, dd in rows:
            wd = workdays(a, b)
            for i in range((b - a).days + 1) if wd else []:
                t = a + dt.timedelta(i)
                if t.weekday() < 5:
                    mon[t.strftime("%Y-%m")] += dd / wd
                    yr[t.year] += dd / wd
        over = [f"{k}: {v:.1f}일" for k, v in sorted(mon.items()) if v > 22]
        if over:
            out.append(F("참고", "전문인력", f"{p['성명']} 월 투입 22일 초과 추정", ", ".join(over) + " (계약기간 균등 배분 기준)"))
        for y, v in yr.items():
            if v > 264:
                out.append(F("오류", "전문인력", f"{p['성명']} {y}년 투입 {v:.0f}일 – 연 264일 초과"))
    return out


def _hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _image_reuse(c, corpus):
    out = []
    key = parsers.norm_company(c["참여기업"])
    for i in c["결과물이미지"]:
        for oc in corpus:
            if oc.get("구매번호") == c["구매번호"]:
                continue
            same = oc.get("기업키") == key
            for j in oc.get("결과물이미지", []):
                if i["md5"] == j["md5"]:
                    out.append(F("참고" if same else "고위험", "표절·재사용",
                                 "결과물 이미지가 다른 승인 건과 동일" + (" (같은 기업)" if same else ""),
                                 f"{oc['id']} {oc['참여기업']}", oc["id"]))
                elif i.get("dhash") and j.get("dhash") and _hamming(i["dhash"], j["dhash"]) <= 4 and not same:
                    out.append(F("경고", "표절·재사용", "결과물 이미지가 다른 승인 건과 매우 비슷함",
                                 f"{oc['id']} {oc['참여기업']} (유사도 해시 차이 {_hamming(i['dhash'], j['dhash'])})", oc["id"]))
    return _dedup(out)


# ════════════════════════════════════════════════════════════
# 결과물 PDF
# ════════════════════════════════════════════════════════════
def check_pdf(p, c, corpus, research=False):
    out = []
    C = "결과물"
    hn = len(re.findall(r"[가-힣]", p["텍스트전체"]))
    if research:
        pass
    elif p["언어"] == "한국어":
        out.append(F("오류", "정산범위", f"결과물 PDF({p['파일']})가 한국어 위주", f"언어 비율 {p['언어비율']} – 외국어 결과물만 정산 범위"))
    else:
        out.append(F("참고", C, f"결과물 언어: {p['언어']}", f"{p['파일']} 언어 비율 {p['언어비율']}"))
        if hn > 30:
            out.append(F("오류", "정산범위", f"결과물에 한글 {hn}자 포함", "가이드: 한글 혼용 결과물 불인정(BI·CI 매뉴얼 제외)"))
        elif hn:
            out.append(F("주의", "정산범위", f"결과물에 한글 {hn}자 포함", "한글 혼용 여부 확인"))
    if c and c.get("구분") == "카탈로그" and c.get("수량"):
        if p["쪽수"] != c["수량"]:
            out.append(F("오류", C, f"결과물 쪽수({p['쪽수']}p)와 계약 페이지 수({c['수량']}p)가 다름",
                         f"{p['장수']}장(펼침면 {p['펼침면']}장은 2쪽으로 계산)"))
        else:
            out.append(F("참고", C, f"결과물 쪽수 {p['쪽수']}p = 계약 페이지 수"))
    # 문서 안 문단 중복
    lines = [re.sub(r"\s+", " ", x).strip() for x in p["텍스트전체"].split("\n")]
    cnt = defaultdict(int)
    for x in lines:
        if len(x) >= 40:
            cnt[x] += 1
    dup = [x for x, n in cnt.items() if n > 1]
    if dup:
        out.append(F("주의", C, f"결과물 안에 같은 문단이 반복됨 ({len(dup)}개)", " / ".join(x[:80] for x in dup[:3])))
    return out


# ════════════════════════════════════════════════════════════
# KODA 광고
# ════════════════════════════════════════════════════════════
def check_koda(c, corpus, 기준일):
    out = []
    C = "기재사항"
    if not c["구매번호"]:
        out.append(F("오류", C, "서비스구매번호 미기재"))
    if not c["정산요청금액"]:
        out.append(F("오류", C, "정산 요청 금액 미기재"))
    s, e = c["계약기간"]
    if not s:
        out.append(F("오류", C, "서비스 계약기간을 읽을 수 없음", str(c["계약기간_원문"])))
    way = c["목표"]["광고방식"]
    C = "정산범위"
    if way not in rules.KODA_KPI:
        out.append(F("오류", C, f"광고 방식 '{way}'이 정해진 방식이 아님", ", ".join(rules.KODA_KPI)))
    if c["최종광고방식"] and c["최종광고방식"] != way:
        out.append(F("오류", C, "목표 광고방식과 최종결과 광고방식이 다름", f"{way} / {c['최종광고방식']}"))
    # 권역 ↔ 지역
    region = c["목표"]["권역"]
    countries = [k for k in rules.COUNTRY_REGION if k in str(c["목표"]["지역"] or "")]
    wrong = [k for k in countries if rules.COUNTRY_REGION[k] != region]
    if wrong:
        out.append(F("주의", C, f"광고 권역({region})과 다른 권역 국가 포함",
                     ", ".join(f"{k}({rules.COUNTRY_REGION[k]})" for k in wrong) + " – 권역 기재 확인"))
    acc = " ".join(c["노출계정"])
    for k, v in {"vietnam": "베트남", "japan": "일본", "jp": "일본", "usa": "미국", "china": "중국"}.items():
        if re.search(rf"[._]{k}\b", acc, re.I) and v not in str(c["목표"]["지역"] or ""):
            out.append(F("주의", C, f"노출 계정이 '{v}' 계정인데 광고 지역에 없음", acc))
    # KPI
    C = "성과지표"
    prop, fin = c["제안KPI"], c["최종KPI"]
    for k, pv in prop.items():
        pv_n, fv = parsers.num(pv), fin.get(k)
        if pv_n and isinstance(pv, (int, float)):
            if fv in (None, "", "-"):
                out.append(F("오류", C, f"KPI '{k}' 최종 결과 미기재", f"제안 {pv:,}"))
            elif parsers.num(fv) < pv_n:
                out.append(F("오류", C, f"KPI '{k}' 미달", f"제안 {pv_n:,.0f} → 결과 {parsers.num(fv):,.0f}"))
    n_post = parsers.num(fin.get("콘텐츠(게시글) 수량"))
    urls = [x["url"] for x in c["게시물"]]
    if n_post and len(urls) < n_post:
        out.append(F("오류", C, "보고한 게시글 수보다 증빙 URL이 적음", f"보고 {n_post:.0f} / URL {len(urls)}"))
    dupu = {u for u in urls if urls.count(u) > 1}
    if dupu:
        out.append(F("오류", C, "같은 게시물 URL이 중복 기재됨", ", ".join(list(dupu)[:5])))
    likes = [x["좋아요"] for x in c["게시물"] if x["좋아요"] is not None]
    rep = parsers.num(fin.get("좋아요수"))
    if likes and rep:
        sm = sum(likes)
        if abs(sm - rep) / rep > rules.KPI_TOLERANCE:
            out.append(F("주의", C, "보고한 좋아요 수와 게시물별 좋아요 합계가 다름",
                         f"보고 {rep:,.0f} / URL별 합계 {sm:,} (승인 사례 C06도 차이 있음 → 근거 자료 보완 권장)"))
    # 공식형 KPI
    if n_post:
        pp = parsers.num(prop.get("콘텐츠(게시글) 수량"))
        formula = [k for k in ("좋아요수", "노출수") if pp and parsers.num(prop.get(k)) in (pp * 10, pp * 100)]
        if formula:
            out.append(F("참고", C, "제안 KPI가 게시글 수의 배수(×10, ×100)로 작성됨", ", ".join(formula) + " – 근거 있는 목표치 권장"))
    # 대시보드 증빙
    C = "증빙"
    dash = [i for i in c["이미지"] if i["시트"].startswith("5.")]
    if not dash:
        out.append(F("오류", C, "매체 관리자 화면(대시보드) 캡처 미첨부"))
    else:
        out.append(F("참고", C, f"대시보드 캡처 {len(dash)}장 – 보고 수치와 육안 대조 필요",
                     "C06은 보고 노출 6,400 / 대시보드 조회 4,569, 보고 클릭 156 / 대시보드 34로 차이가 있었음"))
    if not [i for i in c["이미지"] if i["시트"].startswith("6.")]:
        out.append(F("오류", C, "세부 광고 게재 증빙 이미지 미첨부"))
    if not [i for i in c["이미지"] if i["시트"].startswith("3.")]:
        out.append(F("오류", C, "광고 시안 미첨부"))
    return out


# ════════════════════════════════════════════════════════════
# HWP (조사/컨설팅 등)
# ════════════════════════════════════════════════════════════
def check_hwp(c, pdfs, corpus, 기준일):
    out = []
    cat = c["서비스분야"]
    if not cat:
        out.append(F("오류", "정산범위", "서비스 분야를 확인할 수 없음", "서비스 분류표의 대분류 기재 필요"))
    else:
        kw = rules.SERVICE_CATALOG[cat]["키워드"]
        body = " ".join([str(c.get("지원내용") or "")] + list(c["텍스트"].values()))
        if not any(k in body for k in kw):
            out.append(F("주의", "정산범위", f"지원 내용이 '{cat}' 소분류 키워드와 맞지 않음", "키워드: " + ", ".join(kw)))
    if c["계약금액"] and c["정산요청금액"] and c["정산요청금액"] > c["계약금액"]:
        out.append(F("오류", "금액산출", "정산요청금액 > 계약금액"))
    if not c["정산요청금액"]:
        out.append(F("오류", "기재사항", "정산 요청 금액을 읽을 수 없음"))
    s, e = c["계약기간"]
    if not s:
        out.append(F("오류", "기재사항", "과업기간 미기재"))
    elif c["보고일"] and c["보고일"] < e:
        out.append(F("주의", "기재사항", "보고일이 과업 종료일보다 빠름", f"보고일 {c['보고일']} / 종료 {e}"))
    if s and e and cat == "조사/일반 컨설팅" and workdays(d(s), d(e)) < 15:
        out.append(F("주의", "정산범위", "과업기간이 짧음", f"근무일 {workdays(d(s), d(e))}일"))
    if re.search(r"참조|별첨|첨부", c["텍스트"].get("결과", "")) and not pdfs:
        out.append(F("주의", "증빙", "결과에 '완료 보고서 참조'라고 되어 있으나 상세 보고서 미제출",
                     "상세 보고서 원본(PDF)을 같이 넣으면 표절·타사 정보 혼입까지 검사"))
    for k in ("목적", "내용", "결과"):
        if not c["텍스트"].get(k):
            out.append(F("오류", "기재사항", f"'{k}' 미기재"))
    min_p = 80 if cat == "조사/일반 컨설팅" else 60 if cat == "브랜드 개발/관리" else 0
    for p in pdfs:
        out += check_pdf(p, None, corpus, research=True)
        if min_p and p["장수"] <= min_p:
            out.append(F("오류", "정산범위", f"상세 보고서 {p['장수']}p – {min_p}p 이하 불인정", f"가이드: {cat} 보고서 {min_p}p 이하 정산 불가"))
    if (c["정산요청금액"] or 0) > 20000000:
        out.append(F("참고", "기재사항", "2,000만원 초과 – 사업수행계획서 사전 승인 여부 확인"))
    return out


def words6(t):
    w = re.sub(r"[^\w\s]", " ", str(t or "")).split()
    return {" ".join(w[i:i + 6]) for i in range(len(w) - 5)}


def check_plag_rate(sub, corpus):
    """6어절 기준 표절률 (컨설팅·조사 보고서 기준: 타인 30%, 자기 50%)"""
    out = []
    mine = set()
    for k, t in sub["텍스트"].items():
        if k.startswith("결과물PDF"):
            mine |= words6(t)
    if len(mine) < 50:
        return out
    for oc in corpus:
        if oc.get("구매번호") and oc.get("구매번호") == sub.get("구매번호"):
            continue
        os_ = set()
        for t in oc["텍스트"].values():
            os_ |= words6(t)
        r = len(mine & os_) / len(mine)
        same = oc.get("기업키") == sub["기업키"]
        if same and r >= 0.5:
            out.append(F("오류", "표절·재사용", f"자기표절률 {r:.0%} (같은 기업 {oc['id']}) – 50% 이상 불인정", ref=oc["id"]))
        elif not same and r >= 0.3:
            out.append(F("오류", "표절·재사용", f"표절률 {r:.0%} ({oc['id']} {oc['참여기업']}) – 30% 이상 불인정", "6어절 기준", oc["id"]))
        elif not same and r >= 0.1:
            out.append(F("주의", "표절·재사용", f"표절률 {r:.0%} ({oc['id']} {oc['참여기업']})", "6어절 기준", oc["id"]))
    return out


# ════════════════════════════════════════════════════════════
# 표절·재사용 (모든 유형 공통)
# ════════════════════════════════════════════════════════════
def ngrams(s, n=4):
    s = re.sub(r"\s+", "", str(s or ""))
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def jaccard(a, b):
    A, B = ngrams(a), ngrams(b)
    return len(A & B) / len(A | B) if A and B else 0.0


def check_similarity(sub, corpus):
    """sub: {'기업키', '구매번호', '텍스트': {필드: 텍스트}}"""
    out = []
    key = sub["기업키"]
    texts = sub["텍스트"]
    # 기능 명세 줄('- 카테고리 관리' 같은 개발 항목)은 기업 공통 표현이라 비교에서 제외
    def spec_lines(t):
        return {re.sub(r"\s+", "", re.sub(r"^\s*[-·•]\s*", "", ln)) for ln in str(t).split("\n")
                if re.match(r"^\s*[-·•]", ln) and len(ln.strip()) < 60}
    common_expr = set()
    for t in texts.values():
        common_expr |= spec_lines(t)
    for oc in corpus:
        for t in oc["텍스트"].values():
            common_expr |= spec_lines(t)
    for field, txt in texts.items():
        sents = [x for x in cp.sentences(txt) if x not in common_expr]
        if not sents:
            continue
        for oc in corpus:
            if oc.get("구매번호") and oc.get("구매번호") == sub.get("구매번호"):
                continue
            same = oc.get("기업키") == key
            o_all = set()
            for v in oc["문장"].values():
                o_all |= set(v)
            common = [x for x in sents if x in o_all]
            jac = max((jaccard(txt, ot) for ok, ot in oc["텍스트"].items()
                       if ok == field or field == "결과물PDF" or ok == "결과물PDF"), default=0)
            if not common and jac < rules.SIM_NOTICE:
                continue
            if same:
                for x in common:
                    sub.setdefault("marks", {}).setdefault(x, []).append({"id": oc["id"], "co": oc["참여기업"], "same": True})
                if common:
                    out.append(F("참고", "표절·재사용", f"[{field}] 같은 기업의 이전 승인 건과 같은 문장 {len(common)}개",
                                 f"{oc['id']} {oc['구분'] or ''}", oc["id"]))
                continue
            for x in common:
                sub.setdefault("marks", {}).setdefault(x, []).append({"id": oc["id"], "co": oc["참여기업"], "same": same})
            whole = common and len(common) == len(sents)
            lvl = "경고" if (common or jac >= rules.SIM_WARN) else "주의"   # 같은 문장 재사용 → 보완 권고
            if lvl == "주의" and len(common) <= 1 and jac < rules.SIM_NOTICE:
                lvl = "참고"  # 공통 문장 1개만 겹침
            if lvl == "주의" and not common and jac < 0.2 and any(x in common_expr for x in cp.sentences(txt)):
                continue  # 공통 표현(기능 명세)만으로 비슷해진 경우
            title = (f"[{field}] 다른 기업 승인 건과 칸 전체가 같음" if whole else
                     f"[{field}] 다른 기업 승인 건과 같은 문장 {len(common)}개 (음영 표시)" if common else
                     f"[{field}] 다른 기업 승인 건과 표현이 비슷함")
            ex = (" / 예: “" + common[0][:60] + "…”") if common else ""
            out.append(F(lvl, "표절·재사용", title,
                         f"{oc['id']} {oc['참여기업']} ({oc['업종'] or '-'}) · 유사도 {jac:.0%}{ex}", oc["id"]))
    return out


def check_typos(sub, corpus):
    out = []
    key = sub["기업키"]
    alltxt = " ".join(sub["텍스트"].values())
    for t in rules.KNOWN_TYPOS:
        if t not in alltxt:
            continue
        others = [oc for oc in corpus if oc.get("기업키") != key and any(t in v for v in oc["텍스트"].values())]
        if others:
            out.append(F("경고", "표절·재사용", f"다른 기업 승인 건과 같은 오타 '{t}'",
                         "같은 오타 반복 = 복사·붙여넣기 흔적: " + ", ".join(f"{o['id']} {o['참여기업']}" for o in others[:4]),
                         others[0]["id"]))
        else:
            out.append(F("참고", "기재사항", f"오타 '{t}'"))
    return out


def check_entities(sub, corpus):
    """다른 기업명·영문명·도메인·고유문구 혼입"""
    out = []
    key = sub["기업키"]
    for field, txt in sub["텍스트"].items():
        low = txt.lower()
        nospace = re.sub(r"\s+", "", txt)
        for oc in corpus:
            if oc.get("기업키") == key:
                continue
            hits = []
            ok = oc.get("기업키") or ""
            if len(ok) >= 3 and ok in parsers.norm_company(nospace):
                hits.append(f"기업명 '{oc['참여기업']}'")
            for en in oc.get("영문명", []):
                if len(en) >= 4 and re.search(r"(?<![A-Za-z])" + re.escape(en.lower()) + r"(?![A-Za-z])", low):
                    hits.append(f"영문명 '{en}'")
            for dm in oc.get("도메인", []):
                if dm.lower() in low:
                    hits.append(f"도메인 '{dm}'")
            for ph in oc.get("고유문구", []):
                if ph.lower() in low:
                    hits.append(f"고유문구 '{ph}'")
            if hits:
                out.append(F("고위험", "표절·재사용", f"[{field}] 다른 기업({oc['참여기업']}) 정보가 들어 있음",
                             ", ".join(sorted(set(hits))) + f" – {oc['id']} 결과물·보고서 재사용 의심", oc["id"]))
    return _dedup(out)


def detect_industry(text):
    sc = {}
    for ind, kws in rules.INDUSTRY_KEYWORDS.items():
        hits = [k for k in kws if _kw_in(k, text)]
        if hits:
            sc[ind] = hits
    return sc


def _kw_in(k, text):
    if re.fullmatch(r"[A-Za-z][A-Za-z ./&-]*", k):
        return re.search(r"(?<![A-Za-z])" + re.escape(k) + r"(?![A-Za-z])", text, re.I) is not None
    return k in text


def check_industry(sub, corpus):
    out = []
    own = sub.get("업종")
    if not own:
        oc = next((o for o in corpus if o.get("기업키") == sub["기업키"] and o.get("업종")), None)
        own = oc["업종"] if oc else None
    alltxt = " ".join(sub["텍스트"].values())
    total = detect_industry(alltxt)
    if not own and total:
        own = max(total, key=lambda k: len(total[k]))
    sub["추정업종"] = own
    for field, txt in sub["텍스트"].items():
        sc = detect_industry(txt)
        for ind, hits in sc.items():
            if ind == own:
                continue
            # 문장 단위로 근거 표시
            ex = next((s for s in re.split(r"[\n.]", txt) if any(_kw_in(h, s) for h in hits)), "")
            out.append(F("경고", "표절·재사용", f"[{field}] 업종에 맞지 않는 표현 ({ind})",
                         f"이 기업 업종: {own or '미상'} / 발견: {', '.join(hits)} / “{ex.strip()[:70]}”"))
    return out


def _dedup(lst):
    seen, out = set(), []
    for f in lst:
        k = (f["level"], f["title"], f["detail"])
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out

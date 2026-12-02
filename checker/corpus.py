"""승인 자료 기준 데이터 구축·저장."""
import json
import os
import re

from . import parsers

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "기준데이터")
MANIFEST = os.path.join(BASE, "manifest.json")
CORPUS = os.path.join(BASE, "corpus.json")
SRC = os.path.join(BASE, "원본")

URL_RE = re.compile(r"(?:https?://)?(?:www\.)?[a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.(?:com|co\.kr|kr|net|org|biz|jp|cn|vn)(?:/[\w\-./]*)?", re.I)
MAIL_RE = re.compile(r"[\w.\-]+@[\w\-]+\.[\w.\-]+")
GENERIC_DOMAINS = {"naver.com", "gmail.com", "daum.net", "hanmail.net", "facebook.com", "instagram.com",
                   "youtube.com", "google.com", "kakao.com", "nate.com", "hotmail.com", "outlook.com"}


def sentences(text):
    out = []
    for line in re.split(r"[\n\r]+|(?<=[.!?。])\s+", str(text or "")):
        s = re.sub(r"^\s*(?:[\d]+\s*[.)]|[-•·▶○*]|\[.*?\])\s*", "", line).strip()
        k = re.sub(r"\s+", "", s)
        if len(k) >= 15:
            out.append(k)
    return out


def domains(text):
    res = set()
    for m in URL_RE.findall(str(text or "")):
        d = re.sub(r"^(?:https?://)?(?:www\.)?", "", m.lower()).split("/")[0]
        if d not in GENERIC_DOMAINS and "." in d and not d.replace(".", "").isdigit():
            res.add(d)
    for m in MAIL_RE.findall(str(text or "")):
        d = m.split("@")[1].lower()
        if d not in GENERIC_DOMAINS:
            res.add(d)
    return res


def doc_texts(doc):
    """문서에서 비교용 텍스트 필드 {필드: 텍스트}"""
    t = {}
    for k, v in (doc.get("텍스트") or {}).items():
        if v:
            t[k] = str(v)
    if doc["유형"] == "PDF":
        t["결과물PDF"] = doc["텍스트전체"]
    return t


def case_from_docs(cid, docs, meta):
    main = next((d for d in docs if d["유형"] != "PDF"), docs[0])
    texts = {}
    for d in docs:
        texts.update(doc_texts(d))
    company = meta.get("참여기업") or main.get("참여기업")
    ent_ko = parsers.norm_company(company)
    doms = set()
    for v in texts.values():
        doms |= domains(v)
    case = {
        "id": cid, "유형": main["유형"], "서비스분야": meta.get("서비스분야") or main.get("서비스분야"),
        "구분": meta.get("구분") or main.get("구분") or main.get("지원내용") or (main.get("목표") or {}).get("광고방식"),
        "참여기업": company, "기업키": ent_ko, "수행기관": main.get("수행기관"), "구매번호": main.get("구매번호"),
        "계약기간": main.get("계약기간"), "계약금액": main.get("계약금액") or main.get("정산요청금액"),
        "업종": meta.get("업종"), "영문명": meta.get("영문명", []), "고유문구": meta.get("고유문구", []),
        "도메인": sorted(doms), "텍스트": texts,
        "문장": {k: sentences(v) for k, v in texts.items()},
        "결과물이미지": [{"md5": i["md5"], "sha1": i.get("sha1"), "dhash": i["dhash"], "g32": i.get("g32")}
                     for i in main.get("결과물이미지", [])],
        "증빙이미지": {k: [i["md5"] for i in v] for k, v in (main.get("증빙") or {}).items()},
        "증빙sha1": {k: [i.get("sha1") for i in v] for k, v in (main.get("증빙") or {}).items()},
        "투입": [dict(p) for p in main.get("투입", [])],
        "수치": {},
    }
    if main["유형"] == "KIDP" and main.get("계약금액") and main.get("인건비"):
        case["수치"] = {"인건비비중": main["인건비"] / main["계약금액"],
                      "관리비율": main["일반관리비합계"] / main["인건비"]}
    return case


def build(ocr=False, verbose=True):
    man = json.load(open(MANIFEST, encoding="utf-8"))
    cases = []
    for m in man["cases"]:
        docs = []
        for f in m["files"]:
            p = os.path.join(SRC, f)
            docs.append(parsers.parse(p, ocr=ocr))
        cases.append(case_from_docs(m["id"], docs, m))
        if verbose:
            print(f"  {m['id']} {cases[-1]['참여기업']} ({', '.join(m['files'])})")
    json.dump({"cases": cases}, open(CORPUS, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    return cases


def load():
    if not os.path.exists(CORPUS):
        build()
    return json.load(open(CORPUS, encoding="utf-8"))["cases"]


def export_web(out_path):
    """웹 검수 화면용 기준 데이터(JSON)"""
    cases = load()
    keep = ["id", "유형", "서비스분야", "구분", "참여기업", "기업키", "수행기관", "구매번호", "계약기간", "계약금액",
            "업종", "영문명", "고유문구", "도메인", "텍스트", "결과물이미지", "증빙sha1", "투입"]
    slim = []
    for c in cases:
        d = {k: c.get(k) for k in keep}
        d["결과물이미지"] = [{"sha1": i.get("sha1"), "g32": i.get("g32")} for i in (c.get("결과물이미지") or [])]
        slim.append(d)
    json.dump({"생성": __import__("datetime").date.today().isoformat(), "cases": slim},
              open(out_path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    return len(slim)

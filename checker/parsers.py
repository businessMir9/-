"""파일 형식별 추출기: KIDP 디자인개발 결과보고서(xlsx), KODA 광고 결과보고서(xlsx), 결과보고서(hwp), 결과물(pdf)."""
import datetime as dt
import hashlib
import io
import os
import re
import struct
import subprocess
import tempfile
import zlib

import openpyxl
from PIL import Image

from . import rules


# ── 공통 유틸 ───────────────────────────────────────────────
def num(v):
    if v in (None, ""):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d.\-]", "", str(v))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def dhash(img, size=8):
    g = img.convert("L").resize((size + 1, size))
    px = list(g.getdata())
    bits = 0
    for r in range(size):
        for c in range(size):
            bits = (bits << 1) | (px[r * (size + 1) + c] > px[r * (size + 1) + c + 1])
    return f"{bits:016x}"


def norm_company(name):
    s = str(name or "")
    s = re.sub(r"주식회사|\(주\)|㈜|\(유\)|유한회사|농업회사법인|\s", "", s)
    return s.replace("앤", "엔")


def date_str(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return v.strftime("%Y-%m-%d")
    m = re.search(r"(20\d{2})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})", str(v or ""))
    return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else None


def ocr_image(img, lang="kor+eng"):
    """tesseract가 있으면 OCR, 없으면 빈 문자열"""
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            g = img.convert("L")
            if g.width < 1600:
                g = g.resize((g.width * 2, g.height * 2))
            g.save(f.name)
        out = subprocess.run(["tesseract", f.name, "-", "-l", lang], capture_output=True, text=True, timeout=60)
        os.unlink(f.name)
        return out.stdout
    except Exception:
        return ""


ISSUE_PATTERNS = [
    r"출력\s*일\s*시?\s*[:：]?\s*(20\d{2})\s*[.\-/]?\s*(\d{2})\s*[.\-/]?\s*(\d{2})",
    r"^\s*(\d{2})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\s*오[전후]",
    r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일",
    r"발급\s*일\s*자?\s*[:：]?\s*(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})",
    r"^\s*(20\d{2})\s*[.\-]\s*(\d{2})\s*[.\-]\s*(\d{2})\s*\.?\s*$",
]


def issue_date(txt):
    """증빙 문서 발급(출력)일 추정. 표 안의 취득일·등록일은 무시"""
    for pat in ISSUE_PATTERNS:
        found = []
        for m in re.finditer(pat, txt, re.M):
            y = int(m[1]) + (2000 if len(m[1]) == 2 else 0)
            try:
                found.append(dt.date(y, int(m[2]), int(m[3])).isoformat())
            except ValueError:
                pass
        if found:
            return max(found)
    return None


def sheet_images(ws):
    res = []
    for im in getattr(ws, "_images", []):
        a = im.anchor._from
        data = im._data()
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception:
            img = None
        g32 = None
        if img is not None:
            import base64
            g32 = base64.b64encode(img.convert("L").resize((32, 32), Image.BOX).tobytes()).decode()
        res.append({"row": a.row + 1, "col": a.col + 1, "md5": hashlib.md5(data).hexdigest(),
                    "sha1": hashlib.sha1(data).hexdigest(), "g32": g32,
                    "dhash": dhash(img) if img else None, "size": img.size if img else None,
                    "bytes": len(data), "_img": img})
    return res


# ── KIDP 디자인개발 결과보고서 ───────────────────────────────
def _find_row(ws, prefix, col=2):
    for (cell,) in ws.iter_rows(min_col=col, max_col=col):
        if isinstance(cell.value, str) and cell.value.strip().startswith(prefix):
            return cell.row
    return None


def _guess_days(amount, grade, prefer):
    order = [prefer] + [t for t in rules.RATE if t != prefer]
    for table in order:
        rate = rules.RATE[table].get(grade)
        if not rate:
            continue
        d = round(amount / rate, 1)
        if abs(int(rate * d) - amount) <= 1 or abs(round(rate * d) - amount) <= 1:
            return table, rate, d
    return None, None, None


def parse_kidp(path, ocr=True):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["작성 양식"]
    g = lambda a: ws[a].value
    kind = g("C16")
    c = {
        "유형": "KIDP", "서비스분야": "디자인개발", "파일": os.path.basename(path),
        "수행기관": g("C4"), "사업자번호": g("C5"), "선정분야목록": [g("C6"), g("D6"), g("E6")],
        "참여기업": g("F10"), "과제명": g("C11"), "참여기업사업명": g("F11"),
        "분야": g("C12"), "구매번호": g("F12"),
        "계약기간": [date_str(g("C13")), date_str(g("F13"))],
        "텍스트": {"개발필요성": g("C14"), "최종결과물": g("C18"), "기대효과": g("C19")},
        "구분": kind, "수량": g("D16") if isinstance(g("D16"), (int, float)) else None,
        "정산한도_표기": g("E16"), "계약금액": int(num(g("F16"))),
        "양식버전": "2026" if any("2026" in s for s in wb.sheetnames) else "구양식",
        "부가세": int(num(g("D46"))),
    }
    items = {}
    for r in range(27, 33):
        if g(f"C{r}") and num(g(f"D{r}")):
            items[str(g(f"C{r}"))] = {"금액": int(num(g(f"D{r}"))), "인력": g(f"F{r}")}
    c["인건비항목"] = items
    c["인건비"] = int(num(g("D33")))
    c["직접비"] = {str(g(f"C{r}")): {"금액": int(num(g(f"D{r}"))), "내역": g(f"F{r}"), "업체": g(f"G{r}")}
                for r in range(34, 40) if num(g(f"D{r}"))}
    c["직접비항목명"] = [g(f"C{r}") for r in range(34, 40)]
    c["직접비합계"] = int(num(g("D40")))
    c["일반관리비"] = {str(g(f"C{r}")): int(num(g(f"D{r}"))) for r in range(41, 44)}
    c["일반관리비항목명"] = [g(f"C{r}") for r in range(41, 44)]
    c["일반관리비합계"] = int(num(g("D44")))
    c["계약금액_산출"] = int(num(g("D45")))

    prefer = rules.RATE_TABLE_BY_TYPE.get(kind, "시각")
    r0 = _find_row(ws, "3. 전문인력")
    staff, used = [], []
    if r0:
        r = r0 + 2
        while ws.cell(r, 7).value != "합계" and r < r0 + 80:
            name = ws.cell(r, 4).value
            if name:
                p = {"분야": ws.cell(r, 3).value, "성명": str(name).strip(), "등급": ws.cell(r, 5).value,
                     "경력": ws.cell(r, 6).value, "전문분야": ws.cell(r, 7).value,
                     "인건비": int(num(ws.cell(r, 8).value)), "비고": ws.cell(r, 9).value}
                staff.append(p)
                if p["인건비"]:
                    t, rate, d = _guess_days(p["인건비"], p["등급"], prefer)
                    used.append({"성명": p["성명"], "등급": p["등급"], "분야": p["분야"], "단가표": t,
                                 "단가": rate, "일수": d, "금액": p["인건비"]})
            r += 1
        c["인력합계"] = int(num(ws.cell(r, 8).value)) if ws.cell(r, 7).value == "합계" else None
    c["전문인력"], c["투입"] = staff, used

    # 이미지: 개발내용(17행)·최종결과물(18행) / 증빙 구역별
    imgs = sheet_images(ws)
    sections = []
    for prefix, label in rules.KIDP_EVIDENCE:
        rr = _find_row(ws, prefix)
        if rr:
            sections.append((rr, label))
    sections.sort()
    c["결과물이미지"] = [i for i in imgs if i["row"] in (17, 18)]
    evid = {label: [] for _, label in rules.KIDP_EVIDENCE}
    for i in imgs:
        if i["row"] <= 50:
            continue
        lab = None
        for rr, label in sections:
            if i["row"] >= rr:
                lab = label
        if lab:
            evid[lab].append(i)
    # 증빙 OCR: 날짜·금액
    if ocr:
        for lab, lst in evid.items():
            for i in lst:
                if i["_img"] is None:
                    continue
                txt = ocr_image(i["_img"])
                i["ocr_dates"] = sorted({date_str(m.group(0)) for m in
                                         re.finditer(r"20\d{2}\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}", txt)} - {None})
                i["ocr_amounts"] = sorted({int(x.replace(",", "")) for x in re.findall(r"\d{1,3}(?:,\d{3})+", txt)})
                i["ocr_has"] = {k: (k in txt.replace(" ", "")) for k in ("거래일시", "출력", "발급", "입금", "송금")}
                i["발급일"] = issue_date(txt)
                m = re.search(r"거래\s*일\s*시\s*[:：]?\s*(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})", txt)
                i["거래일"] = f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else None
    c["증빙"] = {k: [{kk: vv for kk, vv in i.items() if kk != "_img"} for i in v] for k, v in evid.items()}
    for i in c["결과물이미지"]:
        i.pop("_img", None)
    return c


# ── KODA 해외광고/홍보 결과보고서 ────────────────────────────
def parse_koda(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    b = wb["1. 기본정보"]
    c = {"유형": "KODA", "서비스분야": "홍보/광고", "파일": os.path.basename(path),
         "참여기업": b["C6"].value, "사업자번호": b["F6"].value, "참여기업대표": b["C7"].value,
         "수행기관": b["C16"].value, "수행기관사업자번호": b["F16"].value,
         "구매번호": b["F24"].value, "계약기간_원문": b["C24"].value,
         "정산요청금액": int(num(b["C25"].value))}
    ds = re.findall(r"(20\d{2})\D+(\d{1,2})\D+(\d{1,2})", str(b["C24"].value or ""))
    c["계약기간"] = [f"{y}-{int(m):02d}-{int(d):02d}" for y, m, d in ds[:2]] if len(ds) >= 2 else [None, None]

    def kpi_block(ws, r_from, r_to, name_col, val_col):
        out = {}
        for r in range(r_from, r_to + 1):
            k = ws.cell(r, name_col).value
            if k:
                out[str(k).strip()] = ws.cell(r, val_col).value
        return out

    t = wb["2. 광고·홍보 목표"]
    c["목표"] = {"브랜드": t["C3"].value, "광고방식": t["C4"].value, "권역": t["C5"].value, "지역": t["C6"].value,
               "타겟": t["C7"].value, "목표": t["C8"].value}
    c["제안KPI"] = kpi_block(t, 9, 14, 3, 4)
    f = wb["4. 광고·홍보 집행 최종결과"]
    c["최종광고방식"] = f["C3"].value
    c["최종KPI"] = kpi_block(f, 4, 9, 3, 4)
    # 세부 게재 증빙: URL·좋아요 표
    d = wb["6. 세부광고자료"]
    posts = []
    for row in d.iter_rows():
        for cell in row:
            v = cell.value
            if isinstance(v, str) and v.strip().lower().startswith("http"):
                like = None
                for off in (2, 1, 3):
                    nv = d.cell(cell.row, cell.column + off).value
                    if isinstance(nv, (int, float)) or (isinstance(nv, str) and nv.strip().isdigit()):
                        like = int(num(nv))
                        break
                posts.append({"url": v.strip(), "좋아요": like, "row": cell.row})
    c["게시물"] = posts
    c["노출계정"] = re.findall(r"(?:www\.)?(?:facebook|instagram|youtube|tiktok|x|twitter)\.com/[\w.\-]+",
                           " ".join(str(x.value) for r in d.iter_rows(max_row=20) for x in r if x.value))
    imgs = []
    for ws in wb.worksheets:
        for i in sheet_images(ws):
            i["시트"] = ws.title
            i.pop("_img", None)
            imgs.append(i)
    c["이미지"] = imgs
    c["텍스트"] = {"목표": c["목표"]["목표"]}
    return c


# ── HWP 결과보고서 ───────────────────────────────────────────
def hwp_text(path):
    import olefile
    f = olefile.OleFileIO(path)
    hdr = f.openstream("FileHeader").read()
    comp = struct.unpack("<I", hdr[36:40])[0] & 1
    paras = []
    for entry in sorted(f.listdir()):
        if entry[0] != "BodyText":
            continue
        d = f.openstream(entry).read()
        if comp:
            d = zlib.decompress(d, -15)
        i = 0
        while i + 4 <= len(d):
            h = struct.unpack("<I", d[i:i + 4])[0]
            tag, sz = h & 0x3FF, h >> 20
            i += 4
            if sz == 0xFFF:
                sz = struct.unpack("<I", d[i:i + 4])[0]
                i += 4
            if tag == 67:
                t = d[i:i + sz].decode("utf-16le", "ignore")
                t = re.sub(r"[\x00-\x1f][^\x00-\x1f]{0,6}[\x00-\x1f]", "", t)
                t = "".join(ch for ch in t if ch >= " ").strip()
                if t:
                    paras.append(t)
            i += sz
    return paras


def parse_hwp(path):
    p = hwp_text(path)
    full = "\n".join(p)

    def after(label, n=1):
        for i, t in enumerate(p):
            if t.replace(" ", "") == label.replace(" ", ""):
                return p[i + 1:i + 1 + n]
        return []

    def block(label, stop_labels):
        out, on = [], False
        for t in p:
            k = t.replace(" ", "")
            if k == label.replace(" ", ""):
                on = True
                continue
            if on and k in [s.replace(" ", "") for s in stop_labels]:
                break
            if on:
                out.append(t)
        return "\n".join(out)

    cats = [t for t in p if t in rules.SERVICE_CATALOG]
    c = {"유형": "HWP", "파일": os.path.basename(path), "원문": full,
         "서비스분야": cats[0] if cats else None}
    sv = after("분야", 3)
    c["지원내용"] = sv[2] if len(sv) >= 3 and sv[0] == "지원 내용" else (sv[-1] if sv else None)
    for i, t in enumerate(p):
        if t == "수행기관" and i + 2 < len(p):
            c["수행기관"] = p[i + 2]
        if t == "참여기업" and i + 2 < len(p):
            c["참여기업"] = p[i + 2]
    c["텍스트"] = {"목적": block("목 적", ["내 용"]), "내용": block("내 용", ["결 과"]),
                 "결과": block("결 과", ["소요예산"])}
    m = re.search(r"서비스 계약 금액\s*\n?([\d,]+)\s*원", full)
    c["계약금액"] = int(num(m[1])) if m else None
    m = re.search(r"정산 요청 금액\s*\n?([\d,]+)\s*원", full)
    c["정산요청금액"] = int(num(m[1])) if m else None
    ds = re.findall(r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", full)
    dates = [f"{y}-{int(a):02d}-{int(b):02d}" for y, a, b in ds]
    c["계약기간"] = dates[:2] if len(dates) >= 2 else [None, None]
    c["보고일"] = dates[2] if len(dates) >= 3 else None
    return c


# ── 결과물 PDF ───────────────────────────────────────────────
def parse_pdf(path):
    import pdfplumber
    pages, sizes = [], []
    with pdfplumber.open(path) as pdf:
        for pg in pdf.pages:
            pages.append(pg.extract_text() or "")
            sizes.append((float(pg.width), float(pg.height)))
    spread = sum(1 for w, h in sizes if w > h * 1.2)
    n = len(pages)
    text = "\n".join(pages)
    letters = re.findall(r"[A-Za-z]", text)
    hangul = re.findall(r"[가-힣]", text)
    kana = re.findall(r"[぀-ヿ]", text)
    han = re.findall(r"[一-鿿]", text)
    total = max(1, len(letters) + len(hangul) + len(kana) + len(han))
    lang = {"영어": len(letters) / total, "한국어": len(hangul) / total,
            "일본어": (len(kana) + len(han) * 0.5) / total, "중국어": len(han) / total if not kana else 0}
    main = max(lang, key=lang.get)
    # 펼침면(가로형) 페이지는 2쪽으로 계산. 첫·마지막 장이 표지 펼침면인 경우도 2쪽
    page_count = sum(2 if w > h * 1.2 else 1 for w, h in sizes)
    return {"유형": "PDF", "파일": os.path.basename(path), "장수": n, "펼침면": spread, "쪽수": page_count,
            "언어": main, "언어비율": {k: round(v, 3) for k, v in lang.items()}, "텍스트전체": text, "페이지": pages}


# ── 자동 판별 ────────────────────────────────────────────────
def detect(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return "PDF"
    if ext == ".hwp":
        return "HWP"
    if ext in (".xlsx", ".xlsm"):
        names = openpyxl.load_workbook(path, read_only=True).sheetnames
        if "작성 양식" in names:
            return "KIDP"
        if "1. 기본정보" in names:
            return "KODA"
    return None


def parse(path, ocr=True):
    t = detect(path)
    if t == "KIDP":
        return parse_kidp(path, ocr=ocr)
    if t == "KODA":
        return parse_koda(path)
    if t == "HWP":
        return parse_hwp(path)
    if t == "PDF":
        return parse_pdf(path)
    raise ValueError(f"지원하지 않는 파일 형식: {path}")

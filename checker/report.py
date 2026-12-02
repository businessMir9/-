"""검수 결과 → HTML 리포트 (한 파일, 오프라인 열람)."""
import datetime as dt
import html
import json
import re

LEVEL_ORDER = ["고위험", "오류", "경고", "주의", "참고"]
VERDICT_CLASS = {"고위험": "v-crit", "정산 불가": "v-err", "보완 권고": "v-warn", "확인 필요": "v-note", "적합": "v-ok"}

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1d232b;--sub:#5b6573;--line:#e3e7ec;
--crit:#b4232c;--crit-bg:#fde8ea;--err:#c2410c;--err-bg:#ffedd5;--warn:#a16207;--warn-bg:#fef3c7;
--note:#1d4ed8;--note-bg:#e0eaff;--info:#5b6573;--info-bg:#eef1f4;--ok:#15803d;--ok-bg:#dcfce7}
@media (prefers-color-scheme:dark){:root{--bg:#14171c;--card:#1d2128;--ink:#e8ebef;--sub:#9aa4b2;--line:#2e343d;
--crit:#ff8a92;--crit-bg:#3b1a1e;--err:#fdba74;--err-bg:#3a2414;--warn:#fcd34d;--warn-bg:#352b10;
--note:#93b4ff;--note-bg:#1b2643;--info:#aab3bf;--info-bg:#262b33;--ok:#86efac;--ok-bg:#15301f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font-family:"Pretendard","Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif;font-size:14px;line-height:1.55}
.wrap{max-width:1080px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:0}.muted{color:var(--sub)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:16px 0}
.head{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}
.verdict{font-weight:700;border-radius:999px;padding:4px 14px;font-size:15px}
.v-crit{background:var(--crit-bg);color:var(--crit)}.v-err{background:var(--err-bg);color:var(--err)}
.v-warn{background:var(--warn-bg);color:var(--warn)}.v-note{background:var(--note-bg);color:var(--note)}.v-ok{background:var(--ok-bg);color:var(--ok)}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px 18px;margin-top:12px}
.kv div span{display:block;color:var(--sub);font-size:12px}
.counts{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.pill{border-radius:6px;padding:2px 10px;font-size:12px;font-weight:600}
.l-고위험{background:var(--crit-bg);color:var(--crit)}.l-오류{background:var(--err-bg);color:var(--err)}
.l-경고{background:var(--warn-bg);color:var(--warn)}.l-주의{background:var(--note-bg);color:var(--note)}.l-참고{background:var(--info-bg);color:var(--info)}
table{width:100%;border-collapse:collapse;margin-top:12px}th,td{text-align:left;padding:9px 8px;border-top:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--sub);font-weight:600}td.lv{white-space:nowrap;width:70px}td.cat{white-space:nowrap;color:var(--sub);width:96px}
.det{color:var(--sub);font-size:13px;margin-top:2px;word-break:break-all}
details summary{cursor:pointer;color:var(--sub);margin-top:10px}
.staff td,.staff th{padding:5px 8px;font-size:13px}
.toc a{color:inherit;text-decoration:none;display:flex;justify-content:space-between;gap:12px;padding:6px 0;border-top:1px solid var(--line)}
@media (max-width:640px){td.cat{display:none}}
.txt{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin-top:6px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:13.5px}
.txt .lab{display:block;font-size:12px;color:var(--sub);font-weight:600;margin-bottom:4px}
mark{color:inherit;border-radius:3px;padding:0 1px}
mark.h1{background:#ffe08a}mark.h2{background:#ffc2a8}mark.h3{background:#c9e7a6}mark.h4{background:#bcd9ff}mark.h5{background:#e9c6f2}mark.hs{background:#dfe5ec}
mark.typo{background:none;text-decoration:underline wavy #b4232c;text-underline-offset:3px}
.keys{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;margin-top:4px}
.keys i{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-1px;margin-right:4px}
@media print{details{display:block}details>*{display:block}}
"""


def esc(x):
    return html.escape(str(x if x is not None else ""))


def fmt_money(v):
    try:
        return f"{int(v):,}원"
    except (TypeError, ValueError):
        return "-"


def summary_rows(r):
    m = r["main"] or {}
    t = r["group"]["type"]
    rows = [("파일", ", ".join(x for x in [m.get("파일")] + [p["파일"] for p in r["pdfs"]] if x))]
    if t == "KIDP":
        rows += [("참여기업", m.get("참여기업")), ("구매번호", m.get("구매번호")),
                 ("서비스", f"디자인개발 · {m.get('구분')} {m.get('수량') or ''}"),
                 ("계약기간", " ~ ".join(x or "" for x in m.get("계약기간", []))),
                 ("계약금액", fmt_money(m.get("계약금액"))), ("인건비", fmt_money(m.get("인건비"))),
                 ("일반관리비", fmt_money(m.get("일반관리비합계"))), ("직접비", fmt_money(m.get("직접비합계")))]
    elif t == "KODA":
        rows += [("참여기업", m.get("참여기업")), ("구매번호", m.get("구매번호")),
                 ("서비스", f"홍보/광고 · {m['목표'].get('광고방식')}"), ("계약기간", m.get("계약기간_원문")),
                 ("정산요청", fmt_money(m.get("정산요청금액"))), ("광고 지역", f"{m['목표'].get('권역')} / {m['목표'].get('지역')}")]
    elif t == "HWP":
        rows += [("참여기업", m.get("참여기업")), ("서비스", f"{m.get('서비스분야')} · {m.get('지원내용')}"),
                 ("과업기간", " ~ ".join(x or "" for x in m.get("계약기간", []))),
                 ("계약금액", fmt_money(m.get("계약금액"))), ("정산요청", fmt_money(m.get("정산요청금액")))]
    rows += [("추정 업종", r.get("추정업종") or "-"), ("검사 기준일", f"{r['기준일']} ({r.get('기준일_출처', '')})")]
    return rows


def render_one(r, idx):
    v, vdesc = r["verdict"]
    cnt = {k: 0 for k in LEVEL_ORDER}
    for f in r["findings"]:
        cnt[f["level"]] += 1
    m = r["main"] or {}
    title = m.get("참여기업") or (r["pdfs"][0]["파일"] if r["pdfs"] else "검수 대상")
    out = [f'<section class="card" id="r{idx}"><div class="head"><div><h2>{esc(title)}</h2>'
           f'<div class="muted">{esc(vdesc)}</div></div><span class="verdict {VERDICT_CLASS[v]}">{esc(v)}</span></div>']
    out.append('<div class="kv">' + "".join(f"<div><span>{esc(k)}</span>{esc(val)}</div>" for k, val in summary_rows(r)) + "</div>")
    out.append('<div class="counts">' + "".join(f'<span class="pill l-{k}">{k} {n}</span>' for k, n in cnt.items()) + "</div>")
    main_f = [f for f in r["findings"] if f["level"] != "참고"]
    note_f = [f for f in r["findings"] if f["level"] == "참고"]

    def table(fs):
        t = ['<table><thead><tr><th>등급</th><th>분류</th><th>내용</th></tr></thead><tbody>']
        for f in fs:
            t.append(f'<tr><td class="lv"><span class="pill l-{f["level"]}">{f["level"]}</span></td>'
                     f'<td class="cat">{esc(f["category"])}</td><td>{esc(f["title"])}'
                     + (f'<div class="det">{esc(f["detail"])}</div>' if f["detail"] else "") + "</td></tr>")
        t.append("</tbody></table>")
        return "".join(t)

    out.append(table(main_f) if main_f else '<p class="muted" style="margin-top:12px">확인이 필요한 항목이 없습니다.</p>')
    out.append(render_texts(r))
    if note_f:
        out.append(f"<details open><summary>참고 사항 {len(note_f)}건</summary>{table(note_f)}</details>")
    if r["group"]["type"] == "KIDP" and m.get("투입"):
        rows = "".join(f"<tr><td>{esc(p['성명'])}</td><td>{esc(p['등급'])}</td><td>{esc(p['단가표'] or '?')}</td>"
                       f"<td>{fmt_money(p['단가'])}</td><td>{esc(p['일수'])}일</td><td>{fmt_money(p['금액'])}</td></tr>"
                       for p in m["투입"])
        out.append('<details><summary>투입 인력 산출 내역</summary><table class="staff"><thead><tr><th>성명</th><th>등급</th>'
                   f'<th>단가표</th><th>단가</th><th>일수</th><th>금액</th></tr></thead><tbody>{rows}</tbody></table></details>')
    out.append("</section>")
    return "".join(out)


HL = ["h1", "h2", "h3", "h4", "h5"]
HL_BG = {"h1": "#ffe08a", "h2": "#ffc2a8", "h3": "#c9e7a6", "h4": "#bcd9ff", "h5": "#e9c6f2"}


def _key(seg):
    s = re.sub(r"^\s*(?:\d+\s*[.)]|[-•·▶○*]|\[.*?\])\s*", "", seg).strip()
    return re.sub(r"\s+", "", s)


def _hl(text, marks, typos, color_of):
    out = []
    for seg in re.split(r"(\n|(?<=[.!?。])\s+)", str(text)):
        if seg is None:
            continue
        h = esc(seg)
        for t in typos:
            h = h.replace(esc(t), f'<mark class="typo">{esc(t)}</mark>')
        k = _key(seg)
        m = marks.get(k) if len(k) >= 15 else None
        if m:
            other = next((x for x in m if not x["same"]), None)
            cls = color_of(other["id"]) if other else "hs"
            tip = ", ".join(f"{x['id']} {x['co']}" for x in m)
            h = f'<mark class="{cls}" title="{esc(tip)}와 같은 문장">{h}</mark>'
        out.append(h)
    return "".join(out)


def render_texts(r):
    texts, marks, typos = r.get("texts") or {}, r.get("marks") or {}, r.get("typos") or []
    if not texts:
        return ""
    ids = []
    for arr in marks.values():
        for x in arr:
            if not x["same"] and x["id"] not in ids:
                ids.append(x["id"])
    color_of = lambda i: HL[ids.index(i) % len(HL)]
    cos = {x["id"]: x["co"] for arr in marks.values() for x in arr}
    h = ['<h3 style="font-size:14px;margin:18px 0 6px;color:var(--sub)">보고서 문장 비교 · 오타 표시</h3>']
    if ids or typos:
        h.append('<div class="keys">' + "".join(
            f'<span><i style="background:{HL_BG[color_of(i)]}"></i>{esc(i)} {esc(cos.get(i, ""))}과 같은 문장</span>' for i in ids)
            + '<span><i style="background:#dfe5ec"></i>같은 기업 이전 건</span><span><mark class="typo">오타</mark> 표시</span></div>')
    for k, t in texts.items():
        if k.startswith("결과물PDF"):
            lines = [l for l in t.split("\n") if marks.get(_key(l)) or any(x in l for x in typos)]
            if lines:
                h.append(f'<div class="txt"><span class="lab">{esc(k)} – 표시된 줄만</span>' +
                         "\n".join(_hl(l, marks, typos, color_of) for l in lines[:40]) + "</div>")
        else:
            h.append(f'<div class="txt"><span class="lab">{esc(k)}</span>{_hl(t, marks, typos, color_of)}</div>')
    return "".join(h)


def to_pdf(html_path, pdf_path):
    """Chromium(Playwright)으로 HTML 리포트를 PDF로 저장. 없으면 False"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return _chrome_pdf(html_path, pdf_path)
    import pathlib
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(pathlib.Path(html_path).resolve().as_uri())
        pg.emulate_media(color_scheme="light")
        pg.evaluate("document.querySelectorAll('details').forEach(d=>d.open=true)")
        pg.pdf(path=pdf_path, format="A4", print_background=True,
               margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"})
        b.close()
    return True


def _chrome_pdf(html_path, pdf_path):
    """Chrome/Edge/Chromium 헤드리스 인쇄로 PDF 생성"""
    import glob, os, pathlib, shutil, subprocess
    cands = [shutil.which(x) for x in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge")]
    cands += glob.glob("/opt/pw-browsers/chromium") + glob.glob("/opt/pw-browsers/chromium*/chrome-linux*/chrome")
    cands += [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    exe = next((c for c in cands if c and os.path.isfile(c)), None)
    if not exe:
        return False
    # 인쇄 시 접힌 항목도 펼치도록 임시 사본 사용
    tmp = html_path.replace(".html", "_print.html")
    open(tmp, "w", encoding="utf-8").write(open(html_path, encoding="utf-8").read().replace("<details>", "<details open>"))
    r = subprocess.run([exe, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={pdf_path}", pathlib.Path(tmp).resolve().as_uri()],
                       capture_output=True, timeout=120)
    os.remove(tmp)
    return os.path.exists(pdf_path)


def render(results, title="수출바우처 정산 검수 리포트"):
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    toc = ""
    if len(results) > 1:
        toc = '<section class="card toc"><h2>검수 대상 ' + str(len(results)) + "건</h2>" + "".join(
            f'<a href="#r{i}"><span>{esc((r["main"] or {}).get("참여기업") or r["group"]["pdfs"])}</span>'
            f'<span class="verdict {VERDICT_CLASS[r["verdict"][0]]}" style="font-size:12px">{esc(r["verdict"][0])}</span></a>'
            for i, r in enumerate(results)) + "</section>"
    body = "".join(render_one(r, i) for i, r in enumerate(results))
    legend = ('<p class="muted">등급: <b>고위험</b> 다른 기업 정보 혼입·증빙 재사용 · <b>오류</b> 정산 기준 위반 · '
              '<b>경고</b> 강화 기준에서 지적 가능 · <b>주의</b> 확인 필요 · <b>참고</b> 정보</p>')
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>정산 검수 리포트</title><style>{CSS}</style></head><body><div class=\"wrap\">"
            f"<h1>{esc(title)}</h1><div class=\"muted\">생성 {now} · 기준 데이터: 최종 승인 자료</div>{legend}{toc}{body}</div></body></html>")


def to_json(results):
    slim = []
    for r in results:
        slim.append({"파일": r["group"], "판정": r["verdict"][0], "판정설명": r["verdict"][1], "기준일": r["기준일"],
                     "추정업종": r.get("추정업종"), "결과": r["findings"],
                     "요약": dict(summary_rows(r))})
    return json.dumps(slim, ensure_ascii=False, indent=1, default=str)

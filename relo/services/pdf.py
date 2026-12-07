"""PDF 출력 (reportlab + 맑은 고딕). 미승인 문서는 DRAFT 워터마크를 넣는다."""
import io
import os

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from ..constants import PERIOD_TYPES, UNIT_TYPES

NAVY = colors.HexColor("#1F3A5F")
LIGHT = colors.HexColor("#EEF2F7")
PALETTE = [colors.HexColor(c) for c in ("#1F3A5F", "#3E7CB1", "#F2A541", "#5BA67A", "#C8553D",
                                        "#8E6CB8", "#4AAFB8", "#9C8A6A", "#D987A8")]
_FONT = None


def _font():
    global _FONT
    if _FONT:
        return _FONT
    cands = [(r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\malgunbd.ttf"),
             ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf")]
    for reg, bold in cands:
        if os.path.exists(reg):
            pdfmetrics.registerFont(TTFont("KR", reg))
            pdfmetrics.registerFont(TTFont("KRB", bold if os.path.exists(bold) else reg))
            _FONT = ("KR", "KRB")
            return _FONT
    # 시스템 한글 폰트가 없는 서버(예: Vercel)에서는 reportlab 내장 CID 한글 폰트를 사용
    try:
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        pdfmetrics.registerFont(UnicodeCIDFont("HYGothic-Medium"))
        _FONT = ("HYGothic-Medium", "HYGothic-Medium")
    except Exception:
        _FONT = ("Helvetica", "Helvetica-Bold")
    return _FONT


def _styles():
    f, fb = _font()
    return {
        "title": ParagraphStyle("t", fontName=fb, fontSize=20, leading=28, textColor=NAVY, spaceAfter=6),
        "sub": ParagraphStyle("s", fontName=f, fontSize=10, leading=14, textColor=colors.grey),
        "h2": ParagraphStyle("h2", fontName=fb, fontSize=13, leading=18, textColor=NAVY, spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("b", fontName=f, fontSize=9.5, leading=15),
        "cell": ParagraphStyle("c", fontName=f, fontSize=8.5, leading=11),
        "cover": ParagraphStyle("cv", fontName=fb, fontSize=24, leading=34, textColor=NAVY, alignment=TA_CENTER),
        "coverb": ParagraphStyle("cvb", fontName=f, fontSize=12, leading=20, alignment=TA_CENTER),
    }


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")).replace("\n", "<br/>")


def _decorator(watermark, footer):
    f, fb = _font()

    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont(f, 8)
        canvas.setFillColor(colors.grey)
        canvas.drawString(18 * mm, 10 * mm, footer)
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{doc.page}")
        canvas.setStrokeColor(NAVY)
        canvas.setLineWidth(1.2)
        canvas.line(18 * mm, A4[1] - 14 * mm, A4[0] - 18 * mm, A4[1] - 14 * mm)
        if watermark:
            canvas.setFont(fb, 60)
            canvas.setFillColor(colors.Color(0.85, 0.2, 0.2, alpha=0.18))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "DRAFT · 검토 전")
        canvas.restoreState()
    return draw


def _table(data, widths, header=True):
    st = _styles()
    rows = [[Paragraph(_esc(c), st["cell"]) for c in r] for r in data]
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3DF")),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), LIGHT)]
    t.setStyle(TableStyle(style))
    return t


def document_pdf(doc, quote=None, watermark=True):
    st = _styles()
    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=20 * mm, bottomMargin=18 * mm, title=doc["title"])
    sections = doc["sections"]
    story = []
    first = sections[0] if sections and sections[0]["title"] in ("표지", "제목") else None
    if first and first["title"] == "표지":
        story += [Spacer(1, 60 * mm), Paragraph(_esc(doc["title"]), st["cover"]), Spacer(1, 12 * mm),
                  Paragraph(_esc(first["body"]), st["coverb"]), PageBreak()]
        sections = sections[1:]
    else:
        story += [Paragraph(_esc(doc["title"]), st["title"]),
                  Paragraph(f"버전 v{doc['version']} · 상태 {doc['status_label']}", st["sub"]), Spacer(1, 6)]
    for s in sections:
        story.append(Paragraph(_esc(s["title"]), st["h2"]))
        if quote and "견적" in s["title"]:
            data = [["모듈", "단가", "단위", "인원", "수량", "개월", "금액"]]
            for it in quote["items"]:
                data.append([it["module_name"], f"{it['unit_price']:,}", UNIT_TYPES.get(it["unit_type"], ""),
                             it["headcount"], it["qty"], it["months"] if it["unit_type"] == "PER_MONTH" else "-",
                             f"{it['line_amount']:,}"])
            data += [["소계", "", "", "", "", "", f"{quote['subtotal']:,}"],
                     [f"할인 {quote['discount_rate'] * 100:.0f}%", "", "", "", "", "",
                      f"-{quote['subtotal'] - quote['supply_amount']:,}"],
                     ["공급가", "", "", "", "", "", f"{quote['supply_amount']:,}"],
                     ["VAT", "", "", "", "", "", f"{quote['vat']:,}"],
                     ["합계", "", "", "", "", "", f"{quote['total']:,}"]]
            story.append(_table(data, [42 * mm, 22 * mm, 16 * mm, 14 * mm, 14 * mm, 14 * mm, 52 * mm]))
            story.append(Spacer(1, 4))
        else:
            story.append(Paragraph(_esc(s["body"]), st["body"]))
    pdf.build(story, onFirstPage=_decorator(watermark, "릴로사업팀 · 대외비"),
              onLaterPages=_decorator(watermark, "릴로사업팀 · 대외비"))
    return buf.getvalue()


def _bar(labels, cur, prev, title):
    f, _ = _font()
    d = Drawing(170 * mm, 62 * mm)
    ch = VerticalBarChart()
    ch.x, ch.y, ch.width, ch.height = 12 * mm, 10 * mm, 150 * mm, 42 * mm
    ch.data = [prev or [0] * len(labels), cur or [0] * len(labels)]
    ch.categoryAxis.categoryNames = labels
    ch.categoryAxis.labels.fontName = f
    ch.categoryAxis.labels.fontSize = 7
    ch.valueAxis.labels.fontName = f
    ch.valueAxis.labels.fontSize = 7
    ch.valueAxis.valueMin = 0
    ch.bars[0].fillColor = colors.HexColor("#B8C7DA")
    ch.bars[1].fillColor = NAVY
    ch.bars.strokeColor = None
    d.add(ch)
    d.add(String(12 * mm, 56 * mm, title, fontName=f, fontSize=9, fillColor=NAVY))
    lg = Legend()
    lg.x, lg.y = 120 * mm, 60 * mm
    lg.fontName, lg.fontSize = f, 7
    lg.colorNamePairs = [(colors.HexColor("#B8C7DA"), "전기"), (NAVY, "당기")]
    lg.columnMaximum = 1
    lg.alignment = "right"
    d.add(lg)
    return d


def _line(labels, series, title):
    f, _ = _font()
    d = Drawing(170 * mm, 70 * mm)
    lp = LinePlot()
    lp.x, lp.y, lp.width, lp.height = 12 * mm, 10 * mm, 120 * mm, 48 * mm
    names = list(series.keys())[:8]
    lp.data = [[(i, v) for i, v in enumerate(series[n])] for n in names] or [[(0, 0)]]
    for i, _n in enumerate(names):
        lp.lines[i].strokeColor = PALETTE[i % len(PALETTE)]
        lp.lines[i].strokeWidth = 1.5
    lp.xValueAxis.valueSteps = list(range(len(labels)))
    lp.xValueAxis.labelTextFormat = lambda v: labels[int(v)][2:] if 0 <= int(v) < len(labels) else ""
    lp.xValueAxis.labels.fontName = f
    lp.xValueAxis.labels.fontSize = 6
    lp.yValueAxis.labels.fontName = f
    lp.yValueAxis.labels.fontSize = 7
    lp.yValueAxis.valueMin = 0
    d.add(lp)
    d.add(String(12 * mm, 64 * mm, title, fontName=f, fontSize=9, fillColor=NAVY))
    lg = Legend()
    lg.x, lg.y = 136 * mm, 58 * mm
    lg.fontName, lg.fontSize = f, 7
    lg.colorNamePairs = [(PALETTE[i % len(PALETTE)], n) for i, n in enumerate(names)]
    lg.columnMaximum = 9
    d.add(lg)
    return d


def report_pdf(rep, client, contract, watermark=True):
    st = _styles()
    k = rep["kpi"]
    ins = rep["insight"]
    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=20 * mm, bottomMargin=18 * mm, title=rep["title"])
    story = [Spacer(1, 55 * mm), Paragraph(_esc(client["name"]), st["cover"]), Spacer(1, 6 * mm),
             Paragraph(f"{PERIOD_TYPES.get(rep['period_type'])} 서비스 결과 리포트", st["cover"]), Spacer(1, 10 * mm),
             Paragraph(f"보고 기간: {rep['period_start']} ~ {rep['period_end']}<br/>계약번호: {contract['contract_code']}"
                       f"<br/>작성: 릴로사업팀", st["coverb"]), PageBreak()]
    kk, pv, chg = k["kpi"], k["prev"], k["change"]

    def fmt_chg(key, unit=""):
        v = chg.get(key)
        if v is None:
            return "-"
        arrow = "▲" if v > 0 else "▼" if v < 0 else "―"
        return f"{arrow} {abs(v)}{unit}"
    story.append(Paragraph("1. 핵심 성과 지표 (KPI)", st["h2"]))
    data = [["지표", "당기", "전기", "증감"],
            ["서비스 이용 건수", f"{kk['total']}건", f"{pv['total']}건", fmt_chg("total", "%")],
            ["처리 완료율", f"{kk['completion_rate']}%", f"{pv['completion_rate']}%", fmt_chg("completion_rate", "%p")],
            ["평균 처리 시간", f"{kk['avg_days']}일", f"{pv['avg_days']}일", fmt_chg("avg_days", "일")],
            ["고객 만족도 (5점)", f"{kk['csat']}", f"{pv['csat']}", fmt_chg("csat", "점")],
            ["범위 외 요청 비율", f"{kk['oos_ratio']}%", f"{pv['oos_ratio']}%", fmt_chg("oos_ratio", "%p")]]
    story.append(_table(data, [50 * mm, 38 * mm, 38 * mm, 48 * mm]))
    mods = k["modules"]
    if mods:
        story.append(Spacer(1, 6))
        story.append(_bar([m["name"][:10] for m in mods], [m["count"] for m in mods], [m["prev"] for m in mods],
                          "서비스 모듈별 이용 건수 (전기 대비)"))
        story.append(Paragraph("2. 서비스 모듈별 성과", st["h2"]))
        data = [["모듈", "당기", "전기", "증감", "완료율", "평균 처리", "만족도"]]
        for m in mods:
            data.append([m["name"], m["count"], m["prev"], "-" if m["change"] is None else f"{m['change']:+}%",
                         f"{m['completion_rate']}%", f"{m['avg_days']}일", m["csat"] or "-"])
        story.append(_table(data, [44 * mm, 18 * mm, 18 * mm, 22 * mm, 22 * mm, 24 * mm, 26 * mm]))
    if k["trend"]["series"]:
        story.append(Spacer(1, 8))
        story.append(_line(k["trend"]["labels"], k["trend"]["series"], "모듈별 월간 이용 추이 (최근 12개월)"))
    if k["usage"]:
        story.append(Paragraph("3. 계약 범위 대비 이용 현황 (계약 기간 누적)", st["h2"]))
        data = [["모듈", "계약 수량", "사용", "이용률"]] + [[u["name"], u["qty"], u["used"], f"{u['pct']}%"]
                                                     for u in k["usage"]]
        story.append(_table(data, [60 * mm, 38 * mm, 38 * mm, 38 * mm]))
    story.append(Paragraph("4. 주요 고객 요청사항", st["h2"]))
    story.append(Paragraph("<br/>".join(f"• {_esc(x)}" for x in ins.get("top_requests", [])), st["body"]))
    story.append(Paragraph("5. 개선 필요 사항", st["h2"]))
    story.append(Paragraph("<br/>".join(f"• {_esc(x)}" for x in ins.get("improvements", [])), st["body"]))
    story.append(Paragraph("6. 향후 운영 방향", st["h2"]))
    story.append(Paragraph("<br/>".join(f"• {_esc(x)}" for x in ins.get("directions", [])), st["body"]))
    if ins.get("comment"):
        story.append(Paragraph("7. 담당자 코멘트", st["h2"]))
        story.append(Paragraph(_esc(ins["comment"]), st["body"]))
    deco = _decorator(watermark, f"{client['name']} · 릴로사업팀 결과 리포트")
    pdf.build(story, onFirstPage=deco, onLaterPages=deco)
    return buf.getvalue()

"""PDF 출력 (reportlab, 한글 폰트). 승인 전 문서에는 DRAFT 워터마크를 넣는다.

문서 본문에서 ' | ' 로 구분된 연속 줄은 표로 출력한다 (첫 줄은 머리글).
"""
import io
import os

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#1F3A5F")
LIGHT = colors.HexColor("#EEF2F7")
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
        "title": ParagraphStyle("t", fontName=fb, fontSize=18, leading=26, textColor=NAVY, spaceAfter=4),
        "sub": ParagraphStyle("s", fontName=f, fontSize=9, leading=13, textColor=colors.grey),
        "h2": ParagraphStyle("h2", fontName=fb, fontSize=12, leading=17, textColor=NAVY, spaceBefore=9, spaceAfter=3),
        "body": ParagraphStyle("b", fontName=f, fontSize=9.5, leading=15),
        "cell": ParagraphStyle("c", fontName=f, fontSize=8.5, leading=11),
        "cover": ParagraphStyle("cv", fontName=fb, fontSize=22, leading=30, textColor=NAVY, alignment=TA_CENTER),
    }


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")).replace("\n", "<br/>")


def _decorator(watermark, footer, header):
    f, fb = _font()

    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont(f, 8)
        canvas.setFillColor(colors.grey)
        canvas.drawString(18 * mm, 10 * mm, footer)
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{doc.page}")
        canvas.drawString(18 * mm, A4[1] - 12 * mm, header)
        canvas.setStrokeColor(NAVY)
        canvas.setLineWidth(1.2)
        canvas.line(18 * mm, A4[1] - 14 * mm, A4[0] - 18 * mm, A4[1] - 14 * mm)
        if watermark:
            canvas.setFont(fb, 54)
            canvas.setFillColor(colors.Color(0.85, 0.2, 0.2, alpha=0.16))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, watermark)
        canvas.restoreState()
    return draw


def _table(rows):
    st = _styles()
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    width = (A4[0] - 36 * mm) / n
    t = Table([[Paragraph(_esc(c), st["cell"]) for c in r] for r in rows], colWidths=[width] * n, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3DF")),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _body_flowables(body):
    """본문을 문단과 표로 나눈다."""
    st = _styles()
    out, para, table = [], [], []
    for line in (body or "").split("\n"):
        if " | " in line:
            if para:
                out.append(Paragraph(_esc("\n".join(para)), st["body"]))
                para = []
            table.append([c.strip() for c in line.split(" | ")])
        else:
            if table:
                out += [_table(table), Spacer(1, 3)]
                table = []
            para.append(line)
    if table:
        out += [_table(table), Spacer(1, 3)]
    if para and any(p.strip() for p in para):
        out.append(Paragraph(_esc("\n".join(para)), st["body"]))
    return out


def sales_doc_pdf(title, meta_line, sections, watermark=None, footer="", header=""):
    st = _styles()
    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=20 * mm, bottomMargin=18 * mm, title=title)
    story = [Paragraph(_esc(title), st["title"]), Paragraph(_esc(meta_line), st["sub"]), Spacer(1, 6)]
    for s in sections:
        if s.get("title"):
            story.append(Paragraph(_esc(s["title"]), st["h2"]))
        story += _body_flowables(s.get("body"))
    deco = _decorator(watermark, footer, header)
    pdf.build(story, onFirstPage=deco, onLaterPages=deco)
    return buf.getvalue()

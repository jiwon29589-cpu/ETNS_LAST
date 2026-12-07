"""의존성 없이 최소 Word(.docx) 문서를 만든다 (제목·메타·섹션 제목·본문·표·워터마크 문구)."""
import io
import zipfile
from xml.sax.saxutils import escape

_CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
_FONT = '<w:rFonts w:ascii="Malgun Gothic" w:hAnsi="Malgun Gothic" w:eastAsia="Malgun Gothic"/>'


def _run(text, bold=False, size=20, color=None):
    props = _FONT + ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "") + f'<w:sz w:val="{size}"/>'
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _p(text, bold=False, size=20, color=None, space=80):
    return f'<w:p><w:pPr><w:spacing w:after="{space}"/></w:pPr>{_run(text, bold, size, color)}</w:p>'


def _table(rows):
    cells = []
    shade = '<w:shd w:val="clear" w:fill="EEF2F7"/>'
    for i, row in enumerate(rows):
        tcs = "".join("<w:tc><w:tcPr>" + (shade if i == 0 else "") + "</w:tcPr>"
                      + _p(c.strip(), bold=i == 0, size=18, space=0) + "</w:tc>" for c in row)
        cells.append(f"<w:tr>{tcs}</w:tr>")
    border = "".join(f'<w:{b} w:val="single" w:sz="4" w:color="BBBBBB"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{border}</w:tblBorders></w:tblPr>{"".join(cells)}</w:tbl>{_p("", space=60)}'


def build(title, meta, sections, watermark=None, footer=""):
    body = []
    if watermark:
        body.append(_p(f"[{watermark}]", bold=True, size=22, color="C8553D"))
    body.append(_p(title, bold=True, size=32, color="1F3A5F", space=120))
    body.append(_p(meta, size=17, color="6B7A8C", space=200))
    for s in sections:
        body.append(_p("■ " + s.get("title", ""), bold=True, size=22, color="2B4C7E", space=60))
        lines = (s.get("body") or "").split("\n")
        tbl = []
        for ln in lines + [""]:
            if " | " in ln:
                tbl.append(ln.split(" | "))
                continue
            if tbl:
                width = max(len(r) for r in tbl)
                body.append(_table([r + [""] * (width - len(r)) for r in tbl]))
                tbl = []
            if ln.strip():
                body.append(_p(ln, size=20))
    if footer:
        body.append(_p(footer, size=16, color="8593A3"))
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           + "".join(body) + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr></w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/document.xml", doc)
    return buf.getvalue()

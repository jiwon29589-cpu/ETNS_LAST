"""뷰 공통 헬퍼."""
import csv
import io
import re

from flask import Response, abort, current_app, request

from ..constants import PII_HEADER_KEYWORDS
from ..db import q, q1, qv

_PII_PATTERNS = [
    (re.compile(r"[\w\.-]+@[\w\.-]+\.\w{2,}"), "이메일 주소"),
    (re.compile(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}"), "휴대전화 번호"),
    (re.compile(r"\d{6}[-\s]?[1-8]\d{6}"), "주민·외국인등록번호"),
    (re.compile(r"\b[A-Z]{1,2}\d{7,8}\b"), "여권번호"),
]


def find_pii(*texts):
    """입력값에서 개인정보로 의심되는 패턴을 찾는다. 발견 시 종류 문자열, 없으면 None."""
    for t in texts:
        if not t:
            continue
        for pat, label in _PII_PATTERNS:
            if pat.search(str(t)):
                return label
    return None


def pii_headers(headers):
    bad = []
    for h in headers:
        low = (h or "").strip().lower()
        if any(k in low for k in PII_HEADER_KEYWORDS) and low not in ("기업명", "company", "company_name"):
            bad.append(h)
    return bad


def get_or_404(table, row_id, extra=""):
    row = q1(f"SELECT * FROM {table} WHERE id = ? {extra}", (row_id,))
    if not row:
        abort(404)
    return row


def paginate(sql, args=(), per_page=None):
    per_page = per_page or current_app.config.get("PAGE_SIZE", 20)
    try:
        page = max(int(request.args.get("page", 1)), 1)
    except ValueError:
        page = 1
    total = qv(f"SELECT COUNT(*) FROM ({sql})", args)
    rows = q(f"{sql} LIMIT ? OFFSET ?", tuple(args) + (per_page, (page - 1) * per_page))
    pages = max((total + per_page - 1) // per_page, 1)
    return rows, {"page": page, "pages": pages, "total": total}


def csv_response(filename, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    data = "﻿" + buf.getvalue()
    from urllib.parse import quote
    return Response(data, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


def file_response(data, filename, mimetype):
    from urllib.parse import quote
    return Response(data, mimetype=mimetype,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


def users(roles=None):
    if roles:
        marks = ",".join("?" for _ in roles)
        return q(f"SELECT id, name, role FROM user WHERE is_active = 1 AND role IN ({marks}) ORDER BY name", tuple(roles))
    return q("SELECT id, name, role FROM user WHERE is_active = 1 ORDER BY name")


def user_map():
    return {u["id"]: u["name"] for u in q("SELECT id, name FROM user")}


def to_int(v, default=0):
    try:
        return int(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def module_map():
    return {m["code"]: m for m in q("SELECT * FROM service_module ORDER BY sort")}


def industries():
    return [r["name"] for r in q("SELECT name FROM code_table WHERE grp = 'INDUSTRY' AND is_active = 1 ORDER BY sort")]


def sizes():
    return [r["name"] for r in q("SELECT name FROM code_table WHERE grp = 'SIZE' AND is_active = 1 ORDER BY sort")]


def back(default="/"):
    ref = request.form.get("next") or request.referrer
    if ref and (ref.startswith("/") or ref.startswith(request.host_url)):
        return ref
    return default

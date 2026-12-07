"""URL 기반 BO 발굴 (PRD v2 2단계): 공개 공고·게시글 페이지를 가져와 규칙 기반으로 분석한다.

SSRF 방지: http(s)만 허용, 호스트를 DNS 조회해 사설·루프백·링크로컬·예약 대역이면 차단,
리다이렉트는 매 단계 다시 검사(최대 3회), 응답 크기·시간 제한, HTML/텍스트만 허용.
"""
import html
import ipaddress
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlparse

MAX_BYTES = 1_000_000
TIMEOUT = 8
MAX_REDIRECTS = 3
ALLOWED_PORTS = {None, 80, 443}


class FetchError(ValueError):
    pass


def check_url(url):
    p = urlparse(url or "")
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FetchError("http(s):// 로 시작하는 공개 URL만 가져올 수 있습니다.")
    if p.username or p.password:
        raise FetchError("계정 정보가 포함된 URL은 허용하지 않습니다.")
    if p.port not in ALLOWED_PORTS:
        raise FetchError("표준 포트(80, 443)만 허용합니다.")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise FetchError("호스트를 찾을 수 없습니다.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
                or ip.is_unspecified or (ip.version == 6 and ip.ipv4_mapped and not ip.ipv4_mapped.is_global)):
            raise FetchError("내부망·사설 주소로 연결되는 URL은 허용하지 않습니다.")
    return p


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def fetch(url):
    opener = urllib.request.build_opener(_NoRedirect)
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url)
        req = urllib.request.Request(url, headers={"User-Agent": "RELO-SI/1.0 (BO discovery)", "Accept": "text/html,text/plain"})
        try:
            resp = opener.open(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urljoin(url, e.headers["Location"])
                continue
            raise FetchError(f"페이지를 가져오지 못했습니다 (HTTP {e.code}).")
        except (urllib.error.URLError, TimeoutError, OSError):
            raise FetchError("페이지에 연결하지 못했습니다.")
        ctype = resp.headers.get("Content-Type", "")
        if not any(t in ctype for t in ("text/html", "text/plain", "application/xhtml")):
            raise FetchError(f"HTML·텍스트 페이지만 분석할 수 있습니다 ({ctype or '형식 미상'}).")
        raw = resp.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raw = raw[:MAX_BYTES]
        m = re.search(r"charset=([\w\-]+)", ctype)
        enc = m.group(1) if m else "utf-8"
        try:
            body = raw.decode(enc, errors="replace")
        except LookupError:
            body = raw.decode("utf-8", errors="replace")
        return url, html_to_text(body) if "html" in ctype else body
    raise FetchError("리다이렉트가 너무 많습니다.")


def html_to_text(s):
    s = re.sub(r"(?is)<(script|style|noscript|head)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d|table)>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in s.split("\n")]
    return "\n".join(ln for ln in lines if ln)[:20000]

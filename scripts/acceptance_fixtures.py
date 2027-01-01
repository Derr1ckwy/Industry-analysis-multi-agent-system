"""Synthetic PDF and HTTP fixtures. Imported only by acceptance tests/server."""

import base64
import socket
import sys
from io import BytesIO
from urllib.parse import urlsplit

import requests
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def pdf_bytes(kind: str = "text") -> bytes:
    if kind == "invalid":
        return b"%PDF-1.7\ninvalid acceptance fixture"
    if kind not in {"text", "encrypted", "blank"}:
        raise ValueError("Unknown PDF fixture")
    writer = PdfWriter()
    for number in (1, 2):
        page = writer.add_blank_page(width=595, height=842)
        if kind == "blank":
            continue
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(
            f"BT /F1 12 Tf 50 780 Td (Synthetic industry evidence page {number}.) Tj ET".encode()
        )
        page[NameObject("/Contents")] = stream
    if kind == "encrypted":
        writer.encrypt("acceptance-password")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def fixture_dns(host, port, **_kwargs):
    if host != "fixture.example":
        raise socket.gaierror("Only the acceptance fixture hostname is available")
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


class FixtureWebSession(requests.Session):
    """Intercept HTTP only; production URL checks, parsing and persistence still run."""

    def __init__(self):
        super().__init__()
        self.attempts: dict[str, int] = {}

    def get(self, url, **_kwargs):
        parsed = urlsplit(url)
        if parsed.hostname != "fixture.example":
            raise requests.ConnectionError("External network disabled for acceptance")
        self.attempts[url] = self.attempts.get(url, 0) + 1
        response = requests.Response()
        response.status_code = 200
        response.url = url
        response.encoding = "utf-8"
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        response._content = (
            "<html><head><title>合成网页行业资料</title><style>隐藏样式标记</style></head>"
            "<body><article><h1>动力电池行业趋势</h1>"
            "<p>网页验收合成证据：动力电池行业研究样本产量为123单位，并非真实统计。</p>"
            "<script>隐藏脚本标记</script><p>研究需要核对样本范围和原始来源。</p>"
            "</article></body></html>"
        ).encode()
        if parsed.path == "/retry" and self.attempts[url] == 1:
            response.status_code = 503
        elif parsed.path == "/redirect":
            response.status_code = 302
            response.headers["Location"] = "/report"
        elif parsed.path == "/unsafe-redirect":
            response.status_code = 302
            response.headers["Location"] = "http://127.0.0.1/private"
        elif parsed.path not in {"/report", "/retry"}:
            response.status_code = 404
        response._content_consumed = True
        return response


if __name__ == "__main__":
    print(base64.b64encode(pdf_bytes(sys.argv[1])).decode("ascii"))

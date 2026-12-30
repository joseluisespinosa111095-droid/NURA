"""Check the public notice without a session, production database or external calls."""
import os
from html.parser import HTMLParser

from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("RATE_LIMIT_HMAC_SECRET", "test-secret-key-at-least-32-chars-long-abc123")

from main import app


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_public_notice_from_login():
    client = TestClient(app, follow_redirects=False)
    login = client.get("/")
    assert login.status_code == 200
    assert 'href="/privacidad"' in login.text
    page = client.get("/privacidad")
    head = client.head("/privacidad")
    assert page.status_code == head.status_code == 200
    assert head.content == b""
    assert int(head.headers["content-length"]) == len(page.content)
    assert page.headers["content-type"].startswith("text/html")
    assert "set-cookie" not in page.headers
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "WhatsApp" in page.text and "Eliminación de datos" in page.text
    assert "Archivos y notas de voz" in page.text
    assert "Solo la persona administradora autorizada del piloto puede abrirlos" in page.text
    assert "sin volver a enviarlo" in page.text
    tags = Page(page.text).tags
    ids = {attrs["id"] for _, attrs in tags if "id" in attrs}
    assert "eliminacion" in ids
    for tag, attrs in tags:
        assert tag not in {"script", "iframe", "form"}
        for key in ("src", "href"):
            url = attrs.get(key, "")
            assert not url or url.startswith(("/", "#", "mailto:")) and not url.startswith("//")
            if url.startswith("#"):
                assert url[1:] in ids


def test_notice_has_public_contact():
    html = TestClient(app).get("/privacidad").text
    contacts = [attrs["href"][7:] for tag, attrs in Page(html).tags
                if tag == "a" and attrs.get("href", "").startswith("mailto:")]
    assert len(contacts) == 1
    address = contacts[0]
    assert address.count("@") == 1 and f">{address}</a>" in html
    assert not address.endswith((".invalid", ".test", "@example.com"))

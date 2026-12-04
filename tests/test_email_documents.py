from email.message import EmailMessage
from pathlib import Path

from steuerkit.ingest.documents import content_chunks, email_text


def _msg(subject="Rechnung 42") -> EmailMessage:
    m = EmailMessage()
    m["From"], m["To"], m["Date"], m["Subject"] = "shop@example.com", "me@example.com", "Mon, 3 Mar 2025 10:00:00 +0000", subject
    return m


def test_plain_text_mail():
    m = _msg()
    m.set_content("Vielen Dank für Ihre Bestellung.\nGesamt: 129,99 EUR")
    text = email_text(m.as_bytes())
    assert text.startswith("E-mail\nFrom: shop@example.com")
    assert "Subject: Rechnung 42" in text and "Gesamt: 129,99 EUR" in text
    assert "Attachments" not in text


def test_html_only_mail_with_table():
    m = _msg()
    m.set_content("<html><head><style>p{color:red}</style></head><body><p>Hallo&nbsp;Kunde</p>"
                  "<table><tr><td>Monitor</td><td>299,00 &euro;</td></tr>"
                  "<tr><td>Kabel</td><td>9,90 &euro;</td></tr></table><script>x()</script></body></html>",
                  subtype="html")
    body = email_text(m.as_bytes()).split("\n\n", 1)[1]
    assert "Monitor | 299,00 € |" in body and "Kabel | 9,90 € |" in body
    assert "<" not in body and "color:red" not in body and "x()" not in body
    assert body.index("Monitor") < body.index("Kabel")


def test_multipart_lists_attachment_by_name():
    m = _msg()
    m.set_content("Rechnung im Anhang.")
    m.add_alternative("<p>Rechnung im Anhang.</p>", subtype="html")
    m.add_attachment(b"%PDF-1.4 fake", maintype="application", subtype="pdf", filename="rechnung.pdf")
    text = email_text(m.as_bytes())
    assert "Attachments: rechnung.pdf" in text
    assert text.count("Rechnung im Anhang.") == 1  # plain part wins over the HTML alternative
    assert "%PDF" not in text


def test_content_chunks_returns_one_text_block(tmp_path):
    m = _msg()
    m.set_content("Spende 50 EUR")
    p = tmp_path / "mail.eml"
    p.write_bytes(m.as_bytes())
    [(blocks, offset)] = content_chunks(p)
    assert offset == 0 and len(blocks) == 1 and blocks[0]["type"] == "text"
    assert "Spende 50 EUR" in blocks[0]["text"]


def test_heic_is_converted_by_the_os_tool_or_explained(tmp_path):
    import io

    import pytest
    from PIL import Image

    from steuerkit.ingest.documents import heic_to_jpeg

    photo = tmp_path / "receipt.heic"
    photo.write_bytes(b"not really heic")
    with pytest.raises(RuntimeError, match="convert it to JPEG first"):
        heic_to_jpeg(photo, which=lambda name: None)

    def fake_sips(cmd, **kw):
        assert cmd[0] == "/usr/bin/sips" and cmd[1:4] == ["-s", "format", "jpeg"] and cmd[4] == str(photo)
        buf = io.BytesIO()
        Image.new("RGB", (40, 20), "white").save(buf, format="JPEG")
        Path(cmd[-1]).write_bytes(buf.getvalue())
        return type("P", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    assert heic_to_jpeg(photo, run=fake_sips, which=lambda name: "/usr/bin/sips")[:2] == b"\xff\xd8"

    def failing(cmd, **kw):
        return type("P", (), {"returncode": 1, "stderr": "Error: unsupported", "stdout": ""})()

    with pytest.raises(RuntimeError, match="could not convert"):
        heic_to_jpeg(photo, run=failing, which=lambda name: "/usr/bin/sips")


def test_image_block_reads_a_heic_photo_through_the_converter(tmp_path, monkeypatch):
    import io

    from PIL import Image

    import steuerkit.ingest.documents as documents

    photo = tmp_path / "receipt.HEIC"
    photo.write_bytes(b"heic bytes")
    buf = io.BytesIO()
    Image.new("RGB", (3000, 1000), "white").save(buf, format="JPEG")
    monkeypatch.setattr(documents, "heic_to_jpeg", lambda path: buf.getvalue())
    block = documents.image_block(photo, long_edge=600)
    assert block["source"]["media_type"] == "image/jpeg" and block["source"]["data"]

"""Security tests for open-access PDF acquisition."""

import socket

import pytest
from pypdf import PdfWriter

from wanger_academy_engine.repositories import ResearchSourceRepository
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.research_intake_services import ResearchIntakeService
from wanger_academy_engine.smart_research_acquisition import (
    PDFDownloadError,
    download_open_access_pdf,
)


class FakeResponse:
    def __init__(
        self,
        payload,
        *,
        status=200,
        content_type="application/pdf",
        include_length=True,
    ):
        self.payload = payload
        self.status = status
        self.content_type = content_type
        self.include_length = include_length
        self.offset = 0

    def getheader(self, name):
        if name == "Content-Type":
            return self.content_type
        if name == "Content-Length" and self.include_length:
            return str(len(self.payload))
        return None

    def read(self, size):
        chunk = self.payload[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk


class FakeConnection:
    def __init__(self, response):
        self.response = response
        self.requested = None
        self.closed = False

    def request(self, method, target, *, headers):
        self.requested = (method, target, headers)

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def public_resolver(host, port, **kwargs):
    return [
        (
            socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            ("93.184.216.34", port),
        )
    ]


def test_download_accepts_valid_pdf_from_allowlisted_repository():
    payload = b"%PDF-1.7\nvalid document"
    connection = FakeConnection(FakeResponse(payload))

    result = download_open_access_pdf(
        "https://arxiv.org/pdf/2401.00001.pdf",
        resolver=public_resolver,
        connection_factory=lambda host, address, timeout: connection,
    )

    assert result == payload
    assert connection.requested[0] == "GET"
    assert connection.requested[1] == "/pdf/2401.00001.pdf"
    assert connection.requested[2]["Host"] == "arxiv.org"
    assert connection.closed


def test_download_rejects_non_allowlisted_hosts_before_dns_lookup():
    def forbidden_resolver(*args, **kwargs):
        raise AssertionError("DNS lookup must not run for a rejected host")

    with pytest.raises(PDFDownloadError, match="approved open-access"):
        download_open_access_pdf(
            "https://example.com/paper.pdf",
            resolver=forbidden_resolver,
        )


def test_download_rejects_private_or_reserved_dns_addresses():
    def private_resolver(host, port, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))
        ]

    with pytest.raises(PDFDownloadError, match="non-public IP"):
        download_open_access_pdf(
            "https://arxiv.org/pdf/2401.00001.pdf",
            resolver=private_resolver,
        )


def test_download_rejects_redirects_without_following_them():
    connection = FakeConnection(
        FakeResponse(b"", status=302, content_type="application/pdf")
    )

    with pytest.raises(PDFDownloadError, match="redirects are not followed"):
        download_open_access_pdf(
            "https://arxiv.org/pdf/2401.00001.pdf",
            resolver=public_resolver,
            connection_factory=lambda host, address, timeout: connection,
        )

    assert connection.closed


def test_download_rejects_non_pdf_content_type():
    connection = FakeConnection(
        FakeResponse(b"%PDF-1.7\nbody", content_type="text/html")
    )

    with pytest.raises(PDFDownloadError, match="application/pdf"):
        download_open_access_pdf(
            "https://arxiv.org/pdf/2401.00001.pdf",
            resolver=public_resolver,
            connection_factory=lambda host, address, timeout: connection,
        )


def test_download_enforces_declared_and_streamed_size_limits():
    declared = FakeConnection(
        FakeResponse(b"%PDF-1.7", content_type="application/pdf")
    )

    with pytest.raises(PDFDownloadError, match="download size limit"):
        download_open_access_pdf(
            "https://arxiv.org/pdf/2401.00001.pdf",
            max_bytes=4,
            resolver=public_resolver,
            connection_factory=lambda host, address, timeout: declared,
        )

    streamed = FakeConnection(
        FakeResponse(b"%PDF-1.7\nlarge", content_type="application/pdf")
    )
    with pytest.raises(PDFDownloadError, match="download size limit"):
        download_open_access_pdf(
            "https://arxiv.org/pdf/2401.00001.pdf",
            max_bytes=8,
            resolver=public_resolver,
            connection_factory=lambda host, address, timeout: streamed,
        )


def test_download_rejects_non_pdf_body_even_when_content_type_claims_pdf():
    connection = FakeConnection(
        FakeResponse(b"<html>not a PDF</html>", content_type="application/pdf")
    )

    with pytest.raises(PDFDownloadError, match="valid PDF header"):
        download_open_access_pdf(
            "https://arxiv.org/pdf/2401.00001.pdf",
            resolver=public_resolver,
            connection_factory=lambda host, address, timeout: connection,
        )



def test_pdf_intake_preserves_download_url_and_provider_provenance(tmp_path):
    pdf_path = tmp_path / "downloaded.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with pdf_path.open("wb") as stream:
        writer.write(stream)

    database = tmp_path / "research.sqlite3"
    service = ResearchIntakeService(
        ResearchSourceRepository(database),
        ResearchIntakeRepository(database),
        database,
    )
    url = "https://arxiv.org/pdf/2401.00001.pdf"
    intake = service.import_pdf(
        pdf_path,
        title="Open access research paper",
        url=url,
        submitted_value=url,
        provider="open_access_pdf",
    )

    assert intake.submitted_value == url
    assert intake.provider == "open_access_pdf"

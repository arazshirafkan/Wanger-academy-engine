"""Permission-aware, SSRF-resistant acquisition of selected open-access PDFs."""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from collections.abc import Callable
from urllib.parse import urlsplit

from wanger_academy_engine import __version__
from wanger_academy_engine.smart_research import SmartResearchError

MAX_OPEN_ACCESS_PDF_BYTES = 50 * 1024 * 1024
_ALLOWED_PDF_HOSTS = frozenset(
    {
        "arxiv.org",
        "export.arxiv.org",
        "europepmc.org",
        "pmc.ncbi.nlm.nih.gov",
        "zenodo.org",
        "figshare.com",
    }
)


class PDFDownloadError(SmartResearchError):
    """A permitted PDF could not be acquired safely."""


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to a prevalidated public IP address."""

    def __init__(self, host: str, address: str, timeout: float) -> None:
        super().__init__(
            host, port=443, timeout=timeout, context=ssl.create_default_context()
        )
        self._address = address

    def connect(self) -> None:
        raw_socket = socket.create_connection((self._address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)
        except Exception:
            raw_socket.close()
            raise


def _public_ip_for_host(
    host: str,
    resolver: Callable[..., list[tuple]] = socket.getaddrinfo,
) -> str:
    try:
        records = resolver(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise PDFDownloadError(
            f"Could not resolve permitted repository host: {exc}"
        ) from exc
    addresses = []
    for record in records:
        try:
            address = ipaddress.ip_address(record[4][0])
        except (IndexError, ValueError) as exc:
            raise PDFDownloadError(
                "Repository DNS returned an invalid address"
            ) from exc
        if not address.is_global:
            raise PDFDownloadError(
                "Repository host resolved to a non-public IP address"
            )
        addresses.append(str(address))
    if not addresses:
        raise PDFDownloadError("Repository host did not resolve to a public IP address")
    return addresses[0]


def download_open_access_pdf(
    url: str,
    *,
    timeout: float = 15.0,
    max_bytes: int = MAX_OPEN_ACCESS_PDF_BYTES,
    resolver: Callable[..., list[tuple]] | None = None,
    connection_factory: Callable[[str, str, float], http.client.HTTPSConnection]
    | None = None,
) -> bytes:
    """Download one direct PDF from a narrow allowlist without following redirects.

    The host is allowlisted, every DNS result must be globally routable, and the
    TLS connection is pinned to the validated address while retaining SNI and
    the HTTP Host header. Redirects and non-PDF responses are always rejected.
    """
    if not isinstance(url, str) or not url.strip():
        raise ValueError("PDF URL must be a non-empty string")
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_OPEN_ACCESS_PDF_BYTES:
        raise ValueError("max_bytes must be between 1 byte and 50 MiB")
    try:
        parsed = urlsplit(url.strip())
        host = parsed.hostname.lower() if parsed.hostname else ""
        port = parsed.port
    except ValueError as exc:
        raise PDFDownloadError("PDF URL is malformed") from exc
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.fragment
        or host not in _ALLOWED_PDF_HOSTS
        or not parsed.path.lower().endswith(".pdf")
    ):
        raise PDFDownloadError(
            "Only direct HTTPS PDF URLs on approved open-access "
            "repository hosts are allowed"
        )

    address = _public_ip_for_host(host, resolver or socket.getaddrinfo)
    factory = connection_factory or _PinnedHTTPSConnection
    connection = factory(host, address, timeout)
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"
    try:
        connection.request(
            "GET",
            target,
            headers={
                "Host": host,
                "Accept": "application/pdf",
                "User-Agent": (
                    f"WangerAcademyEngine/{__version__} (open-access research intake)"
                ),
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            raise PDFDownloadError(
                f"Repository returned HTTP {response.status}; "
                "redirects are not followed"
            )
        content_type = (response.getheader("Content-Type") or "").split(";", 1)[0]
        if content_type.strip().lower() != "application/pdf":
            raise PDFDownloadError(
                "Repository response is not an application/pdf document"
            )
        content_length = response.getheader("Content-Length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise PDFDownloadError(
                    "Repository returned an invalid Content-Length"
                ) from exc
            if declared_size < 1 or declared_size > max_bytes:
                raise PDFDownloadError("PDF exceeds the configured download size limit")
        payload = bytearray()
        while True:
            chunk = response.read(min(64 * 1024, max_bytes + 1 - len(payload)))
            if not chunk:
                break
            payload.extend(chunk)
            if len(payload) > max_bytes:
                raise PDFDownloadError(
                    "PDF exceeded the configured download size limit"
                )
        if not payload or b"%PDF-" not in payload[:1024]:
            raise PDFDownloadError(
                "Repository response does not contain a valid PDF header"
            )
        return bytes(payload)
    except PDFDownloadError:
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
        raise PDFDownloadError(f"Open-access PDF download failed: {exc}") from exc
    finally:
        connection.close()

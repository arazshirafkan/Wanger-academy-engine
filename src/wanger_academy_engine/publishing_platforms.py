"""Official-API publishing adapters behind one small, testable contract.

Adapters receive a transport, so tests never touch a real service. An adapter
returns ``published`` only when the platform itself confirms publication.
Each platform's required approvals are listed in ``notes`` and shown to users.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from wanger_academy_engine.http_safety import CONNECTION_ERRORS, read_whole

CHUNK = 8 * 1024 * 1024
GRAPH = "https://graph.facebook.com/v25.0"


class PublishError(RuntimeError):
    """A platform operation failed; ``retryable`` marks temporary failures."""

    def __init__(self, message: str, *, code: str = "failed", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, Any]:
        try:
            value = json.loads(self.body or b"{}")
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {"data": value}


class HttpTransport:
    """HTTPS-only transport that never follows redirects with credentials."""

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    def __init__(self, timeout: float = 120):
        self._timeout = timeout
        self._opener = urllib.request.build_opener(self._NoRedirect())

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: Any = None,
    ) -> HttpResponse:
        parts = urllib.parse.urlsplit(url)
        loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
        if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
            raise PublishError("Only HTTPS destinations are allowed.")
        if isinstance(body, _FileBody):
            headers = {**(headers or {}), "Content-Length": str(body.size)}
        request = urllib.request.Request(
            url, data=body, headers=headers or {}, method=method
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                return HttpResponse(
                    response.status,
                    {k.lower(): v for k, v in response.headers.items()},
                    read_whole(response, 16 * 1024 * 1024),
                )
        except urllib.error.HTTPError as exc:
            return HttpResponse(
                exc.code,
                {k.lower(): v for k, v in exc.headers.items()},
                exc.read(1024 * 1024),
            )
        except CONNECTION_ERRORS as exc:
            raise PublishError(
                "The service could not be reached.", code="network", retryable=True
            ) from exc


@dataclass
class PublishContext:
    """Everything one publishing attempt may use."""

    token: dict[str, Any]
    account: dict[str, Any]
    media_path: Path
    media: dict[str, Any]
    title: str
    description: str
    tags: list[str]
    options: dict[str, Any]
    http: Any
    checkpoint: dict[str, Any] = field(default_factory=dict)
    save: Callable[[dict[str, Any]], None] = lambda _value: None
    progress: Callable[[int], None] = lambda _value: None
    committing: Callable[[], None] = lambda: None
    cancelled: Callable[[], bool] = lambda: False
    thumbnail: bytes | None = None
    captions: str | None = None
    sleep: Callable[[float], None] = time.sleep

    @property
    def size(self) -> int:
        return self.media["size_bytes"]

    def remember(self, **values: Any) -> None:
        self.checkpoint.update(values)
        self.save(self.checkpoint)

    def chunks(self, start: int = 0, size: int = CHUNK) -> Iterator[tuple[int, bytes]]:
        with self.media_path.open("rb") as stream:
            stream.seek(start)
            offset = start
            while data := stream.read(size):
                if self.cancelled():
                    raise PublishError("Cancelled by user", code="cancelled")
                yield offset, data
                offset += len(data)
                self.progress(min(95, offset * 95 // max(1, self.size)))


@dataclass(frozen=True)
class PublishResult:
    status: str  # "processing", "draft", or "published"
    remote_id: str | None = None
    url: str | None = None
    detail: str | None = None


def _raise_for(response: HttpResponse, service: str) -> None:
    if response.status < 400:
        return
    data = response.json()
    error = data.get("error")
    detail = ""
    if isinstance(error, dict):
        detail = str(error.get("message") or error.get("code") or "")
        reasons = error.get("errors")
        if isinstance(reasons, list) and reasons and isinstance(reasons[0], dict):
            detail += " " + str(reasons[0].get("reason", ""))
    else:
        detail = str(
            data.get("message") or data.get("detail") or data.get("title") or error
        )
    detail = re.sub(r"\s+", " ", detail).strip()[:400]
    lowered = detail.lower()
    if response.status == 401:
        raise PublishError(
            f"{service} rejected the saved sign-in. Reconnect the account.",
            code="auth",
        )
    if response.status == 429 or "quota" in lowered or "rate limit" in lowered:
        raise PublishError(
            f"{service} quota or rate limit reached. {detail}".strip(),
            code="quota",
            retryable=True,
        )
    raise PublishError(
        f"{service} returned HTTP {response.status}. {detail}".strip(),
        code="rejected" if response.status < 500 else "service",
        retryable=response.status >= 500,
    )


def _limit(value: str, size: int) -> str:
    return value if len(value) <= size else value[: size - 1].rstrip() + "…"


def _caption(ctx: PublishContext, limit: int) -> str:
    text = ctx.description.strip() or ctx.title
    tags = " ".join(
        "#" + re.sub(r"\W+", "", tag, flags=re.UNICODE) for tag in ctx.tags if tag
    )
    return _limit(f"{text}\n\n{tags}".strip(), limit)


def require_public_host(hostname: str) -> None:
    """On hosted installations, block destinations inside the server's network."""
    if not os.environ.get("WANGER_PUBLIC_ORIGIN"):
        return
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(hostname, 443)}
    except OSError as exc:
        raise PublishError("The website address could not be found.") from exc
    if not all(ipaddress.ip_address(item).is_global for item in addresses):
        raise PublishError("This address is not a public website.")


_IN_MEMORY = 32 * 1024 * 1024


class _FileBody:
    """A request body of text around a file, read in pieces to save memory."""

    def __init__(self, before: bytes, path: Path, after: bytes):
        self._parts = [io.BytesIO(before), path.open("rb"), io.BytesIO(after)]
        self.size = len(before) + path.stat().st_size + len(after)

    def read(self, size: int = -1) -> bytes:
        while self._parts:
            if data := self._parts[0].read(size):
                return data
            self._parts.pop(0).close()
        return b""


def _around_file(before: bytes, path: Path, after: bytes) -> bytes | _FileBody:
    if path.stat().st_size <= _IN_MEMORY:
        return before + path.read_bytes() + after
    return _FileBody(before, path, after)


def x_length(text: str) -> int:
    """Count characters the way X does: most scripts are 1, emoji and CJK are 2."""
    single = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
    return sum(1 if any(a <= ord(c) <= b for a, b in single) else 2 for c in text)


class Adapter:
    """Shared OAuth plumbing. Subclasses add real platform operations."""

    platform = ""
    label = ""
    priority = 3
    auth = "oauth"
    authorize_url = ""
    token_url = ""
    scopes: tuple[str, ...] = ()
    scope_separator = " "
    pkce = False
    client_param = "client_id"
    basic_client_auth = False
    docs_url = ""
    notes: tuple[str, ...] = ()
    supports: tuple[str, ...] = ()
    text_limit = 2000
    max_bytes = 0
    min_seconds = 1
    max_seconds = 0
    aspects: tuple[float, float] | None = None
    formats = ("landscape", "portrait", "square")

    def authorization(
        self, client_id: str, redirect_uri: str, state: str, verifier: str
    ) -> str:
        values = {
            self.client_param: client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": self.scope_separator.join(self.scopes),
            "state": state,
            **self.extra_authorization(),
        }
        if self.pkce:
            digest = hashlib.sha256(verifier.encode()).digest()
            values["code_challenge"] = (
                base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            )
            values["code_challenge_method"] = "S256"
        return self.authorize_url + "?" + urllib.parse.urlencode(values)

    def extra_authorization(self) -> dict[str, str]:
        return {}

    def _token_request(
        self, http, app: dict[str, str], values: dict[str, str]
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        form = {self.client_param: app["client_id"], **values}
        if self.basic_client_auth:
            raw = f"{app['client_id']}:{app['client_secret']}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
        elif app.get("client_secret"):
            form["client_secret"] = app["client_secret"]
        response = http.request(
            "POST",
            self.token_url,
            headers=headers,
            body=urllib.parse.urlencode(form).encode(),
        )
        data = response.json()
        if response.status >= 400 or not data.get("access_token"):
            raise PublishError(
                f"{self.label} did not accept the sign-in. Reconnect the account and "
                "check the app ID, secret, and redirect address.",
                code="auth",
                retryable=response.status >= 500,
            )
        token = {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token"),
            "scope": data.get("scope", ""),
        }
        if data.get("expires_in"):
            token["expires_at"] = time.time() + int(data["expires_in"])
        if data.get("open_id"):
            token["open_id"] = data["open_id"]
        return token

    def exchange(
        self, http, app: dict[str, str], code: str, redirect_uri: str, verifier: str
    ) -> dict[str, Any]:
        values = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        }
        if self.pkce:
            values["code_verifier"] = verifier
        return self._token_request(http, app, values)

    def refresh(self, http, app: dict[str, str], token: dict) -> dict[str, Any]:
        if not token.get("refresh_token"):
            raise PublishError(
                f"The {self.label} sign-in expired. Reconnect the account.",
                code="auth",
            )
        fresh = self._token_request(
            http,
            app,
            {"grant_type": "refresh_token", "refresh_token": token["refresh_token"]},
        )
        fresh["refresh_token"] = fresh["refresh_token"] or token["refresh_token"]
        return {**token, **fresh}

    def revoke(self, http, app: dict[str, str], token: dict) -> None:
        """Best-effort remote revocation where the platform documents one."""

    def bearer(self, ctx_or_token: Any) -> dict[str, str]:
        token = getattr(ctx_or_token, "token", ctx_or_token)
        return {"Authorization": "Bearer " + token["access_token"]}

    def _json(
        self, ctx_http, method: str, url: str, headers: dict, payload: Any = None
    ) -> HttpResponse:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        response = ctx_http.request(
            method,
            url,
            headers={
                **headers,
                "Accept": "application/json",
                **({"Content-Type": "application/json"} if body else {}),
            },
            body=body,
        )
        _raise_for(response, self.label)
        return response

    def destinations(self, http, token: dict) -> list[dict[str, Any]]:
        raise NotImplementedError

    def validate(self, media: dict, post: dict) -> list[str]:
        """Return blocking problems before anything is uploaded."""
        problems = []
        size, seconds = media.get("size_bytes", 0), (media.get("duration_ms") or 0)
        seconds /= 1000
        if self.max_bytes and size > self.max_bytes:
            problems.append(
                f"{self.label} accepts files up to {self.max_bytes // 1024**2} MB."
            )
        if self.max_seconds and seconds > self.max_seconds:
            problems.append(
                f"{self.label} accepts videos up to {self.max_seconds} seconds here."
            )
        if seconds and seconds < self.min_seconds:
            problems.append(
                f"{self.label} needs a video of at least {self.min_seconds} seconds."
            )
        width, height = media.get("width"), media.get("height")
        if self.aspects and width and height:
            ratio = width / height
            if not self.aspects[0] - 0.01 <= ratio <= self.aspects[1] + 0.01:
                problems.append(
                    f"{self.label} does not accept this picture shape. Create a "
                    "vertical or square version in Repurpose first."
                )
        if not post.get("title", "").strip():
            problems.append("Enter a title.")
        return problems

    def publish(self, ctx: PublishContext) -> PublishResult:
        raise NotImplementedError

    def poll(self, ctx: PublishContext, remote_id: str) -> PublishResult:
        return PublishResult("published", remote_id)

    def metrics(self, http, token: dict, account: dict, remote_id: str) -> dict:
        raise PublishError(
            f"{self.label} analytics are not available through this connection.",
            code="unsupported",
        )

    def describe(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "label": self.label,
            "priority": self.priority,
            "auth": self.auth,
            "docs_url": self.docs_url,
            "notes": list(self.notes),
            "supports": list(self.supports),
            "scopes": list(self.scopes),
            "text_limit": self.text_limit,
            "max_mb": self.max_bytes // 1024**2 if self.max_bytes else None,
            "max_seconds": self.max_seconds or None,
        }


class YouTubeAdapter(Adapter):
    platform, label, priority = "youtube", "YouTube", 1
    authorize_url = "https://accounts.google.com/o/oauth2/v2/auth"
    token_url = "https://oauth2.googleapis.com/token"
    scopes = (
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.force-ssl",
    )
    pkce = True
    docs_url = "https://developers.google.com/youtube/v3/docs/videos/insert"
    notes = (
        "Create an OAuth web client in Google Cloud and enable YouTube Data API v3.",
        "Videos uploaded by an unverified API project stay private until Google "
        "audits the project.",
        "Custom thumbnails need a phone-verified channel.",
    )
    supports = (
        "privacy",
        "category",
        "tags",
        "playlist",
        "thumbnail",
        "captions",
        "platform_schedule",
        "analytics",
    )
    text_limit = 5000
    max_bytes = 256 * 1024**3
    max_seconds = 12 * 3600
    api = "https://www.googleapis.com/youtube/v3"
    upload = "https://www.googleapis.com/upload/youtube/v3"

    def extra_authorization(self) -> dict[str, str]:
        return {"access_type": "offline", "prompt": "consent"}

    def revoke(self, http, app, token) -> None:
        body = urllib.parse.urlencode(
            {"token": token.get("refresh_token") or token["access_token"]}
        ).encode()
        http.request(
            "POST",
            "https://oauth2.googleapis.com/revoke",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=body,
        )

    def destinations(self, http, token):
        data = self._json(
            http,
            "GET",
            f"{self.api}/channels?part=snippet&mine=true&maxResults=50",
            self.bearer(token),
        ).json()
        return [
            {"remote_id": item["id"], "label": item["snippet"]["title"]}
            for item in data.get("items", [])
        ]

    def playlists(self, http, token) -> list[dict[str, str]]:
        data = self._json(
            http,
            "GET",
            f"{self.api}/playlists?part=snippet&mine=true&maxResults=50",
            self.bearer(token),
        ).json()
        return [
            {"id": item["id"], "title": item["snippet"]["title"]}
            for item in data.get("items", [])
        ]

    def validate(self, media, post):
        problems = super().validate(media, post)
        if len(post.get("title", "")) > 100:
            problems.append("YouTube titles are limited to 100 characters.")
        if re.search(r"[<>]", post.get("title", "") + post.get("description", "")):
            problems.append("YouTube does not allow < or > in titles or descriptions.")
        if len(post.get("description", "").encode("utf-8")) > 5000:
            problems.append("YouTube descriptions are limited to 5,000 bytes.")
        if sum(len(tag) + 1 for tag in post.get("tags", [])) > 500:
            problems.append("YouTube tags are limited to 500 characters in total.")
        if post.get("options", {}).get("privacy", "private") not in {
            "private",
            "unlisted",
            "public",
        }:
            problems.append("Choose private, unlisted, or public.")
        return problems

    def publish(self, ctx):
        session = ctx.checkpoint.get("session")
        video_id = ctx.checkpoint.get("video_id")
        if not video_id:
            offset = 0
            if session:
                probe = ctx.http.request(
                    "PUT",
                    session,
                    headers={
                        **self.bearer(ctx),
                        "Content-Range": f"bytes */{ctx.size}",
                        "Content-Length": "0",
                    },
                    body=b"",
                )
                if probe.status in {200, 201}:
                    video_id = probe.json().get("id")
                elif probe.status == 308:
                    received = probe.headers.get("range", "")
                    offset = int(received.rsplit("-", 1)[1]) + 1 if received else 0
                else:
                    session = None
            if not session:
                session = self._start(ctx)
                ctx.remember(session=session)
            if not video_id:
                video_id = self._send(ctx, session, offset)
            if not video_id:
                raise PublishError(
                    "YouTube did not confirm the upload.",
                    code="unconfirmed",
                    retryable=True,
                )
            ctx.remember(video_id=video_id)
        warnings = self._extras(ctx, video_id)
        return PublishResult(
            "processing",
            video_id,
            f"https://www.youtube.com/watch?v={video_id}",
            " ".join(warnings) or None,
        )

    def _start(self, ctx) -> str:
        status: dict[str, Any] = {
            "privacyStatus": ctx.options.get("privacy", "private"),
            "selfDeclaredMadeForKids": bool(ctx.options.get("made_for_kids")),
        }
        publish_at = ctx.options.get("publish_at")
        if publish_at:
            status["privacyStatus"] = "private"
            status["publishAt"] = publish_at
        payload = {
            "snippet": {
                "title": ctx.title,
                "description": ctx.description,
                "tags": ctx.tags,
                "categoryId": str(ctx.options.get("category", "27")),
                "defaultLanguage": ctx.options.get("language", "en"),
            },
            "status": status,
        }
        response = self._json(
            ctx.http,
            "POST",
            f"{self.upload}/videos?uploadType=resumable&part=snippet,status",
            {
                **self.bearer(ctx),
                "X-Upload-Content-Length": str(ctx.size),
                "X-Upload-Content-Type": "video/mp4",
            },
            payload,
        )
        location = response.headers.get("location")
        if not location:
            raise PublishError("YouTube did not open an upload.", retryable=True)
        return location

    def _send(self, ctx, session: str, offset: int) -> str | None:
        for start, data in ctx.chunks(offset):
            response = ctx.http.request(
                "PUT",
                session,
                headers={
                    **self.bearer(ctx),
                    "Content-Type": "video/mp4",
                    "Content-Range": (
                        f"bytes {start}-{start + len(data) - 1}/{ctx.size}"
                    ),
                },
                body=data,
            )
            if response.status in {200, 201}:
                return response.json().get("id")
            if response.status != 308:
                _raise_for(response, self.label)
        return None

    def _extras(self, ctx, video_id: str) -> list[str]:
        """Optional additions; their failure never hides a confirmed upload."""
        warnings = []

        def attempt(name: str, action) -> None:
            if ctx.checkpoint.get(name):
                return
            try:
                _raise_for(action(), self.label)
                ctx.remember(**{name: True})
            except PublishError as exc:
                warnings.append(f"{name.capitalize()} was not added: {exc}")

        if ctx.thumbnail:
            attempt(
                "thumbnail",
                lambda: ctx.http.request(
                    "POST",
                    f"{self.upload}/thumbnails/set?videoId={video_id}",
                    headers={**self.bearer(ctx), "Content-Type": "image/jpeg"},
                    body=ctx.thumbnail,
                ),
            )
        if ctx.captions:
            boundary = "wanger" + uuid4().hex
            meta = json.dumps(
                {
                    "snippet": {
                        "videoId": video_id,
                        "language": ctx.options.get("language", "en"),
                        "name": "",
                    }
                }
            )
            body = (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{meta}\r\n--{boundary}\r\nContent-Type: application/octet-stream"
                f"\r\n\r\n{ctx.captions}\r\n--{boundary}--\r\n"
            ).encode()
            attempt(
                "captions",
                lambda: ctx.http.request(
                    "POST",
                    f"{self.upload}/captions?uploadType=multipart&part=snippet",
                    headers={
                        **self.bearer(ctx),
                        "Content-Type": f"multipart/related; boundary={boundary}",
                    },
                    body=body,
                ),
            )
        playlist = ctx.options.get("playlist")
        if playlist:
            payload = {
                "snippet": {
                    "playlistId": playlist,
                    "resourceId": {"kind": "youtube#video", "videoId": video_id},
                }
            }
            attempt(
                "playlist",
                lambda: ctx.http.request(
                    "POST",
                    f"{self.api}/playlistItems?part=snippet",
                    headers={
                        **self.bearer(ctx),
                        "Content-Type": "application/json",
                    },
                    body=json.dumps(payload).encode(),
                ),
            )
        return warnings

    def poll(self, ctx, remote_id):
        data = self._json(
            ctx.http,
            "GET",
            f"{self.api}/videos?part=status,processingDetails&id={remote_id}",
            self.bearer(ctx),
        ).json()
        if not data.get("items"):
            raise PublishError("YouTube no longer lists this video.", code="missing")
        item = data["items"][0]
        state = item.get("status", {})
        url = f"https://www.youtube.com/watch?v={remote_id}"
        if state.get("uploadStatus") in {"failed", "rejected", "deleted"}:
            reason = state.get("failureReason") or state.get("rejectionReason")
            raise PublishError(f"YouTube could not process the video: {reason}")
        if state.get("uploadStatus") != "processed":
            return PublishResult("processing", remote_id, url)
        privacy = state.get("privacyStatus", "private")
        detail = f"Visibility on YouTube: {privacy}."
        if state.get("publishAt"):
            detail += f" Scheduled by YouTube for {state['publishAt']}."
        return PublishResult("published", remote_id, url, detail)

    def metrics(self, http, token, account, remote_id):
        data = self._json(
            http,
            "GET",
            f"{self.api}/videos?part=statistics&id={remote_id}",
            self.bearer(token),
        ).json()
        items = data.get("items") or [{}]
        values = items[0].get("statistics", {})
        return {
            name: int(values[key])
            for name, key in (
                ("views", "viewCount"),
                ("likes", "likeCount"),
                ("comments", "commentCount"),
            )
            if str(values.get(key, "")).isdigit()
        }


class _MetaAdapter(Adapter):
    authorize_url = "https://www.facebook.com/v25.0/dialog/oauth"
    token_url = GRAPH + "/oauth/access_token"
    scope_separator = ","

    def exchange(self, http, app, code, redirect_uri, verifier):
        short = super().exchange(http, app, code, redirect_uri, verifier)
        # Meta issues short-lived tokens first; publishing needs the 60-day token.
        return self._token_request(
            http,
            app,
            {
                "grant_type": "fb_exchange_token",
                "fb_exchange_token": short["access_token"],
            },
        )

    def _pages(self, http, token, fields: str) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode({"fields": fields, "limit": 100})
        return (
            self._json(http, "GET", f"{GRAPH}/me/accounts?{query}", self.bearer(token))
            .json()
            .get("data", [])
        )


class InstagramAdapter(_MetaAdapter):
    platform, label, priority = "instagram", "Instagram Reels", 2
    scopes = (
        "instagram_basic",
        "instagram_content_publish",
        "pages_show_list",
        "pages_read_engagement",
        "business_management",
    )
    docs_url = (
        "https://developers.facebook.com/docs/instagram-platform/content-publishing/"
    )
    notes = (
        "Needs a professional Instagram account linked to a Facebook Page.",
        "The Meta app needs Facebook Login for Business and App Review before "
        "people outside the app team can publish.",
        "Instagram has no API for scheduling, so Wanger holds the post until its time.",
    )
    supports = ("caption",)
    text_limit = 2200
    max_bytes = 300 * 1024**2
    min_seconds, max_seconds = 3, 900
    aspects = (0.01, 10)

    def destinations(self, http, token):
        result = []
        fields = "name,access_token,instagram_business_account{id,username}"
        for page in self._pages(http, token, fields):
            account = page.get("instagram_business_account")
            if account:
                result.append(
                    {
                        "remote_id": account["id"],
                        "label": "@" + account.get("username", account["id"]),
                        "token": {"access_token": page["access_token"]},
                    }
                )
        return result

    def publish(self, ctx):
        account = ctx.account["remote_id"]
        container = ctx.checkpoint.get("container")
        if not container:
            container = self._json(
                ctx.http,
                "POST",
                f"{GRAPH}/{account}/media",
                self.bearer(ctx),
                {
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": _caption(ctx, self.text_limit),
                    "share_to_feed": bool(ctx.options.get("share_to_feed", True)),
                },
            ).json()["id"]
            ctx.remember(container=container)
        if not ctx.checkpoint.get("uploaded"):
            if ctx.cancelled():
                raise PublishError("Cancelled by user", code="cancelled")
            response = ctx.http.request(
                "POST",
                f"https://rupload.facebook.com/ig-api-upload/v25.0/{container}",
                headers={
                    "Authorization": "OAuth " + ctx.token["access_token"],
                    "offset": "0",
                    "file_size": str(ctx.size),
                    "Content-Type": "application/octet-stream",
                },
                body=_around_file(b"", ctx.media_path, b""),
            )
            _raise_for(response, self.label)
            if response.json().get("success") is False:
                raise PublishError("Instagram rejected the upload.", retryable=True)
            ctx.remember(uploaded=True)
            ctx.progress(90)
        for _attempt in range(60):
            state = (
                self._json(
                    ctx.http,
                    "GET",
                    f"{GRAPH}/{container}?fields=status_code,status",
                    self.bearer(ctx),
                )
                .json()
                .get("status_code")
            )
            if state == "FINISHED":
                break
            if state in {"ERROR", "EXPIRED"}:
                raise PublishError(f"Instagram could not process the video ({state}).")
            if ctx.cancelled():
                raise PublishError("Cancelled by user", code="cancelled")
            ctx.sleep(10)
        else:
            raise PublishError("Instagram is still processing.", retryable=True)
        ctx.committing()
        media_id = self._json(
            ctx.http,
            "POST",
            f"{GRAPH}/{account}/media_publish",
            self.bearer(ctx),
            {"creation_id": container},
        ).json()["id"]
        return PublishResult("processing", media_id)

    def poll(self, ctx, remote_id):
        data = self._json(
            ctx.http,
            "GET",
            f"{GRAPH}/{remote_id}?fields=id,permalink",
            self.bearer(ctx),
        ).json()
        return PublishResult("published", remote_id, data.get("permalink"))

    def metrics(self, http, token, account, remote_id):
        data = self._json(
            http,
            "GET",
            f"{GRAPH}/{remote_id}?fields=like_count,comments_count",
            self.bearer(token),
        ).json()
        return {
            "likes": int(data.get("like_count", 0)),
            "comments": int(data.get("comments_count", 0)),
        }


class FacebookAdapter(_MetaAdapter):
    platform, label = "facebook", "Facebook Page"
    scopes = ("pages_show_list", "pages_manage_posts", "pages_read_engagement")
    docs_url = "https://developers.facebook.com/docs/video-api/guides/publishing/"
    notes = (
        "Publishes to Pages you manage. Facebook has no API for personal profiles.",
        "The Meta app needs App Review for people outside the app team.",
    )
    supports = ("title", "caption", "draft")
    text_limit = 5000
    max_bytes = 1024**3
    max_seconds = 1200

    def destinations(self, http, token):
        return [
            {
                "remote_id": page["id"],
                "label": page["name"],
                "token": {"access_token": page["access_token"]},
            }
            for page in self._pages(http, token, "name,access_token")
        ]

    def _phase(self, ctx, phase: str, files: bytes | None = None, **values) -> dict:
        boundary = "wanger" + uuid4().hex
        parts = b""
        for key, value in {"upload_phase": phase, **values}.items():
            parts += (
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{key}"\r\n\r\n{value}\r\n'
            ).encode()
        if files is not None:
            parts += (
                f"--{boundary}\r\nContent-Disposition: form-data; "
                'name="video_file_chunk"; filename="chunk"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode()
            parts += files + b"\r\n"
        parts += f"--{boundary}--\r\n".encode()
        response = ctx.http.request(
            "POST",
            f"https://graph-video.facebook.com/v25.0/{ctx.account['remote_id']}/videos",
            headers={
                **self.bearer(ctx),
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            body=parts,
        )
        _raise_for(response, self.label)
        return response.json()

    def publish(self, ctx):
        started = self._phase(ctx, "start", file_size=ctx.size)
        session, video_id = started["upload_session_id"], started["video_id"]
        start, end = int(started["start_offset"]), int(started["end_offset"])
        with ctx.media_path.open("rb") as stream:
            while start < end:
                if ctx.cancelled():
                    raise PublishError("Cancelled by user", code="cancelled")
                stream.seek(start)
                step = self._phase(
                    ctx,
                    "transfer",
                    stream.read(end - start),
                    upload_session_id=session,
                    start_offset=start,
                )
                start, end = int(step["start_offset"]), int(step["end_offset"])
                ctx.progress(min(95, start * 95 // ctx.size))
        draft = bool(ctx.options.get("draft"))
        ctx.committing()
        self._phase(
            ctx,
            "finish",
            upload_session_id=session,
            title=_limit(ctx.title, 250),
            description=_caption(ctx, self.text_limit),
            published="false" if draft else "true",
        )
        return PublishResult(
            "processing",
            video_id,
            f"https://www.facebook.com/watch/?v={video_id}",
            "Saved as an unpublished Page video." if draft else None,
        )

    def poll(self, ctx, remote_id):
        data = self._json(
            ctx.http,
            "GET",
            f"{GRAPH}/{remote_id}?fields=status,published,permalink_url",
            self.bearer(ctx),
        ).json()
        state = data.get("status", {}).get("video_status")
        link = data.get("permalink_url")
        url = "https://www.facebook.com" + link if link else None
        if state == "error":
            raise PublishError("Facebook could not process the video.")
        if state != "ready":
            return PublishResult("processing", remote_id, url)
        return PublishResult(
            "published" if data.get("published") else "draft", remote_id, url
        )


class TikTokAdapter(Adapter):
    platform, label, priority = "tiktok", "TikTok", 2
    authorize_url = "https://www.tiktok.com/v2/auth/authorize/"
    token_url = "https://open.tiktokapis.com/v2/oauth/token/"
    scopes = ("user.info.basic", "video.publish", "video.upload")
    scope_separator = ","
    client_param = "client_key"
    pkce = False
    docs_url = "https://developers.tiktok.com/docs/en/content-posting-api-reference-direct-post"
    notes = (
        "Until TikTok audits the app, direct posts are visible only to the account "
        "owner.",
        "“Send to TikTok inbox” lets the creator finish the post inside TikTok.",
    )
    supports = ("privacy", "caption", "draft")
    text_limit = 2200
    max_bytes = 4 * 1024**3
    min_seconds, max_seconds = 3, 600
    api = "https://open.tiktokapis.com/v2"

    def _call(self, http, token, path: str, payload: Any = None, method="POST"):
        response = http.request(
            method,
            self.api + path,
            headers={
                **self.bearer(token),
                "Content-Type": "application/json; charset=UTF-8",
            },
            body=None if method == "GET" else json.dumps(payload or {}).encode(),
        )
        error = response.json().get("error") or {}
        if response.status >= 400 or error.get("code", "ok") != "ok":
            code = str(error.get("code", ""))
            if "rate_limit" in code or "spam_risk" in code:
                raise PublishError(
                    f"TikTok limit reached: {error.get('message', code)}",
                    code="quota",
                    retryable="rate_limit" in code,
                )
            if response.status < 400:
                raise PublishError(f"TikTok rejected the request: {code}")
            _raise_for(response, self.label)
        return response.json().get("data") or {}

    def destinations(self, http, token):
        user = self._call(
            http, token, "/user/info/?fields=open_id,display_name", method="GET"
        ).get("user", {})
        return [
            {
                "remote_id": user.get("open_id") or token.get("open_id", "me"),
                "label": user.get("display_name", "TikTok"),
            }
        ]

    def creator_info(self, http, token) -> dict[str, Any]:
        return self._call(http, token, "/post/publish/creator_info/query/")

    def validate(self, media, post):
        problems = super().validate(media, post)
        options = post.get("options", {})
        if not options.get("draft") and not options.get("privacy"):
            problems.append("Choose who can see the TikTok post.")
        return problems

    def publish(self, ctx):
        draft = bool(ctx.options.get("draft"))
        size = ctx.size
        # TikTok allows 5–64 MB chunks; the last chunk absorbs the remainder.
        chunk = size if size <= 64 * 1024**2 else 32 * 1024**2
        total = max(1, size // chunk)
        source = {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": chunk,
            "total_chunk_count": total,
        }
        payload: dict[str, Any] = {"source_info": source}
        path = "/post/publish/inbox/video/init/"
        if not draft:
            path = "/post/publish/video/init/"
            allowed = self.creator_info(ctx.http, ctx.token).get(
                "privacy_level_options", []
            )
            privacy = ctx.options["privacy"]
            if privacy not in allowed:
                raise PublishError(
                    "TikTok does not allow this visibility for the account. "
                    f"Allowed: {', '.join(allowed)}"
                )
            payload["post_info"] = {
                "title": _caption(ctx, self.text_limit),
                "privacy_level": privacy,
                "disable_comment": bool(ctx.options.get("disable_comment")),
                "disable_duet": bool(ctx.options.get("disable_duet")),
                "disable_stitch": bool(ctx.options.get("disable_stitch")),
                "is_aigc": bool(ctx.options.get("ai_generated")),
            }
        started = self._call(ctx.http, ctx.token, path, payload)
        ctx.remember(publish_id=started["publish_id"])
        # The post goes live by itself once every byte arrives.
        ctx.committing()
        with ctx.media_path.open("rb") as stream:
            for index in range(total):
                first = index * chunk
                data = stream.read(chunk if index < total - 1 else size - first)
                response = ctx.http.request(
                    "PUT",
                    started["upload_url"],
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Range": (
                            f"bytes {first}-{first + len(data) - 1}/{size}"
                        ),
                    },
                    body=data,
                )
                _raise_for(response, self.label)
                ctx.progress(min(95, (index + 1) * 95 // total))
        return PublishResult("processing", started["publish_id"])

    def poll(self, ctx, remote_id):
        data = self._call(
            ctx.http,
            ctx.token,
            "/post/publish/status/fetch/",
            {"publish_id": remote_id},
        )
        state = data.get("status")
        if state == "FAILED":
            raise PublishError(f"TikTok failed: {data.get('fail_reason', 'unknown')}")
        if state == "SEND_TO_USER_INBOX":
            return PublishResult(
                "draft", remote_id, None, "Open TikTok to finish and post the video."
            )
        if state == "PUBLISH_COMPLETE":
            ids = data.get("publicaly_available_post_id") or []
            return PublishResult(
                "published", remote_id, None, f"Post {ids[0]}" if ids else None
            )
        return PublishResult("processing", remote_id)


class LinkedInAdapter(Adapter):
    platform, label = "linkedin", "LinkedIn"
    authorize_url = "https://www.linkedin.com/oauth/v2/authorization"
    token_url = "https://www.linkedin.com/oauth/v2/accessToken"
    scopes = ("openid", "profile", "w_member_social")
    docs_url = (
        "https://learn.microsoft.com/en-us/linkedin/marketing/"
        "community-management/shares/videos-api"
    )
    notes = (
        "Add “Sign In with LinkedIn” and “Share on LinkedIn” to the app.",
        "Company pages need LinkedIn's separate Community Management approval and "
        "are not offered here.",
    )
    supports = ("title", "caption", "visibility")
    text_limit = 3000
    max_bytes = 500 * 1024**2
    min_seconds, max_seconds = 3, 1800
    api = "https://api.linkedin.com/rest"

    def headers(self, ctx) -> dict[str, str]:
        version = os.environ.get("WANGER_LINKEDIN_VERSION", "202610")
        return {
            **self.bearer(ctx),
            "Linkedin-Version": version,
            "X-Restli-Protocol-Version": "2.0.0",
        }

    def destinations(self, http, token):
        data = self._json(
            http, "GET", "https://api.linkedin.com/v2/userinfo", self.bearer(token)
        ).json()
        return [
            {
                "remote_id": f"urn:li:person:{data['sub']}",
                "label": data.get("name", "LinkedIn"),
            }
        ]

    def publish(self, ctx):
        owner = ctx.account["remote_id"]
        video = ctx.checkpoint.get("video")
        if not video:
            value = self._json(
                ctx.http,
                "POST",
                f"{self.api}/videos?action=initializeUpload",
                self.headers(ctx),
                {
                    "initializeUploadRequest": {
                        "owner": owner,
                        "fileSizeBytes": ctx.size,
                        "uploadCaptions": False,
                        "uploadThumbnail": False,
                    }
                },
            ).json()["value"]
            tags = []
            with ctx.media_path.open("rb") as stream:
                for part in value["uploadInstructions"]:
                    if ctx.cancelled():
                        raise PublishError("Cancelled by user", code="cancelled")
                    stream.seek(part["firstByte"])
                    response = ctx.http.request(
                        "PUT",
                        part["uploadUrl"],
                        headers={"Content-Type": "application/octet-stream"},
                        body=stream.read(part["lastByte"] - part["firstByte"] + 1),
                    )
                    _raise_for(response, self.label)
                    tags.append(response.headers.get("etag", "").strip('"'))
                    ctx.progress(min(90, part["lastByte"] * 90 // ctx.size))
            self._json(
                ctx.http,
                "POST",
                f"{self.api}/videos?action=finalizeUpload",
                self.headers(ctx),
                {
                    "finalizeUploadRequest": {
                        "video": value["video"],
                        "uploadToken": value.get("uploadToken", ""),
                        "uploadedPartIds": tags,
                    }
                },
            )
            video = value["video"]
            ctx.remember(video=video)
        for _attempt in range(60):
            state = (
                self._json(
                    ctx.http,
                    "GET",
                    f"{self.api}/videos/{urllib.parse.quote(video, safe='')}",
                    self.headers(ctx),
                )
                .json()
                .get("status")
            )
            if state == "AVAILABLE":
                break
            if state == "PROCESSING_FAILED":
                raise PublishError("LinkedIn could not process the video.")
            ctx.sleep(10)
        else:
            raise PublishError("LinkedIn is still processing.", retryable=True)
        # LinkedIn's "little text" format treats these characters as markup.
        commentary = re.sub(
            r"([\\|{}@\[\]()<>*_~])", r"\\\1", _caption(ctx, self.text_limit - 200)
        )
        ctx.committing()
        response = self._json(
            ctx.http,
            "POST",
            f"{self.api}/posts",
            self.headers(ctx),
            {
                "author": owner,
                "commentary": commentary,
                "visibility": ctx.options.get("privacy", "CONNECTIONS"),
                "distribution": {
                    "feedDistribution": "MAIN_FEED",
                    "targetEntities": [],
                    "thirdPartyDistributionChannels": [],
                },
                "content": {"media": {"title": _limit(ctx.title, 200), "id": video}},
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
            },
        )
        post = response.headers.get("x-restli-id")
        if not post:
            raise PublishError("LinkedIn did not confirm the post.", code="unconfirmed")
        return PublishResult(
            "published", post, f"https://www.linkedin.com/feed/update/{post}/"
        )


class XAdapter(Adapter):
    platform, label = "x", "X"
    authorize_url = "https://x.com/i/oauth2/authorize"
    token_url = "https://api.x.com/2/oauth2/token"
    scopes = (
        "tweet.read",
        "tweet.write",
        "users.read",
        "media.write",
        "offline.access",
    )
    pkce = True
    basic_client_auth = True
    docs_url = "https://docs.x.com/x-api/media/quickstart/media-upload-chunked"
    notes = (
        "X bills API use according to your developer plan. Check it before connecting.",
        "Videos longer than 140 seconds need an eligible account.",
    )
    supports = ("caption",)
    text_limit = 280
    max_bytes = 512 * 1024**2
    max_seconds = 140
    aspects = (1 / 3, 3)
    api = "https://api.x.com/2"

    def destinations(self, http, token):
        data = self._json(
            http, "GET", f"{self.api}/users/me", self.bearer(token)
        ).json()["data"]
        return [{"remote_id": data["id"], "label": "@" + data["username"]}]

    def publish(self, ctx):
        media_id = ctx.checkpoint.get("media_id")
        if not media_id:
            media_id = self._json(
                ctx.http,
                "POST",
                f"{self.api}/media/upload/initialize",
                self.bearer(ctx),
                {
                    "media_type": "video/mp4",
                    "total_bytes": ctx.size,
                    "media_category": "tweet_video",
                },
            ).json()["data"]["id"]
            for index, (_offset, data) in enumerate(ctx.chunks(size=4 * 1024**2)):
                boundary = "wanger" + uuid4().hex
                body = (
                    f"--{boundary}\r\nContent-Disposition: form-data; "
                    f'name="segment_index"\r\n\r\n{index}\r\n--{boundary}\r\n'
                    'Content-Disposition: form-data; name="media"; filename="media"'
                    "\r\nContent-Type: application/octet-stream\r\n\r\n"
                ).encode()
                body += data + f"\r\n--{boundary}--\r\n".encode()
                _raise_for(
                    ctx.http.request(
                        "POST",
                        f"{self.api}/media/upload/{media_id}/append",
                        headers={
                            **self.bearer(ctx),
                            "Content-Type": f"multipart/form-data; boundary={boundary}",
                        },
                        body=body,
                    ),
                    self.label,
                )
            self._json(
                ctx.http,
                "POST",
                f"{self.api}/media/upload/{media_id}/finalize",
                self.bearer(ctx),
            )
            ctx.remember(media_id=media_id)
        for _attempt in range(60):
            info = (
                self._json(
                    ctx.http,
                    "GET",
                    f"{self.api}/media/upload?command=STATUS&media_id={media_id}",
                    self.bearer(ctx),
                )
                .json()
                .get("data", {})
                .get("processing_info")
            )
            if not info or info.get("state") == "succeeded":
                break
            if info.get("state") == "failed":
                raise PublishError("X could not process the video.")
            ctx.sleep(min(30, info.get("check_after_secs", 5)))
        else:
            raise PublishError("X is still processing the video.", retryable=True)
        ctx.committing()
        post = self._json(
            ctx.http,
            "POST",
            f"{self.api}/tweets",
            self.bearer(ctx),
            {
                "text": self._text(ctx),
                "media": {"media_ids": [media_id]},
            },
        ).json()["data"]["id"]
        return PublishResult("published", post, f"https://x.com/i/status/{post}")

    def _text(self, ctx) -> str:
        text = _caption(ctx, self.text_limit)
        while x_length(text) > self.text_limit:
            text = text[:-2].rstrip() + "…"
        return text

    def metrics(self, http, token, account, remote_id):
        data = self._json(
            http,
            "GET",
            f"{self.api}/tweets/{remote_id}?tweet.fields=public_metrics",
            self.bearer(token),
        ).json()
        values = data.get("data", {}).get("public_metrics", {})
        return {
            "views": values.get("impression_count", 0),
            "likes": values.get("like_count", 0),
            "comments": values.get("reply_count", 0),
            "shares": values.get("retweet_count", 0),
        }


class PinterestAdapter(Adapter):
    platform, label = "pinterest", "Pinterest"
    authorize_url = "https://www.pinterest.com/oauth/"
    token_url = "https://api.pinterest.com/v5/oauth/token"
    scopes = ("boards:read", "pins:read", "pins:write", "user_accounts:read")
    scope_separator = ","
    basic_client_auth = True
    docs_url = "https://developers.pinterest.com/docs/api/v5/media-create/"
    notes = (
        "Video Pins need an app with standard access; trial access cannot create "
        "public Pins.",
        "Each connected destination is one board. A cover image is required.",
    )
    supports = ("title", "caption", "thumbnail", "link")
    text_limit = 800
    max_bytes = 2 * 1024**3
    min_seconds, max_seconds = 4, 900
    aspects = (0.5, 1.91)
    api = "https://api.pinterest.com/v5"

    def destinations(self, http, token):
        data = self._json(
            http, "GET", f"{self.api}/boards?page_size=100", self.bearer(token)
        ).json()
        return [
            {"remote_id": item["id"], "label": item["name"]}
            for item in data.get("items", [])
        ]

    def validate(self, media, post):
        problems = super().validate(media, post)
        if not post.get("has_thumbnail"):
            problems.append("Pinterest needs a cover image. Choose a thumbnail.")
        return problems

    def publish(self, ctx):
        media_id = ctx.checkpoint.get("media_id")
        if not media_id:
            started = self._json(
                ctx.http,
                "POST",
                f"{self.api}/media",
                self.bearer(ctx),
                {"media_type": "video"},
            ).json()
            media_id = started["media_id"]
            boundary = "wanger" + uuid4().hex
            body = b"".join(
                (
                    f"--{boundary}\r\nContent-Disposition: form-data; "
                    f'name="{key}"\r\n\r\n{value}\r\n'
                ).encode()
                for key, value in started["upload_parameters"].items()
            )
            body += (
                f"--{boundary}\r\nContent-Disposition: form-data; "
                'name="file"; filename="video.mp4"\r\n'
                "Content-Type: video/mp4\r\n\r\n"
            ).encode()
            body = _around_file(
                body, ctx.media_path, f"\r\n--{boundary}--\r\n".encode()
            )
            _raise_for(
                ctx.http.request(
                    "POST",
                    started["upload_url"],
                    headers={
                        "Content-Type": f"multipart/form-data; boundary={boundary}"
                    },
                    body=body,
                ),
                self.label,
            )
            ctx.progress(85)
            ctx.remember(media_id=media_id)
        for _attempt in range(60):
            state = (
                self._json(
                    ctx.http, "GET", f"{self.api}/media/{media_id}", self.bearer(ctx)
                )
                .json()
                .get("status")
            )
            if state == "succeeded":
                break
            if state == "failed":
                raise PublishError("Pinterest could not process the video.")
            ctx.sleep(10)
        else:
            raise PublishError("Pinterest is still processing.", retryable=True)
        ctx.committing()
        payload = {
            "board_id": ctx.account["remote_id"],
            "title": _limit(ctx.title, 100),
            "description": _caption(ctx, self.text_limit),
            "media_source": {
                "source_type": "video_id",
                "media_id": media_id,
                "cover_image_content_type": "image/jpeg",
                "cover_image_data": base64.b64encode(ctx.thumbnail or b"").decode(),
            },
        }
        if ctx.options.get("link"):
            payload["link"] = ctx.options["link"]
        pin = self._json(
            ctx.http, "POST", f"{self.api}/pins", self.bearer(ctx), payload
        ).json()["id"]
        return PublishResult("published", pin, f"https://www.pinterest.com/pin/{pin}/")


class WordPressAdapter(Adapter):
    """Self-hosted WordPress through its core REST API and application passwords."""

    platform, label, auth = "wordpress", "WordPress website", "credentials"
    docs_url = "https://developer.wordpress.org/rest-api/reference/posts/"
    notes = (
        "Create an application password under Users → Profile in WordPress.",
        "The site's upload size limit applies. Posts are saved as drafts unless you "
        "choose to publish.",
    )
    supports = ("title", "caption", "draft", "article")
    text_limit = 100_000

    def connect(self, http, values: dict[str, str]) -> tuple[dict, list[dict]]:
        site = values.get("url", "").strip().rstrip("/")
        parts = urllib.parse.urlsplit(site)
        if parts.scheme != "https" or not parts.hostname or parts.username:
            raise PublishError("Enter the site's https:// address.")
        require_public_host(parts.hostname)
        raw = f"{values.get('username', '')}:{values.get('password', '')}".encode()
        token = {"access_token": base64.b64encode(raw).decode(), "site": site}
        user = self._json(
            http,
            "GET",
            f"{site}/wp-json/wp/v2/users/me?context=edit",
            self.bearer(token),
        ).json()
        if not user.get("capabilities", {}).get("upload_files", True):
            raise PublishError("This WordPress user is not allowed to upload files.")
        return token, [{"remote_id": site, "label": parts.hostname}]

    def bearer(self, ctx_or_token):
        token = getattr(ctx_or_token, "token", ctx_or_token)
        return {"Authorization": "Basic " + token["access_token"]}

    def publish(self, ctx):
        site = ctx.token["site"]
        require_public_host(urllib.parse.urlsplit(site).hostname or "")
        media = ctx.checkpoint.get("media")
        if not media:
            response = ctx.http.request(
                "POST",
                f"{site}/wp-json/wp/v2/media",
                headers={
                    **self.bearer(ctx),
                    "Content-Type": "video/mp4",
                    "Content-Disposition": f'attachment; filename="{uuid4().hex}.mp4"',
                },
                body=_around_file(b"", ctx.media_path, b""),
            )
            _raise_for(response, self.label)
            media = {
                "id": response.json()["id"],
                "url": response.json().get("source_url", ""),
            }
            ctx.remember(media=media)
            ctx.progress(90)
        from html import escape

        article = ctx.options.get("article_html") or "".join(
            f"<p>{escape(part)}</p>"
            for part in re.split(r"\n\s*\n", ctx.description)
            if part.strip()
        )
        content = (
            f'<figure class="wp-block-video"><video controls src="'
            f'{escape(media["url"], quote=True)}"></video></figure>{article}'
        )
        ctx.committing()
        post = self._json(
            ctx.http,
            "POST",
            f"{site}/wp-json/wp/v2/posts",
            self.bearer(ctx),
            {
                "title": ctx.title,
                "content": content,
                "status": "publish" if ctx.options.get("draft") is False else "draft",
            },
        ).json()
        return PublishResult(
            "published" if post.get("status") == "publish" else "draft",
            str(post["id"]),
            post.get("link"),
        )


class WebhookAdapter(Adapter):
    """Generic signed HTTPS API for websites and automation tools."""

    platform, label, auth = "webhook", "Generic publishing API", "credentials"
    docs_url = ""
    notes = (
        "Wanger sends a multipart POST signed with HMAC-SHA256 in "
        "X-Wanger-Signature. Your endpoint must answer with JSON containing an "
        "“id”, and optionally a “url”.",
    )
    supports = ("title", "caption")
    text_limit = 100_000

    def connect(self, http, values):
        url = values.get("url", "").strip()
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username:
            raise PublishError("Enter an https:// address.")
        require_public_host(parts.hostname)
        secret = values.get("password", "")
        if len(secret) < 16:
            raise PublishError("Use a signing secret of at least 16 characters.")
        return (
            {"access_token": secret, "site": url},
            [{"remote_id": url, "label": parts.hostname}],
        )

    def publish(self, ctx):
        require_public_host(urllib.parse.urlsplit(ctx.token["site"]).hostname or "")
        boundary = "wanger" + uuid4().hex
        meta = json.dumps(
            {
                "title": ctx.title,
                "description": ctx.description,
                "tags": ctx.tags,
                "idempotency_key": ctx.options.get("idempotency_key"),
            },
            ensure_ascii=False,
        )
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="metadata"\r\nContent-Type: application/json\r\n\r\n{meta}\r\n'
            f"--{boundary}\r\nContent-Disposition: form-data; "
            'name="video"; filename="video.mp4"\r\nContent-Type: video/mp4\r\n\r\n'
        ).encode()
        ending = f"\r\n--{boundary}--\r\n".encode()
        stamp = str(int(time.time()))
        signed = hmac.new(
            ctx.token["access_token"].encode(), stamp.encode() + b".", hashlib.sha256
        )
        reader = _FileBody(body, ctx.media_path, ending)
        while piece := reader.read(1024 * 1024):
            signed.update(piece)
        signature = signed.hexdigest()
        body = _around_file(body, ctx.media_path, ending)
        ctx.committing()
        response = ctx.http.request(
            "POST",
            ctx.token["site"],
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "X-Wanger-Timestamp": stamp,
                "X-Wanger-Signature": "sha256=" + signature,
                "Idempotency-Key": str(ctx.options.get("idempotency_key", "")),
            },
            body=body,
        )
        _raise_for(response, self.label)
        data = response.json()
        if not data.get("id"):
            raise PublishError(
                "The endpoint did not confirm the publication with an id.",
                code="unconfirmed",
            )
        url = str(data.get("url") or "")
        return PublishResult(
            "published", str(data["id"]), url if url.startswith("https://") else None
        )


ADAPTERS: dict[str, Adapter] = {
    adapter.platform: adapter
    for adapter in (
        YouTubeAdapter(),
        InstagramAdapter(),
        TikTokAdapter(),
        FacebookAdapter(),
        LinkedInAdapter(),
        XAdapter(),
        PinterestAdapter(),
        WordPressAdapter(),
        WebhookAdapter(),
    )
}


def rfc3339(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")

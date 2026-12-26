"""One way to call configured services without leaking their credentials."""

from __future__ import annotations

import http.client
import urllib.request

# A connection that breaks in the middle of an answer raises HTTPException, which
# is not an OSError.
CONNECTION_ERRORS = (OSError, http.client.HTTPException)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def open_without_redirects(request: urllib.request.Request, *, timeout: float):
    """Open a request; a redirect becomes an HTTPError.

    The standard opener repeats the Authorization header at the redirect target,
    which would hand a saved API key to another server.
    """
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


def read_whole(response, limit: int) -> bytes:
    """Read at most ``limit`` bytes; a cut connection is an error, not an answer.

    ``read(limit)`` alone returns the received part without any warning, so half
    of a narration would be accepted as the whole.
    """
    data = response.read(limit)
    missing = getattr(response, "length", None)
    if missing and len(data) < limit:
        raise http.client.IncompleteRead(data, missing)
    return data

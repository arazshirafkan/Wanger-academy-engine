"""One way to call configured services without leaking their credentials."""

from __future__ import annotations

import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def open_without_redirects(request: urllib.request.Request, *, timeout: float):
    """Open a request; a redirect becomes an HTTPError.

    The standard opener repeats the Authorization header at the redirect target,
    which would hand a saved API key to another server.
    """
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)

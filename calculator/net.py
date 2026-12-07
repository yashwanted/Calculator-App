"""The app's only access to the internet: fetching a small JSON document.

Two things use it, both optional and both switchable in Settings: currency
rates and the check for a newer version. Requests carry no information about
the user, are HTTPS only, and time out quickly.
"""

from __future__ import annotations

import json
from decimal import Decimal

from . import __version__

# ``ssl`` and ``urllib`` are imported where they are used, not here: they take
# a noticeable part of start-up, and most launches never make a request.

TIMEOUT_SECONDS = 8
MAX_BYTES = 1_000_000  # Far more than either document needs.
USER_AGENT = f"Calculator/{__version__} (+https://github.com/yashwanted/Calculator-App)"


class NetworkError(Exception):
    """The document couldn't be fetched: offline, timed out, or a bad reply."""


class CertificateError(NetworkError):
    """The server's certificate couldn't be verified."""


def is_allowed_redirect(url: str) -> bool:
    """A redirect may only lead to another HTTPS address."""
    return url.startswith("https://")


def urlopen(request, timeout, context):
    """Open a request. A function of this module so tests can replace it.

    Redirects are followed only to other HTTPS addresses.
    """
    from urllib.error import URLError
    from urllib.request import HTTPRedirectHandler, HTTPSHandler, build_opener

    class HttpsOnlyRedirects(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not is_allowed_redirect(newurl):
                raise URLError("Redirected away from HTTPS")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = build_opener(HTTPSHandler(context=context), HttpsOnlyRedirects)
    return opener.open(request, timeout=timeout)


def ssl_context():
    """A verifying context using the bundled root certificates.

    Python's default looks for certificates where Homebrew keeps them, which
    exists on the Mac that built the app but not on others. ``certifi`` is the
    same list, shipped inside the app.
    """
    import ssl

    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def fetch_json(url: str, timeout: float = TIMEOUT_SECONDS) -> object:
    """Fetch and parse a JSON document. Numbers with a decimal point become
    ``Decimal``, so exchange rates keep exactly the digits that were sent.

    Raises ``NetworkError`` (or its subclass ``CertificateError``) on any
    failure; nothing else escapes.
    """
    if not url.startswith("https://"):
        raise NetworkError("Only HTTPS is allowed")
    import ssl
    from http.client import HTTPException
    from urllib.error import URLError
    from urllib.request import Request

    request = Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    try:
        with urlopen(request, timeout=timeout, context=ssl_context()) as response:
            body = response.read(MAX_BYTES + 1)
    except ssl.SSLCertVerificationError as error:
        raise CertificateError(str(error)) from error
    except URLError as error:
        if isinstance(error.reason, ssl.SSLCertVerificationError):
            raise CertificateError(str(error.reason)) from error
        raise NetworkError(str(error)) from error
    except (OSError, HTTPException, ValueError) as error:
        raise NetworkError(str(error)) from error
    if len(body) > MAX_BYTES:
        raise NetworkError("The reply was too large")
    try:
        return json.loads(body.decode("utf-8"), parse_float=Decimal)
    except ValueError as error:  # Includes UnicodeDecodeError.
        raise NetworkError("The reply wasn't valid JSON") from error

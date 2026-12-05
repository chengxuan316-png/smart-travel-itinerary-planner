"""A guide's link -> its readable text, for the traveller who pasted it.

One page, fetched once, because the traveller asked for it, like a reading
view. Pages that need a login or build their text with scripts (often the
case for Xiaohongshu) come back nearly empty; then the traveller is asked to
paste the text instead, rather than this module trying to get around it.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from html.parser import HTMLParser
from typing import List, Optional, Tuple
from urllib.parse import urlparse

import httpx

MAX_BYTES = 2_000_000
#: Less readable text than this is a login wall or a script shell, not a guide.
MIN_TEXT_CHARS = 120
_TIMEOUT_SECONDS = 10.0
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


class GuideLinkError(Exception):
    """The link could not be read; the message says what to do instead."""


class _Text(HTMLParser):
    """Visible text plus the title and description, without scripts or styles."""

    _SKIP = {"script", "style", "noscript", "svg", "template", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self.title = ""
        self.description = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            values = dict(attrs)
            if (values.get("name") or values.get("property") or "").lower() in (
                "description",
                "og:description",
            ):
                content = (values.get("content") or "").strip()
                if len(content) > len(self.description):
                    self.description = content
        if tag in self._SKIP:
            self._skip += 1
        if tag in ("p", "br", "div", "li", "h1", "h2", "h3", "h4", "section", "article"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self._SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def _public(host: str) -> bool:
    """Only addresses on the public internet: never this machine or its network."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
            return False
    return True


def read_link(url: str) -> Tuple[str, Optional[str]]:
    """The page's readable text and its title."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise GuideLinkError("That does not look like a web link. Paste the guide's text instead.")
    if not _public(parsed.hostname):
        raise GuideLinkError("That link points to a private address, so it was not opened.")

    try:
        with httpx.Client(follow_redirects=True, timeout=_TIMEOUT_SECONDS, headers=_HEADERS) as client:
            with client.stream("GET", url.strip()) as response:
                final = response.url.host
                if final and not _public(final):
                    raise GuideLinkError("That link redirects to a private address, so it was not read.")
                if response.status_code != 200:
                    raise GuideLinkError(
                        f"The page answered {response.status_code}. Copy the guide's text and paste it instead."
                    )
                kind = response.headers.get("content-type", "")
                if "html" not in kind and "text" not in kind:
                    raise GuideLinkError("That link is not a web page. Paste the guide's text instead.")
                body = b""
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                encoding = response.encoding or "utf-8"
    except httpx.HTTPError as error:
        raise GuideLinkError("Could not open that link. Copy the guide's text and paste it instead.") from error

    reader = _Text()
    reader.feed(body.decode(encoding, errors="replace"))
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(reader.parts))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    # Social pages often carry the whole note in their description only.
    if len(reader.description) > len(text) / 4:
        text = f"{reader.description}\n{text}"
    if len(text) < MIN_TEXT_CHARS:
        raise GuideLinkError(
            "That page shows little text without a login (common for Xiaohongshu). "
            "Open it, copy the note's text, and paste it here instead."
        )
    return text, (reader.title.strip() or None)

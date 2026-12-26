"""Which visitor a request comes from: one rule for the sign-in limit, the request limits and the heavy line."""

from __future__ import annotations

from fastapi import Request

from .config import get_settings


def client_address(request: Request) -> str:
    """The visitor's address.

    Online, every request reaches the API from nginx on loopback, so the
    visitor's address is taken from X-SatQuery-Client, which nginx fills from
    the host proxy's X-Forwarded-For (last hop = the address the host saw).
    The header is believed only then: anybody else could write what they like in it.
    """
    client = request.client.host if request.client else ""
    forwarded = request.headers.get("x-satquery-client", "")
    if get_settings().hosted and forwarded and client in {"127.0.0.1", "::1"}:
        return forwarded.split(",")[-1].strip()[:64]
    return client

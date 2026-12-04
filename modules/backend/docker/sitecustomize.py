"""Restrict TLS key exchange to classic X25519 on OpenSSL 3.5+ (container networking workaround).

OpenSSL 3.5 offers a hybrid post-quantum key share (X25519MLKEM768) by default. Some networks
drop the resulting large ClientHello, so the TLS handshake stalls until it times out. Pip, the
API, and the ingestion worker then fail to reach PyPI and Google. Limiting the group to X25519
avoids the oversized ClientHello and keeps a classic ECDH exchange.

Python loads this module automatically at interpreter start-up because it is installed into the
venv's ``site-packages``. Set ``PAPITA_TLS_CLASSIC_GROUPS=0`` to disable it.

The patch wraps ``ssl.SSLContext.__new__`` rather than replacing the ``ssl.SSLContext`` name:
the stdlib's property setters look that name up at call time, so swapping it causes recursion.
"""

from __future__ import annotations

import os
import ssl

_CLASSIC_GROUP = "X25519"
_MIN_OPENSSL_FOR_HYBRID_KEY_SHARE = (3, 5)


def _should_apply() -> bool:
    """Return True when the workaround is enabled and the linked OpenSSL offers hybrid key shares.

    Returns:
        Whether ``ssl.SSLContext`` should be patched.
    """
    if os.environ.get("PAPITA_TLS_CLASSIC_GROUPS", "1").strip() == "0":
        return False
    return ssl.OPENSSL_VERSION_INFO[:2] >= _MIN_OPENSSL_FOR_HYBRID_KEY_SHARE


def _install() -> None:
    """Wrap ``ssl.SSLContext.__new__`` so every new context offers only X25519.

    ``SSLContext`` sets up its native state in ``__new__``, so the group must be set there too.
    Every stdlib and third-party client (pip, urllib3, requests, google-auth) builds its context
    through this class, so one patch covers them all.
    """
    original_new = ssl.SSLContext.__new__

    def _classic_group_new(cls: type[ssl.SSLContext], *args: object, **kwargs: object) -> ssl.SSLContext:
        """Create a context and restrict its ECDH group to X25519.

        Args:
            cls: The ``SSLContext`` class being instantiated.
            *args: Positional arguments forwarded to the original constructor.
            **kwargs: Keyword arguments forwarded to the original constructor.

        Returns:
            The configured context instance.
        """
        context = original_new(cls, *args, **kwargs)  # type: ignore[call-overload]  # forwards the stdlib signature
        context.set_ecdh_curve(_CLASSIC_GROUP)
        return context

    ssl.SSLContext.__new__ = staticmethod(_classic_group_new)  # type: ignore[method-assign,assignment]


if _should_apply():
    _install()

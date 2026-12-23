"""Fill gaps in Pyodide's standard library so the unchanged apps run in WebAssembly.

* hashlib.pbkdf2_hmac and hashlib.scrypt come from OpenSSL, which Pyodide's hashlib
  is built without. They are provided here by the ``cryptography`` package (OpenSSL
  compiled to WebAssembly), so stored password hashes verify exactly as on a server.
* WebAssembly has no threads, so anyio's ``to_thread.run_sync`` (used by FastAPI and
  Starlette for sync code) runs the function inline.
"""
from __future__ import annotations

import hashlib
import sys


def _install_kdfs() -> None:
    if hasattr(hashlib, "pbkdf2_hmac") and hasattr(hashlib, "scrypt"):
        return  # a normal CPython build: nothing to do
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    if not hasattr(hashlib, "pbkdf2_hmac"):
        algos = {"sha1": hashes.SHA1, "sha256": hashes.SHA256, "sha512": hashes.SHA512}

        def pbkdf2_hmac(hash_name, password, salt, iterations, dklen=None):
            algo = algos[hash_name.lower()]()
            return PBKDF2HMAC(algorithm=algo, length=dklen or algo.digest_size, salt=bytes(salt),
                              iterations=iterations).derive(bytes(password))

        hashlib.pbkdf2_hmac = pbkdf2_hmac

    if not hasattr(hashlib, "scrypt"):
        def scrypt(password, *, salt, n, r, p, maxmem=0, dklen=64):
            return Scrypt(salt=bytes(salt), length=dklen, n=n, r=r, p=p).derive(bytes(password))

        hashlib.scrypt = scrypt


def _inline_threads() -> None:
    if sys.platform != "emscripten":
        return  # real threads exist outside the browser
    try:
        import anyio.to_thread
    except ImportError:
        return

    async def run_sync(func, *args, abandon_on_cancel=False, cancellable=None, limiter=None):
        return func(*args)

    anyio.to_thread.run_sync = run_sync


_install_kdfs()
_inline_threads()

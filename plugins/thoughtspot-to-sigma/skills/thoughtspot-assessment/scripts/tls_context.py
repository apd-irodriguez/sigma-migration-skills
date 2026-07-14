#!/usr/bin/env python3
"""Verified TLS contexts with an explicit, noisy insecure override."""
import os
import ssl
import sys


def context(insecure_env, service):
    if os.environ.get(insecure_env):
        print(f"WARNING: {insecure_env} set — TLS certificate verification is "
              f"DISABLED for {service} requests. Do not use in production.",
              file=sys.stderr)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        pass
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    return ssl.create_default_context()

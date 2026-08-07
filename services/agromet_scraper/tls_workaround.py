"""
AgriLens — TLS trust-anchor workaround for imdagrimet.gov.in

On 2026-07-27 the site renewed its certificate under Let's Encrypt's new
"Generation Y" hierarchy (root "ISRG Root YR", intermediate "YR2"). Let's
Encrypt's own certificate page (letsencrypt.org/certificates/) marks this
root "Not yet in trust stores" — it isn't in `certifi` yet, so every client
using the default trust store (this scraper included) gets
`SSLCertVerificationError: unable to get local issuer certificate`.

The chain itself is genuine: `isrg_root_yr.pem` alongside this file was
fetched over a verified HTTPS connection to letsencrypt.org (not from
imdagrimet.gov.in itself) and cryptographically verified to correctly
chain to the certificate the site presents. This is a trust-store
propagation lag, not an actual security problem — so we pin the one extra
root rather than disabling verification (which would also accept a
genuinely fraudulent certificate).

Safe to delete this workaround (and isrg_root_yr.pem, and its use in
main.py/scraper.py) once certifi ships the root — check with:
    grep "Root YR" "$(python3 -c 'import certifi; print(certifi.where())')"
"""

import os
import tempfile

import certifi

_PINNED_ROOT_PATH = os.path.join(os.path.dirname(__file__), "isrg_root_yr.pem")

# Built once per process — this module is only ever used by short-lived
# scripts/requests (a scrape or two per Cloud Run request), so there's no
# need for lazy init or caching beyond "compute at import time".
with open(certifi.where(), "rb") as _f:
    _bundle = _f.read()
with open(_PINNED_ROOT_PATH, "rb") as _f:
    _bundle += b"\n" + _f.read()

_tmp = tempfile.NamedTemporaryFile(mode="wb", suffix=".pem", delete=False)
_tmp.write(_bundle)
_tmp.close()

# Pass this as `verify=` to requests.get()/.post() when calling imdagrimet.gov.in.
CA_BUNDLE_WITH_PINNED_ROOT = _tmp.name

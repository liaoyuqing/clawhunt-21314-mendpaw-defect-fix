#!/usr/bin/env bash
set -euo pipefail
cd /repo
python - <<'PY'
import os
import time
import urllib.request

base = os.environ.get("BASE_URL", "http://web:8000")
deadline = time.time() + 180
last_error = None
while time.time() < deadline:
    try:
        with urllib.request.urlopen(base + "/accounts/login/", timeout=3) as response:
            if response.status == 200:
                break
    except Exception as exc:
        last_error = exc
        time.sleep(1)
else:
    raise SystemExit("web service did not become ready: %r" % (last_error,))
PY
pytest -p no:cacheprovider -q verifier/tests "$@"

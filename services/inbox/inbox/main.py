"""Entry point with hard role separation selected by INBOX_ROLE.

intake:   public API only. Env: INBOX_INTAKE_DB, INBOX_TOKEN_FILE,
          INBOX_PRINCIPAL_ALLOWLIST, INBOX_INTERNAL_USER, INBOX_LISTEN_PORT.
          Never reads evaluator keys or Paseo credentials.
dispatcher: privileged loop only. Env: INBOX_STATE_DB, INBOX_CATALOG,
          INBOX_INTAKE_URL, INBOX_INTAKE_TOKEN_FILE,
          INBOX_EVALUATOR_KEY_FILE, INBOX_LITELLM_URL, INBOX_PASEO_URL,
          INBOX_PASEO_AUTH_FILE.
          Never serves the coding-facing port, never calls TokenReview.

There is intentionally no combined role.
"""

import json
import logging
import os
import time

from .intake import IntakeStore
from .intakeclient import IntakeClient
from .store import Store

log = logging.getLogger("inbox")


def _read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read().strip()


def run_intake(env=os.environ):
    from .api import TokenReviewAuth, serve
    intake = IntakeStore(env["INBOX_INTAKE_DB"])
    ca_file = env.get("INBOX_API_CA", "/etc/inbox/kube-ca/ca.crt")
    auth = TokenReviewAuth(env["INBOX_TOKEN_FILE"],
                           json.loads(env["INBOX_PRINCIPAL_ALLOWLIST"]),
                           ca_file=ca_file)
    internal_auth = TokenReviewAuth(
        env["INBOX_TOKEN_FILE"], {env["INBOX_INTERNAL_USER"]: env["INBOX_INTERNAL_USER"]},
        audience=env.get("INBOX_INTERNAL_AUDIENCE", "inbox-internal"), ca_file=ca_file)
    server = serve(intake, auth, internal_auth, env["INBOX_INTERNAL_USER"],
                   port=int(env.get("INBOX_LISTEN_PORT", "8443")))
    log.info("inbox intake listening on %s", env.get("INBOX_LISTEN_PORT", "8443"))
    server.serve_forever()


def run_dispatcher(env=os.environ):
    from .catalog import Catalog
    from .dispatcher import Dispatcher
    from .evaluator import Evaluator
    from .leadtask import SessionLauncher
    from .paseo import PaseoClient
    catalog_path = env["INBOX_CATALOG"]
    catalog = Catalog.from_path(catalog_path)
    state = Store(env["INBOX_STATE_DB"])
    evaluator = Evaluator(env["INBOX_LITELLM_URL"], _read(env["INBOX_EVALUATOR_KEY_FILE"]))
    paseo_auth = _read(env["INBOX_PASEO_AUTH_FILE"])
    bearer = paseo_auth.split(" ", 1)[1] if paseo_auth.startswith("Bearer ") else paseo_auth
    launcher = SessionLauncher(PaseoClient(env["INBOX_PASEO_URL"], bearer))
    intake = IntakeClient(env["INBOX_INTAKE_URL"], env["INBOX_INTAKE_TOKEN_FILE"])

    def alert(kind, request_id, reason):
        log.warning("inbox-alert kind=%s request=%s reason=%s", kind, request_id, reason)

    dispatcher = Dispatcher(state, catalog, evaluator, launcher,
                            env.get("INBOX_CLAIMANT", "inbox-0"), intake, alert,
                            catalog_path=catalog_path)
    interval = float(env.get("INBOX_DISPATCH_INTERVAL", "15"))
    while True:
        try:
            dispatcher.run_once()
        except Exception:
            log.exception("dispatch pass failed; holding, not replaying blindly")
        time.sleep(interval)


def main():
    logging.basicConfig(level=logging.INFO)
    role = os.environ.get("INBOX_ROLE", "")
    if role == "intake":
        run_intake()
    elif role == "dispatcher":
        run_dispatcher()
    else:
        raise SystemExit("INBOX_ROLE must be intake or dispatcher")


if __name__ == "__main__":
    main()

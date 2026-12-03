#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

DEFAULT_ENDPOINT = "http://inbox.inbox.svc.cluster.local:8443"
DEFAULT_TOKEN_FILE = "/var/run/secrets/inbox/token"


class RefuseRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


OPENER = urllib.request.build_opener(RefuseRedirects)


def request(path, payload=None):
    endpoint = os.environ.get("INBOX_URL", DEFAULT_ENDPOINT)
    token_file = os.environ.get("INBOX_TOKEN_FILE", DEFAULT_TOKEN_FILE)
    try:
        token = Path(token_file).read_text().strip()
    except OSError:
        raise SystemExit(f"no inbox identity projected at {token_file}")
    http_request = urllib.request.Request(
        endpoint + path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with OPENER.open(http_request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        reason = error.read().decode("utf-8", "replace").strip()[:200]
        raise SystemExit(f"inbox returned {error.code}: {reason or 'no body'}")
    except OSError as error:
        raise SystemExit(f"inbox unreachable: {error}")


def main():
    parser = argparse.ArgumentParser(description="Tool-request inbox client for coding sessions.")
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit", help="ask for one catalog entry")
    submit.add_argument("--catalog-id", required=True)
    submit.add_argument("--version", required=True)
    submit.add_argument("--purpose", required=True)
    status = commands.add_parser("status", help="read back one request")
    status.add_argument("id", type=int)
    args = parser.parse_args()
    if args.command == "submit":
        result = request("/v1/requests", {"catalog_id": args.catalog_id,
                                          "version": args.version,
                                          "purpose": args.purpose})
    else:
        if args.id < 1:
            parser.error("request id must be a positive integer")
        result = request("/v1/requests/" + str(args.id))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3

import argparse
import base64
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class BootstrapError(Exception):
    pass


class HaClient:
    def __init__(self, url, token):
        self.base = url.rstrip("/")
        self.token = token
        self._entries = None

    def request(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            f"{self.base}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            raise BootstrapError(f"{method} {path}: HTTP {error.code} {error.read().decode()}") from error
        except urllib.error.URLError as error:
            raise BootstrapError(f"{method} {path}: {error.reason}") from error
        return json.loads(body) if body else None

    def entries(self, domain):
        if self._entries is None:
            self._entries = self.request("GET", "/api/config/config_entries/entry") or []
        return [
            entry
            for entry in self._entries
            if entry.get("domain") == domain and entry.get("state") == "loaded"
        ]

    def websocket(self):
        return HaWebSocket(self.base)


class HaWebSocket:
    def __init__(self, url):
        parsed = urlsplit(url)
        if parsed.scheme == "https":
            self.socket = ssl.create_default_context().wrap_socket(
                socket.create_connection((parsed.hostname, parsed.port or 443), timeout=30),
                server_hostname=parsed.hostname,
            )
        elif parsed.scheme == "http":
            self.socket = socket.create_connection(
                (parsed.hostname, parsed.port or 80), timeout=30
            )
        else:
            raise BootstrapError(f"unsupported URL scheme: {parsed.scheme}")
        self.socket.settimeout(30)
        self.buffer = b""
        self.next_id = 1
        key = base64.b64encode(os.urandom(16)).decode()
        host = parsed.netloc
        self.socket.sendall(
            (
                f"GET /api/websocket HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        header = b""
        while b"\r\n\r\n" not in header:
            chunk = self.socket.recv(4096)
            if not chunk:
                raise BootstrapError("websocket handshake closed")
            header += chunk
        status, _, _ = header.partition(b"\r\n")
        if b"101" not in status:
            raise BootstrapError(f"websocket handshake failed: {status.decode()}")
        self.buffer = header.partition(b"\r\n\r\n")[2]
        self._receive()
        self._send({"type": "auth", "access_token": os.environ["HA_TOKEN"]})
        while True:
            message = self._receive()
            if message.get("type") == "auth_ok":
                break
            if message.get("type") == "auth_invalid":
                raise BootstrapError(f"websocket auth failed: {message.get('message')}")

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.socket.close()

    def _read(self, size):
        while len(self.buffer) < size:
            chunk = self.socket.recv(65536)
            if not chunk:
                raise BootstrapError("websocket closed")
            self.buffer += chunk
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def _send(self, message):
        payload = json.dumps(message).encode()
        mask = os.urandom(4)
        length = len(payload)
        header = bytes([0x81])
        if length < 126:
            header += bytes([0x80 | length])
        elif length < 65536:
            header += bytes([0x80 | 126]) + length.to_bytes(2, "big")
        else:
            header += bytes([0x80 | 127]) + length.to_bytes(8, "big")
        self.socket.sendall(header + mask + bytes(value ^ mask[i % 4] for i, value in enumerate(payload)))

    def _receive(self):
        first, second = self._read(2)
        opcode = first & 0x0F
        length = second & 0x7F
        if length == 126:
            length = int.from_bytes(self._read(2), "big")
        elif length == 127:
            length = int.from_bytes(self._read(8), "big")
        if second & 0x80:
            mask = self._read(4)
            payload = bytes(value ^ mask[i % 4] for i, value in enumerate(self._read(length)))
        else:
            payload = self._read(length)
        if opcode == 0x8:
            raise BootstrapError("websocket closed by server")
        if opcode == 0x9:
            return self._receive()
        return json.loads(payload)

    def call(self, message_type, **fields):
        message_id = self.next_id
        self.next_id += 1
        self._send({"id": message_id, "type": message_type, **fields})
        while True:
            message = self._receive()
            if message.get("id") != message_id:
                continue
            if message.get("success") is False:
                raise BootstrapError(f"{message_type}: {message.get('error')}")
            return message.get("result")


def matches(entry, key, value):
    return str(entry.get("data", {}).get(key, "")) == str(value)


def ensure_flow(client, name, domain, payload, matcher, dry_run):
    if dry_run:
        return f"{name}: would ensure", None
    existing = [entry for entry in client.entries(domain) if matcher(entry)]
    if existing:
        return f"{name}: exists", existing[0]["entry_id"]
    flow = client.request("POST", "/api/config/config_entries/flow", {"handler": domain})
    if flow.get("type") == "abort":
        return f"{name}: aborted ({flow.get('reason')})", None
    if flow.get("type") == "create_entry":
        return f"{name}: created", flow.get("result", {}).get("entry_id")
    if flow.get("type") != "form":
        raise BootstrapError(f"{name}: unexpected flow step {flow.get('type')}")
    flow_id = flow["flow_id"]
    while flow.get("type") == "form":
        step = flow.get("step_id")
        user_input = payload.get(step)
        if user_input is None:
            raise BootstrapError(f"{name}: unsupported step {step}")
        flow = client.request(
            "POST", f"/api/config/config_entries/flow/{flow_id}", {"user_input": user_input}
        )
        if flow.get("type") == "abort":
            return f"{name}: aborted ({flow.get('reason')})", None
    if flow.get("type") != "create_entry":
        raise BootstrapError(f"{name}: flow did not create an entry: {flow.get('type')}")
    return f"{name}: created", flow.get("result", {}).get("entry_id")


def reconcile_pipeline(client, args, stt_id, tts_id, dry_run):
    desired = {
        "conversation_engine": "conversation",
        "conversation_language": args.language,
        "language": args.language,
        "name": args.pipeline_name,
        "stt_engine": stt_id,
        "stt_language": args.language,
        "tts_engine": tts_id,
        "tts_language": args.language,
        "tts_voice": args.tts_voice,
        "wake_word_entity": None,
        "wake_word_id": None,
        "prefer_local_intents": True,
    }
    if dry_run:
        return f"pipeline {args.pipeline_name}: would reconcile"
    with client.websocket() as ws:
        pipelines = ws.call("assist_pipeline/pipeline/list") or []
        existing = next((item for item in pipelines if item.get("name") == args.pipeline_name), None)
        if existing is None:
            ws.call("assist_pipeline/pipeline/create", **desired)
            status = f"pipeline {args.pipeline_name}: created"
            pipeline_id = None
        else:
            pipeline_id = existing["pipeline_id"]
            changes = {
                key: value
                for key, value in desired.items()
                if key not in ("name",) and existing.get(key) != value
            }
            if changes:
                ws.call("assist_pipeline/pipeline/update", pipeline_id=pipeline_id, **changes)
                status = f"pipeline {args.pipeline_name}: updated"
            else:
                status = f"pipeline {args.pipeline_name}: unchanged"
        if args.set_preferred:
            pipeline_id = pipeline_id or next(
                item["pipeline_id"]
                for item in ws.call("assist_pipeline/pipeline/list") or []
                if item.get("name") == args.pipeline_name
            )
            ws.call("assist_pipeline/pipeline/set_preferred", pipeline_id=pipeline_id)
            status += ", preferred"
        return status


def parse_args():
    parser = argparse.ArgumentParser(description="Bootstrap local Home Assistant config flows and Assist pipeline")
    parser.add_argument("--url", default=os.environ.get("HA_URL"), help="Home Assistant base URL (or HA_URL)")
    parser.add_argument("--dry-run", action="store_true", help="show intended changes without contacting Home Assistant")
    parser.add_argument("--stt-host", default="wyoming-stt.llm.svc.cluster.local")
    parser.add_argument("--stt-port", type=int, default=10300)
    parser.add_argument("--tts-host", default="wyoming-piper.llm.svc.cluster.local")
    parser.add_argument("--tts-port", type=int, default=10200)
    parser.add_argument("--mqtt-host", default="mosquitto.database.svc.cluster.local")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--pipeline-name", default="Local Assist")
    parser.add_argument("--language", default="en")
    parser.add_argument("--tts-voice", default="en_US-lessac-medium")
    parser.add_argument("--set-preferred", action="store_true")
    return parser.parse_args()


def main():
    args = parse_args()
    if not args.url:
        raise BootstrapError("set --url or HA_URL")
    if not args.dry_run and not os.environ.get("HA_TOKEN"):
        raise BootstrapError("set HA_TOKEN")
    client = HaClient(args.url, os.environ.get("HA_TOKEN", ""))
    statuses = []
    stt_status, stt_id = ensure_flow(
        client,
        "wyoming stt",
        "wyoming",
        {"user": {"host": args.stt_host, "port": args.stt_port}},
        lambda entry: matches(entry, "host", args.stt_host) and matches(entry, "port", args.stt_port),
        args.dry_run,
    )
    statuses.append(stt_status)
    tts_status, tts_id = ensure_flow(
        client,
        "wyoming tts",
        "wyoming",
        {"user": {"host": args.tts_host, "port": args.tts_port}},
        lambda entry: matches(entry, "host", args.tts_host) and matches(entry, "port", args.tts_port),
        args.dry_run,
    )
    statuses.append(tts_status)
    mqtt_status, _ = ensure_flow(
        client,
        "mqtt",
        "mqtt",
        {
            "broker": {
                "broker": args.mqtt_host,
                "port": args.mqtt_port,
                "protocol": "5",
                "other_settings": {},
            }
        },
        lambda entry: matches(entry, "broker", args.mqtt_host),
        args.dry_run,
    )
    statuses.append(mqtt_status)
    if args.dry_run or (stt_id and tts_id):
        statuses.append(reconcile_pipeline(client, args, stt_id, tts_id, args.dry_run))
    else:
        statuses.append(f"pipeline {args.pipeline_name}: skipped (speech entries unavailable)")
    print("\n".join(statuses))


if __name__ == "__main__":
    try:
        main()
    except BootstrapError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)

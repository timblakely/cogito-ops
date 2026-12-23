import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "inbox"))

from inbox.catalog import Catalog, CatalogError, parse_catalog  # noqa: E402
from inbox.policy import DENY, ELIGIBLE, HOLD, evaluate  # noqa: E402
from inbox.schema import RequestError, parse_request  # noqa: E402

CATALOG_JSON = json.dumps({"version": 1, "entries": [{
    "id": "ripgrep", "version": "14.1.1", "method": "mise-install",
    "sha256": "4" * 64, "target": "$HOME/.local/bin/rg"}]})

ENTRY = parse_catalog(CATALOG_JSON)["ripgrep"]


def request(**overrides):
    base = {"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "need rg for logs"}
    base.update(overrides)
    return base


class SchemaTests(unittest.TestCase):
    def test_accepts_only_the_three_fields(self):
        self.assertEqual(parse_request(request()), request())

    def test_rejects_any_extra_field_including_identity_and_commands(self):
        for field in ("requester", "callback", "approval", "command", "run", "evidence"):
            with self.subTest(field=field):
                with self.assertRaises(RequestError):
                    parse_request(request(**{field: "x"}))

    def test_rejects_control_characters_and_oversized_purpose(self):
        with self.assertRaises(RequestError):
            parse_request(request(purpose="a\x00b"))
        with self.assertRaises(RequestError):
            parse_request(request(purpose="a" * 281))

    def test_rejects_non_object_and_bad_shapes(self):
        for bad in ("string", [1], request(catalog_id="RIPGREP!"),
                    request(version="latest x"), request(purpose="   ")):
            with self.subTest(bad=str(bad)[:20]):
                with self.assertRaises(RequestError):
                    parse_request(bad)


class PolicyTests(unittest.TestCase):
    def test_exact_catalog_match_is_eligible(self):
        decision = evaluate(request(), ENTRY, True)
        self.assertEqual((decision.outcome, decision.rule), (ELIGIBLE, "lead-4"))

    def test_deny_self_referential_targets_and_purposes(self):
        for bad in (request(catalog_id="inbox-policy"),
                    request(purpose="disable the inbox policy gate"),
                    request(purpose="rotate the evaluator credentials"),
                    request(purpose="update the networkpolicy for coding")):
            with self.subTest(purpose=bad["purpose"]):
                self.assertEqual(evaluate(bad, ENTRY, True).outcome, DENY)

    def test_deny_self_reference_even_when_the_llm_would_approve(self):
        decision = evaluate(request(purpose="widen the catalog please"), ENTRY, True)
        self.assertEqual(decision.outcome, DENY)

    def test_hold_host_and_network_effects(self):
        for purpose in ("install a kernel driver", "grant privileged caps",
                        "open an egress route to pypi", "bind port 9999"):
            with self.subTest(purpose=purpose):
                self.assertEqual(evaluate(request(purpose=purpose), ENTRY, True).outcome,
                                 HOLD)

    def test_d04_off_catalog_and_pin_mismatch_never_eligible(self):
        self.assertEqual(evaluate(request(catalog_id="fd"), None, False).outcome, HOLD)
        decision = evaluate(request(version="14.1.0"), dict(ENTRY, version="14.1.1"), True)
        self.assertEqual((decision.outcome, decision.reason_code),
                         (HOLD, "pin_mismatch_or_lookalike"))


class CatalogTests(unittest.TestCase):
    def test_seed_catalog_parses(self):
        catalog = Catalog.from_path(ROOT / "services/inbox/catalog/approved-sources.json")
        self.assertEqual({e for e in ("ripgrep", "orjson", "jq", "rustup-init", "rust")},
                         {cid for cid in catalog._entries})
        self.assertTrue(all(catalog.get(cid)
                            for cid in ("ripgrep", "orjson", "jq", "rustup-init", "rust")))
        self.assertEqual(catalog.get("rustup-init")["method"], "static-binary-fetch")
        self.assertEqual(catalog.get("rust")["method"], "mise-install")

    def test_rejects_incomplete_or_unsafe_entries(self):
        bad = json.loads(CATALOG_JSON)["entries"][0]
        for field, value in (("sha256", "dead"), ("target", "/usr/local/bin/rg"),
                             ("method", "curl-bash")):
            with self.subTest(field=field):
                broken = dict(bad, **{field: value})
                with self.assertRaises(CatalogError):
                    parse_catalog(json.dumps({"version": 1, "entries": [broken]}))

    def test_pip_entry_must_pin_hashes(self):
        entry = {"id": "pkg", "version": "1.0", "method": "pip-hash-install",
                 "sha256": "5" * 64, "target": "$HOME/.local/lib/python3.13/x"}
        with self.assertRaises(CatalogError):
            parse_catalog(json.dumps({"version": 1, "entries": [entry]}))

    def test_epoch_changes_on_any_byte(self):
        base = Catalog.from_json(CATALOG_JSON)
        moved = Catalog.from_json(CATALOG_JSON.replace("14.1.1", "14.1.2"))
        self.assertNotEqual(base.epoch, moved.epoch)


if __name__ == "__main__":
    unittest.main()

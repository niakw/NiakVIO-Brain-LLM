"""Synthetic, privacy-safe native response-hint chain; historical-only authority.

Different HTTP status/response-prefix/path events cannot be combined into
false media. No signed URL or original playback is embedded in the test.
"""
import json
import unittest

from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.niakvio_adapter import _provider_android_tv_emulator_observations
from niakvio_brain_llm.routing import route_request


class NativeResponseHintChainTests(unittest.TestCase):
    def ledger(self, pairs):
        return {
            "schemaVersion": 1,
            "authority": "official-android-tv-emulator-diagnostic-only",
            "primaryClient": "tv",
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
            "rows": [{
                "provider": "papadustream",
                "fixture": "health-tv-1396-s1e1",
                "requestType": "tv",
                "manifestScope": "manifest.json",
                "sourceNiakvioSha": "a" * 40,
                "providerArtifactSha256": "b" * 64,
                "officialClientSha": "c" * 40,
                "nativeRunId": "48239923147",
                "appSelected": True,
                "quickJsPhases": ["call", "result"],
                "quickJsReturned": 0,
                "quickJsErrors": [],
                "tvPromiseControl": "bridge_ok",
                "nativeExtractionZeroObserved": True,
                "nativeExtractionPositiveObserved": False,
                "nativeRuntimeUnattributedPhases": ["fetch_status"],
                "nativeRuntimeUnattributedHttpClasses": ["2xx"],
                "nativeRuntimeResponseHintPairs": pairs,
                "readerEvidenceComplete": True,
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
                "url": "https://private.example/?token=NOT_FOR_MEMORY",
            }],
        }

    def observe(self, ledger):
        return _provider_android_tv_emulator_observations(
            ledger, "papadustream",
            current_bundle_sha256="b" * 64,
            active_manifest_scopes=["manifest.json"],
        )

    def route(self, row):
        return route_request(RepairRequest(
            provider_id="papadustream", failure_class="media_extraction_gap",
            status="PARTIAL OK",
            observations=[{"source": "official-android-tv-emulator", "value": row}],
        ))

    def test_exact_source_scoped_2xx_and_mixed_tuples_stay_separate(self):
        pair = {"httpClass": "2xx", "resourceKindHint": "episode_script",
                "responseShapeHint": "html_prefix"}
        two = self.observe(self.ledger([pair]))
        self.assertEqual(len(two), 1)
        self.assertEqual(two[0]["nativeRuntimeResponseHintPairs"], [pair])
        self.assertEqual(
            self.route(two[0]).strategy,
            "discriminate_native_2xx_zero_with_response_hints",
        )
        other = {"httpClass": "4xx", "resourceKindHint": "player_path_hint",
                 "responseShapeHint": "empty_body"}
        mixed_ledger = self.ledger([pair, other])
        mixed_ledger["rows"][0]["nativeRuntimeUnattributedHttpClasses"] = ["2xx", "4xx"]
        mixed = self.observe(mixed_ledger)
        self.assertEqual(mixed[0]["nativeRuntimeResponseHintPairs"], [pair, other])
        decision = self.route(mixed[0])
        self.assertEqual(
            decision.strategy, "discriminate_native_mixed_zero_with_response_hints"
        )
        self.assertEqual(decision.allowed_mutations, [])
        self.assertEqual(decision.target_layer, "unknown")
        self.assertTrue(decision.requires_llm)
        self.assertFalse(mixed[0]["proofAuthority"])
        self.assertFalse(mixed[0]["publicationAuthority"])
        self.assertFalse(mixed[0]["providerMutationAuthority"])
        self.assertNotIn("https://", json.dumps(mixed[0]))

    def test_forgeries_are_dropped_not_promoted(self):
        safe = {"httpClass": "2xx", "resourceKindHint": "episode_script",
                "responseShapeHint": "html_prefix"}
        for injected in (
            {"httpClass": "200", "resourceKindHint": "episode_script",
             "responseShapeHint": "html_prefix"},
            {"httpClass": "2xx", "resourceKindHint": "https://secret.example",
             "responseShapeHint": "html_prefix"},
            {"httpClass": "2xx", "resourceKindHint": "episode_script",
             "responseShapeHint": "SECRET_BLOB"},
            {"httpClass": "2xx", "resourceKindHint": True,
             "responseShapeHint": "html_prefix"},
            {"httpClass": "2xx", "resourceKindHint": "episode_script",
             "responseShapeHint": ["html_prefix"]},
        ):
            with self.subTest(injected=injected):
                rows = self.observe(self.ledger([injected, safe]))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["nativeRuntimeResponseHintPairs"], [safe])
                self.assertNotIn("secret.example", json.dumps(rows[0]))
        for poison in (
            ("providerArtifactSha256", "z" * 64),
            ("manifestScope", "untrusted.json"),
            ("sourceNiakvioSha", "BAD"),
            ("proofAuthority", True),
            ("providerMutationAuthority", True),
        ):
            with self.subTest(poison=poison):
                l = self.ledger([safe])
                l["rows"][0][poison[0]] = poison[1]
                self.assertEqual(self.observe(l), [])

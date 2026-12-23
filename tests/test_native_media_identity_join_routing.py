"""NuvioTV READY can still lack the correct Node/native media identity.

The redacted witness mirrors real Mugiwarastream #49435518896 (anime S01E01).
This test is not a playback certification, and never authorizes JS patches.
"""
from __future__ import annotations

import copy
import json
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.niakvio_adapter import _provider_android_tv_emulator_observations
from niakvio_brain_llm.routing import route_request

SOURCE = Path(__file__).resolve().parents[1] / "scripts/route_android_tv_emulator_feedback.py"
spec = spec_from_file_location("media_identity_join_route", SOURCE)
assert spec and spec.loader
feedback = module_from_spec(spec)
spec.loader.exec_module(feedback)


class MediaIdentityJoinTests(unittest.TestCase):
    sha = "17737ee6527d21baffa17e88e061c3e741173754"
    bundle = "2e98ebf6a13ebb33dd7a300e9c9550c89aaa8e3c8d3fee1fba3869a14182872d"
    run_id = "49435518896"

    def record(self):
        return {
            "provider": "mugiwarastream",
            "sourceNiakvioSha": self.sha,
            "nativeRunId": self.run_id,
            "providerArtifactSha256": self.bundle,
            "officialClientSha": "7834d93280d2b39320858faf71c38258caa0617b",
            "manifestScope": "manifest.json",
            "fixture": "health-anime-95479-s1e1",
            "requestType": "anime",
            "appSelected": True,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionZeroObserved": False,
            "nativeExtractionReturnedCount": 2,
            "quickJsPhases": ["call", "result"],
            "quickJsReturned": 2,
            "playerStates": ["ready"],
            "playerFailureClasses": ["healthy"],
            "readerEvidenceComplete": True,
            "nativeReaderStage": "not_observed",
            "nativeProofDebtTasks": [{
                "kind": "missing_media_identity_or_transport_proof",
                "blockedStage": "node_native_stream_hash_unmatched",
                "nextEvidenceTool": "node_url_rotation_vs_native_final_media",
                "causalHypothesisStatus": "unproven",
                "contextRelation": "no_exact_overlap",
                "peerFixture": "",
                "temporalState": "transition_into_visible_scene_unverified",
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
                "providerJsMutationAllowed": False,
                "rawAddressRetained": False,
            }],
            "proofAuthority": False, "publicationAuthority": False,
            "nativePlaybackAuthority": False, "providerMutationAuthority": False,
            "sensitive": "https://private.example/master.m3u8?token=DO-NOT-LEAK",
        }

    def ledger(self, row=None):
        return {
            "schemaVersion": 1,
            "authority": "official-android-tv-emulator-diagnostic-only",
            "primaryClient": "tv",
            "proofAuthority": False, "publicationAuthority": False,
            "nativePlaybackAuthority": False, "providerMutationAuthority": False,
            "rows": [self.record() if row is None else row],
        }

    def adapted(self, data=None, *, digest=None, scope=None):
        return _provider_android_tv_emulator_observations(
            self.ledger() if data is None else data,
            "mugiwarastream",
            current_bundle_sha256=self.bundle if digest is None else digest,
            active_manifest_scopes=["manifest.json" if scope is None else scope],
        )

    def route(self, row, status="REGRESSION PROVIDER", failure="media_extraction_gap"):
        return route_request(RepairRequest(
            provider_id="mugiwarastream", status=status, failure_class=failure,
            advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": row}],
        ))

    def test_exact_ready_media_unjoined_is_harness_probe_not_provider_mutation(self):
        row = self.record()
        obs = self.adapted()[0]
        self.assertTrue(obs["nativeTvMediaIdentityJoinGap"])
        self.assertEqual(obs["nativeExtractionReturnedCount"], 2)
        self.assertNotIn("sensitive", obs)
        self.assertNotIn("private.example", json.dumps(obs))
        self.assertEqual(feedback._diagnostic_signature(row),
                         "anime:reader_ready_media_identity_join_pending")
        for status, failure in (
            ("REGRESSION PROVIDER", "media_extraction_gap"),
            ("PARTIAL OK", "healthy"),
            ("FULL OK", "healthy"),
        ):
            with self.subTest(status=status):
                decision = self.route(obs, status, failure)
                self.assertEqual(decision.mode, "probe")
                self.assertEqual(decision.target_layer, "harness")
                self.assertEqual(decision.strategy,
                                 "verify_node_url_rotation_vs_native_final_media")
                self.assertEqual(decision.allowed_mutations, [])
                self.assertFalse(decision.requires_llm)
                self.assertTrue(any("episode" in x for x in decision.next_actions))
        # A previous cross-lane route for the same source already recognizes
        # multi-audio UI debt. A separate positive provider must not override.
        self.assertFalse(obs["proofAuthority"])
        self.assertFalse(obs["providerMutationAuthority"])

    def test_forged_or_unbound_task_does_not_create_identity_join(self):
        for path, replacement in (
            ("blockedStage", "stream_identity_unverified"),
            ("nextEvidenceTool", "node_native_final_media_receipt"),
            ("contextRelation", "https://private.example"),
            ("causalHypothesisStatus", "proven"),
            ("proofAuthority", True),
            ("providerMutationAuthority", True),
            ("providerJsMutationAllowed", True),
            ("rawAddressRetained", True),
            ("peerFixture", "other-work"),
        ):
            with self.subTest(path=path):
                row = self.record()
                row["nativeProofDebtTasks"][0][path] = replacement
                self.assertFalse(self.adapted(self.ledger(row))[0][
                    "nativeTvMediaIdentityJoinGap"
                ])
                self.assertNotEqual(
                    feedback._diagnostic_signature(row),
                    "anime:reader_ready_media_identity_join_pending",
                )
        for field, value in (
            ("appSelected", False),
            ("nativeExtractionPositiveObserved", False),
            ("nativeExtractionZeroObserved", True),
            ("nativeExtractionReturnedCount", 0),
            ("nativeExtractionReturnedCount", "2"),
            ("playerStates", ["error"]),
            ("providerMutationAuthority", True),
        ):
            with self.subTest(field=field):
                row = self.record()
                row[field] = value
                obs = self.adapted(self.ledger(row))
                self.assertTrue(not obs or obs[0]["nativeTvMediaIdentityJoinGap"] is False)
        for field, value in (
            ("sourceNiakvioSha", "bad"),
            ("nativeRunId", "bad"),
            ("manifestScope", "vf-no-anime/manifest.json"),
            ("providerArtifactSha256", "d" * 64),
            ("proofAuthority", True),
        ):
            row = self.record()
            row[field] = value
            self.assertEqual(self.adapted(self.ledger(row)), [], field)
        self.assertEqual(self.adapted(digest="a" * 64), [])
        self.assertEqual(self.adapted(scope="vf/manifest.json"), [])

    def test_audio_ui_and_identity_witnesses_are_distinct(self):
        # A Purstream multi-audio observation has no Node/native mismatch task;
        # it cannot inherit Mugi's identity comparator.
        row = self.record()
        row["provider"] = "purstream"
        row["requestType"] = "tv"
        row["fixture"] = "health-tv-1396-s1e1"
        row["nativeExtractionReturnedCount"] = 1
        row["nativeProofDebtTasks"] = []
        self.assertNotEqual(feedback._diagnostic_signature(row),
                            "tv:reader_ready_media_identity_join_pending")
        # A duplicate/conflicting task fails closed rather than arbitrarily
        # choosing a family or attributing a second provider mutation.
        row = self.record()
        row["nativeProofDebtTasks"] *= 2
        self.assertFalse(self.adapted(self.ledger(row))[0][
            "nativeTvMediaIdentityJoinGap"
        ])


if __name__ == "__main__":
    unittest.main()

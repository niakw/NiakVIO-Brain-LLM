"""Real native TV HLS READY must reach Brain's identity owner, never JS repair.

Neko-Sama / Purstream are real source-positive families and their READY player
is insufficient to certify the requested episode/movie. Cover the consumer
adapter AND the actual causal router, including the healthy PARTIAL OK early
skip and tampered source/digest/fixture authority.
"""
from __future__ import annotations

import copy
import json
import unittest

from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.niakvio_adapter import _provider_android_tv_emulator_observations
from niakvio_brain_llm.routing import route_request
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = spec_from_file_location("brain_native_ready_feedback", root / "scripts/route_android_tv_emulator_feedback.py")
assert spec and spec.loader
feedback = module_from_spec(spec)
spec.loader.exec_module(feedback)


class SourcePinnedReadyIdentityDebtTests(unittest.TestCase):
    source_sha = "a" * 40
    digest = "b" * 64
    client_sha = "c" * 40
    native_run_id = "48239911961"

    @staticmethod
    def scope(lane: str):
        return ("high-school-of-the-dead-2010-s01e01" if lane == "anime"
                else "health-movie-157336")

    def ledger(self, lane="anime"):
        p = "neko-sama" if lane == "anime" else "purstream"
        return {
            "schemaVersion": 1,
            "authority": "official-android-tv-emulator-diagnostic-only",
            "primaryClient": "tv",
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
            "rows": [{
                "provider": p,
                "fixture": self.scope(lane),
                "requestType": lane,
                "manifestScope": "manifest.json",
                "sourceNiakvioSha": self.source_sha,
                "providerArtifactSha256": self.digest,
                "officialClientSha": self.client_sha,
                "nativeRunId": self.native_run_id,
                "appSelected": True,
                "nativeExtractionPositiveObserved": True,
                "nativeExtractionZeroObserved": False,
                "nativeExtractionReturnedCount": 1,
                "playerStates": ["ready"],
                "readerEvidenceComplete": False,
                "nativeReaderStage": "hls_ready_identity_unverified",
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
                "rawSignedMediaUrl": "https://private.example/hls?token=DO-NOT-LEAK",
            }],
        }

    def get(self, data, lane):
        p = "neko-sama" if lane == "anime" else "purstream"
        return _provider_android_tv_emulator_observations(
            data, p,
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )

    def route(self, row, lane):
        return route_request(RepairRequest(
            provider_id="neko-sama" if lane == "anime" else "purstream",
            failure_class="healthy", status="PARTIAL OK",
            observations=[{"source": "official-android-tv-emulator", "value": row}],
        ))

    def test_native_ready_episode_debt_survives_partial_ok_skip_and_groups(self):
        ledger = self.ledger("anime")
        observed = self.get(ledger, "anime")
        self.assertEqual(len(observed), 1)
        row = observed[0]
        self.assertEqual(row["nativeReaderStage"], "hls_ready_identity_unverified")
        self.assertEqual(row["sourceRunId"], self.native_run_id)
        decision = self.route(row, "anime")
        self.assertEqual(decision.mode, "probe")
        self.assertEqual(decision.target_layer, "unknown")
        self.assertEqual(decision.strategy, "verify_provider_owned_episode_season_coordinates")
        self.assertFalse(decision.requires_llm)
        self.assertEqual(decision.allowed_mutations, [])
        self.assertTrue(any("season" in action and "episode" in action for action in decision.next_actions))
        self.assertTrue(any("different episode" in action for action in decision.next_actions))
        self.assertEqual(
            feedback._diagnostic_signature(ledger["rows"][0]),
            "anime:reader_ready_identity_pending",
        )
        self.assertNotIn("https://", json.dumps(row))
        for flag in ("proofAuthority", "nativePlaybackAuthority",
                     "publicationAuthority", "providerMutationAuthority"):
            self.assertIs(row[flag], False)

    def test_movie_ready_identity_debt_without_oracle_title_never_skips(self):
        observed = self.get(self.ledger("movie"), "movie")
        self.assertEqual(len(observed), 1)
        row = observed[0]
        self.assertIsNone(row["nativeMovieTitleDebt"])
        decision = self.route(row, "movie")
        self.assertEqual(decision.mode, "probe")
        self.assertEqual(decision.strategy, "verify_provider_owned_movie_title_runtime_provenance")
        self.assertEqual(decision.allowed_mutations, [])
        self.assertTrue(any("10/20" in x for x in decision.next_actions))
        self.assertEqual(feedback._diagnostic_signature(self.ledger("movie")["rows"][0]),
                         "movie:reader_ready_identity_pending")

    def test_signed_hls_ready_not_accepted_without_exact_source_and_runtime(self):
        original = self.ledger("anime")
        for field, value in (
            ("nativeReaderStage", "FULL OK"),
            ("nativeReaderStage", "video_decoded"),
            ("nativeReaderStage", "https://private.example"),
            ("playerStates", ["timeout"]),
            ("appSelected", False),
            ("nativeExtractionPositiveObserved", False),
            ("nativeExtractionZeroObserved", True),
        ):
            with self.subTest(field=field, value=value):
                changed = copy.deepcopy(original)
                changed["rows"][0][field] = value
                result = self.get(changed, "anime")
                self.assertEqual(len(result), 1)
                row = result[0]
                self.assertEqual(row["nativeReaderStage"], "not_observed")
                self.assertEqual(self.route(row, "anime").mode, "skip")
                self.assertNotEqual(
                    feedback._diagnostic_signature(changed["rows"][0]),
                    "anime:reader_ready_identity_pending",
                )
        for field, value in (
            ("sourceNiakvioSha", "WRONG"),
            ("providerArtifactSha256", "d" * 64),
            ("manifestScope", "vf-no-anime/manifest.json"),
            ("nativeRunId", "unknown"),
            ("providerMutationAuthority", True),
            ("publicationAuthority", True),
            ("nativePlaybackAuthority", True),
            ("proofAuthority", True),
        ):
            with self.subTest(field=field):
                changed = copy.deepcopy(original)
                changed["rows"][0][field] = value
                self.assertEqual(self.get(changed, "anime"), [])

    def test_historical_native_receipt_forgery_does_not_create_route(self):
        row = self.get(self.ledger("anime"), "anime")[0]
        for field, value in (
            ("sourceNiakvioSha", "WRONG"),
            ("sourceRunId", "unknown"),
            ("providerArtifactSha256", "BAD"),
            ("historicalOnly", False),
            ("providerMutationAuthority", True),
            ("publicationAuthority", True),
            ("proofAuthority", True),
            ("appSelected", False),
            ("playerStates", ["error"]),
        ):
            changed = copy.deepcopy(row)
            changed[field] = value
            self.assertNotEqual(
                self.route(changed, "anime").strategy,
                "verify_provider_owned_episode_season_coordinates",
                (field, value),
            )

    def test_no_identity_claim_from_unscoped_other_provider(self):
        ledger = self.ledger("anime")
        ledger["rows"].append({
            **ledger["rows"][0], "provider": "unrelated",
            "fixture": "other-anime-2010-s01e01",
            "providerArtifactSha256": "d" * 64,
        })
        only = self.get(ledger, "anime")
        self.assertEqual(len(only), 1)
        self.assertEqual(only[0]["fixture"], self.scope("anime"))
        self.assertEqual(only[0]["sourceRunId"], self.native_run_id)


if __name__ == "__main__":
    unittest.main()

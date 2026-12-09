"""Official native movie-positive stage must be carried per source/run/work.

Synthetic sanitized fixtures reproduce actual run 48256460354 stages. They
are not streamed media, provider repairs, or identity/playback proof.
"""
from __future__ import annotations

import copy
import unittest
from unittest.mock import patch

from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.niakvio_adapter import _provider_android_tv_emulator_observations
from niakvio_brain_llm.routing import route_request, _official_native_positive_movie_stage_debt
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "scripts/route_android_tv_emulator_feedback.py"
spec = spec_from_file_location("native_movie_positive_exact_work", path)
assert spec and spec.loader
feedback = module_from_spec(spec)
spec.loader.exec_module(feedback)


class ExactMoviePositiveStageTests(unittest.TestCase):
    source_sha = "a" * 40
    digest = "b" * 64
    native_run = "48256460354"

    @staticmethod
    def task(stage, tool):
        return {
            "kind": "missing_media_identity_or_transport_proof",
            "blockedStage": stage, "nextEvidenceTool": tool,
            "causalHypothesisStatus": "unproven",
            "peerFixture": "",
            "proofAuthority": False, "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
            "providerJsMutationAllowed": False,
            "rawAddressRetained": False,
        }

    def row(self, fixture, state, debt=None):
        positive = state in {"ready", "short_media"}
        return {
            "provider": "papadustream", "fixture": fixture,
            "requestType": "movie", "manifestScope": "manifest.json",
            "sourceNiakvioSha": self.source_sha,
            "nativeRunId": self.native_run,
            "providerArtifactSha256": self.digest,
            "officialClientSha": "c" * 40, "appSelected": True,
            "nativeExtractionPositiveObserved": positive,
            "nativeExtractionZeroObserved": not positive,
            "nativeExtractionReturnedCount": 1 if positive else 0,
            "quickJsPhases": ["call", "result"],
            "quickJsReturned": 1 if positive else 0,
            "playerStates": [] if state == "zero" else [state],
            "playerFailureClasses": ["healthy"] if state == "ready" else [],
            "nativeProofDebtTasks": [debt] if debt else [],
            "nativeReaderStage": "not_observed",
            "nativeRuntimeUnattributedPhases": ["fetch_status"] if state == "zero" else [],
            "nativeRuntimeUnattributedCategories": ["none"] if state == "zero" else [],
            "nativeRuntimeUnattributedHttpClasses": ["2xx", "4xx"] if state == "zero" else [],
            "nativeRuntimeResponseHintPairs": [],
            "readerEvidenceComplete": False,
            "proofAuthority": False, "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
            "privateUrl": "https://private.example/?token=NOT_FOR_OUTPUT",
        }

    def data(self):
        ready = self.row("health-movie-157336", "ready",
                         self.task("conflicting_evidence", "identity_provenance_reconciliation"))
        short = self.row("deadpool-2016", "short_media",
                         self.task("node_native_stream_hash_unmatched", "node_native_final_media_receipt"))
        zeros = [self.row(f"generic-movie-{i}", "zero") for i in range(9)]
        return {
            "schemaVersion": 1,
            "authority": "official-android-tv-emulator-diagnostic-only",
            "primaryClient": "tv",
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
            "rows": [*zeros, ready, short],
        }

    def observed(self, data=None):
        return _provider_android_tv_emulator_observations(
            data or self.data(), "papadustream",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )

    def route(self, row):
        return route_request(RepairRequest(
            provider_id="papadustream", status="PARTIAL OK",
            failure_class="healthy", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": row}],
        ))

    def test_adapter_retains_both_real_movie_positive_stages_under_budget(self):
        result = self.observed()
        self.assertLessEqual(len(result), 4)
        by_fixture = {x["fixture"]: x for x in result}
        self.assertIn("deadpool-2016", by_fixture)
        self.assertIn("health-movie-157336", by_fixture)
        short = by_fixture["deadpool-2016"]
        ready = by_fixture["health-movie-157336"]
        self.assertEqual(short["nativeMoviePositiveStageDebt"], "short_media_unjoined")
        self.assertEqual(ready["nativeMoviePositiveStageDebt"], "ready_identity_conflict")
        self.assertEqual(short["nativeExtractionReturnedCount"], 1)
        self.assertFalse(ready["nativePlaybackAuthority"])
        self.assertNotIn("privateUrl", repr(result))
        self.assertNotIn("NOT_FOR_OUTPUT", repr(result))

    def test_causal_routing_does_not_skip_partial_ok_or_invent_film_identity(self):
        result = {x["fixture"]: x for x in self.observed()}
        self.assertEqual(
            self.route(result["health-movie-157336"]).strategy,
            "reconcile_native_ready_conflicting_movie_identity",
        )
        self.assertEqual(
            self.route(result["deadpool-2016"]).strategy,
            "trace_native_short_movie_stream_and_provenance",
        )
        for name in ("health-movie-157336", "deadpool-2016"):
            decision = self.route(result[name])
            self.assertEqual(decision.mode, "probe")
            self.assertFalse(decision.requires_llm)
            self.assertEqual(decision.allowed_mutations, [])
        generic = next(x for x in result.values() if not x["nativeExtractionPositiveObserved"])
        self.assertEqual(self.route(generic).mode, "skip")

    def test_feedback_router_isolates_exact_work_before_causal_decision(self):
        data = self.data()
        seen = []

        def factory(_checkout, provider):
            self.assertEqual(provider, "papadustream")
            return RepairRequest(
                provider_id=provider, status="PARTIAL OK",
                failure_class="healthy", advisor_only=True,
                observations=[
                    {"source": "official-android-tv-emulator", "value": item}
                    for item in self.observed(data)
                ],
            )

        def router(request):
            actual = [x["value"] for x in request.observations or []
                      if x.get("source") == "official-android-tv-emulator"]
            self.assertEqual(len(actual), 1,
                             "unrelated fixtures cannot bias the causal Brain")
            seen.append(actual[0]["fixture"])
            return route_request(request)

        with (
            patch.object(feedback, "native_blocking_origin_priority_experiment", return_value={}),
            patch.object(feedback, "native_hls_root_receipt_experiment", return_value={}),
            patch.object(feedback, "native_hls_receipt_dedupe_experiment", return_value={}),
        ):
            plan = feedback.build(
                data, self.source_sha, self.native_run,
                checkout="unused", request_builder=factory, router=router,
            )
        strategies = {x["fixture"]: x["strategy"] for x in plan["routes"]}
        self.assertEqual(strategies["health-movie-157336"],
                         "reconcile_native_ready_conflicting_movie_identity")
        self.assertEqual(strategies["deadpool-2016"],
                         "trace_native_short_movie_stream_and_provenance")
        self.assertEqual(plan["providerCount"], 1)
        self.assertEqual(len(seen), plan["routeCount"])
        self.assertEqual(len(set(seen)), len(seen))
        self.assertFalse(plan["modelExecuted"])
        self.assertFalse(plan["providerMutationAuthority"])
        self.assertNotIn("NOT_FOR_OUTPUT", repr(plan))

    def test_malformed_identity_debt_and_provenance_never_gain_stage_authority(self):
        data = self.data()
        for mutation in (
            lambda x: x.update(providerArtifactSha256="d" * 64),
            lambda x: x.update(manifestScope="vf/manifest.json"),
            lambda x: x.update(publicationAuthority=True),
            lambda x: x["nativeProofDebtTasks"][0].update(proofAuthority=True),
            lambda x: x["nativeProofDebtTasks"][0].update(
                nextEvidenceTool="https://private.example/?token=SECRET"),
            lambda x: x.update(nativeExtractionPositiveObserved=False),
            lambda x: x.update(playerStates=[]),
        ):
            forged = copy.deepcopy(data)
            row = forged["rows"][-2]
            mutation(row)
            result = {x["fixture"]: x for x in self.observed(forged)}
            if "health-movie-157336" in result:
                self.assertEqual(result["health-movie-157336"]["nativeMoviePositiveStageDebt"],
                                 "none")
                self.assertEqual(_official_native_positive_movie_stage_debt(
                    result["health-movie-157336"]), "none")
            self.assertNotIn("SECRET", repr(result))
        valid = {x["fixture"]: x for x in self.observed()}["health-movie-157336"]
        for forged in (
            {**valid, "sourceRunId": "WRONG"},
            {**valid, "nativePlaybackAuthority": True},
            {**valid, "appSelected": False},
            {**valid, "playerStates": []},
        ):
            self.assertEqual(_official_native_positive_movie_stage_debt(forged), "none")


if __name__ == "__main__":
    unittest.main()

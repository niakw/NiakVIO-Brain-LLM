"""Official NuvioTV emulator feedback must reach Brain routing, never mutation."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from niakvio_brain_llm.niakvio_adapter import (
    _provider_android_tv_emulator_observations,
    _provider_native_candidate_experiment_history,
)
from niakvio_brain_llm.routing import route_request

# Exercise the exact workflow-facing adapter without a heavyweight model.
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

source = Path(__file__).resolve().parents[1] / "scripts/route_android_tv_emulator_feedback.py"
spec = spec_from_file_location("tv_emulator_feedback_route", source)
assert spec and spec.loader
script = module_from_spec(spec)
spec.loader.exec_module(script)


class AndroidTVRouteLoopTests(unittest.TestCase):
    sha = "a" * 40
    digest = "b" * 64
    native_run_id = "44520778916"

    def ledger(self):
        return {
            "schemaVersion": 1,
            "authority": "official-android-tv-emulator-diagnostic-only",
            "primaryClient": "tv",
            "proofAuthority": False, "publicationAuthority": False,
            "nativePlaybackAuthority": False, "providerMutationAuthority": False,
            "rows": [{
                "sourceNiakvioSha": self.sha,
                "nativeRunId": self.native_run_id,
                "provider": "french-manga",
                "fixture": "jujutsu-kaisen-s01e01",
                "requestType": "anime",
                "manifestScope": "manifest.json",
                "providerArtifactSha256": self.digest,
                "appSelected": True,
                "quickJsPhases": ["call"],
                "quickJsReturned": 0,
                "nativeExtractionZeroObserved": True,
                "sameMediaRootSuccessThenForbidden": False,
                "hlsPlaylist2xxNearProviderBudgetZeroObserved": False,
                "nativePrePlayerHostOutcomes": [],
                "tvPromiseControl": "promise_delivery_gap",
                "nativeHardTimeoutObserved": True,
                "nativeHardTimeoutMs": 25000,
                "proofAuthority": False, "publicationAuthority": False,
                "nativePlaybackAuthority": False, "providerMutationAuthority": False,
                "url": "https://token.example/do-not-leak?cookie=SECRET",
            }],
        }

    def fake_request(self, *, observations=True):
        report = self.ledger()
        rows = _provider_android_tv_emulator_observations(
            report, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        ) if observations else []
        return SimpleNamespace(
            advisor_only=False,
            observations=[{"source": "official-android-tv-emulator", "value": x}
                          for x in rows],
        )

    def test_brain_routes_exact_tv_zero_as_diagnostic_only(self):
        def factory(root, provider):
            self.assertEqual(provider, "french-manga")
            return self.fake_request()
        def router(request):
            self.assertTrue(request.advisor_only)
            return SimpleNamespace(
                mode="llm_diagnose", target_layer="client",
                strategy="trace_tv_quickjs_media_context_and_transport",
                allowed_mutations=["provider_js"],
            )
        result = script.build(self.ledger(), self.sha, self.native_run_id,
                              checkout="unused", request_builder=factory,
                              router=router)
        self.assertEqual(result["primaryClient"], "tv")
        self.assertEqual(result["routeCount"], 1)
        self.assertEqual(result["routes"][0]["mode"], "llm_diagnose")
        self.assertEqual(result["routes"][0]["nextStep"],
                         "source_pinned_brain_causal_diagnosis")
        self.assertFalse(result["routes"][0]["providerMutationAuthority"])
        self.assertFalse(result["modelExecuted"])
        self.assertNotIn("allowed_mutations", json.dumps(result))
        for sensitive in ("token.example", "cookie", "SECRET", "https://"):
            self.assertNotIn(sensitive, json.dumps(result))

    def test_sixty_provider_cohort_routes_one_per_signature_not_first_four(self):
        seed = self.ledger()["rows"][0]
        payload = self.ledger()
        payload["rows"] = []
        for i in range(60):
            row = {**seed, "provider": f"cohort{i:02d}",
                   "nativeSourceScriptShapePatterns": [],
                   "tvPromiseControl": "bridge_ok",
                   "nativeHardTimeoutObserved": False,
                   "rawHtml": "SECRET-CONTENT",
                   "url": "https://secret.invalid/path?token=PRIVATE"}
            if i == 58:
                row["nativeSourceScriptShapePatterns"] = ["script_http_missing"]
            if i == 59:
                row["nativeSourceScriptShapePatterns"] = [
                    "script_http_missing", "script_html_2xx",
                ]
            payload["rows"].append(row)
        # An untrusted 61st row cannot create a new group or claim authority.
        payload["rows"].append({
            **payload["rows"][-1], "provider": "forged",
            "providerMutationAuthority": True,
        })

        def factory(root, provider):
            return SimpleNamespace(
                advisor_only=False,
                observations=[{
                    "source": "official-android-tv-emulator",
                    "value": {
                        "sourceRunId": self.native_run_id,
                        "fixture": "jujutsu-kaisen-s01e01",
                        "historicalOnly": True,
                        "proofAuthority": False,
                        "publicationAuthority": False,
                        "nativePlaybackAuthority": False,
                        "providerMutationAuthority": False,
                    },
                }],
            )

        def router(request):
            self.assertTrue(request.advisor_only)
            return SimpleNamespace(
                mode="llm_diagnose", target_layer="unknown",
                strategy="diagnose_source_shape", allowed_mutations=["provider_js"],
            )

        with (
            patch.object(script, "native_blocking_origin_priority_experiment", return_value={}),
            patch.object(script, "native_hls_root_receipt_experiment", return_value={}),
            patch.object(script, "native_hls_receipt_dedupe_experiment", return_value={}),
        ):
            outcome = script.build(payload, self.sha, self.native_run_id,
                                   checkout="unused", request_builder=factory,
                                   router=router)
        self.assertEqual(outcome["preflightObservationCount"], 60)
        self.assertEqual(outcome["preflightDiagnosticSignatureCount"], 3)
        self.assertEqual(outcome["routeCount"], 3)
        self.assertEqual([x["diagnosticSignature"] for x in outcome["routes"]], [
            "anime:script_html_2xx", "anime:script_http_missing",
            "anime:extraction_zero",
        ])
        self.assertEqual([x["provider"] for x in outcome["routes"]], [
            "cohort59", "cohort58", "cohort00",
        ])
        self.assertEqual([x["sameSignatureObservationCount"] for x in outcome["routes"]], [
            1, 1, 58,
        ])
        self.assertEqual(outcome["unroutedDiagnosticSignatureCount"], 0)
        self.assertEqual(outcome["unroutedPreflightObservationCount"], 0)
        self.assertFalse(outcome["modelExecuted"])
        self.assertFalse(outcome["providerMutationAuthority"])
        self.assertTrue(all(x["providerMutationAuthority"] is False
                            and x["publicationAuthority"] is False
                            for x in outcome["routes"]))
        for forbidden in ("SECRET", "PRIVATE", "https://", "forged"):
            self.assertNotIn(forbidden, json.dumps(outcome))

    def test_real_native_positive_movie_families_do_not_collapse_to_other(self):
        # Source-labeled representative cases from actual Android TV run
        # 48256460354. Ledger items are synthetic, *not* fabricated playback
        # certifications. Both are positive extraction, with different debts.
        ledger = self.ledger()
        base = ledger["rows"][0]
        ready = {
            **base, "provider": "papadustream",
            "fixture": "health-movie-157336", "requestType": "movie",
            "nativeExtractionZeroObserved": False,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionReturnedCount": 1,
            "nativeReaderStage": "not_observed",
            "quickJsPhases": ["call", "result"], "quickJsReturned": 1,
            "nativeHardTimeoutObserved": False, "tvPromiseControl": "bridge_ok",
            "playerStates": ["ready"], "playerFailureClasses": [],
            "nativeProofDebtTasks": [{
                "kind": "missing_media_identity_or_transport_proof",
                "blockedStage": "conflicting_evidence",
                "nextEvidenceTool": "identity_provenance_reconciliation",
            }],
        }
        short = {
            **ready, "fixture": "deadpool-2016",
            "playerStates": ["short_media"], "playerFailureClasses": ["short_media"],
            "nativeProofDebtTasks": [{
                "kind": "missing_media_identity_or_transport_proof",
                "blockedStage": "node_native_stream_hash_unmatched",
                "nextEvidenceTool": "node_native_final_media_receipt",
            }],
        }
        zero = {
            **ready, "fixture": "inception-2010",
            "nativeExtractionPositiveObserved": False,
            "nativeExtractionZeroObserved": True,
            "nativeExtractionReturnedCount": 0, "quickJsReturned": 0,
            "playerStates": [], "playerFailureClasses": [],
            "nativeProofDebtTasks": [],
        }
        ledger["rows"] = [zero, short, ready]
        self.assertEqual(script._diagnostic_signature(ready),
                         "movie:reader_ready_identity_conflict")
        self.assertEqual(script._diagnostic_signature(short),
                         "movie:native_extraction_short_media")
        self.assertEqual(script._diagnostic_signature(zero),
                         "movie:extraction_zero")
        seen = []

        def factory(_root, provider):
            self.assertEqual(provider, "papadustream")
            return SimpleNamespace(
                advisor_only=False, observations=[{
                    "source": "official-android-tv-emulator",
                    "value": {
                        "sourceRunId": self.native_run_id,
                        "fixture": r["fixture"],
                        "historicalOnly": True,
                        "proofAuthority": False,
                        "publicationAuthority": False,
                        "nativePlaybackAuthority": False,
                        "providerMutationAuthority": False,
                    },
                } for r in ledger["rows"]],
            )

        def router(request):
            self.assertTrue(request.advisor_only)
            seen.append(True)
            return SimpleNamespace(
                mode="llm_diagnose", target_layer="unknown",
                strategy="source_pinned_diagnostic_only",
                allowed_mutations=["FORGED_PROVIDER_PATCH"],
            )

        with (
            patch.object(script, "native_blocking_origin_priority_experiment", return_value={}),
            patch.object(script, "native_hls_root_receipt_experiment", return_value={}),
            patch.object(script, "native_hls_receipt_dedupe_experiment", return_value={}),
        ):
            plan = script.build(
                ledger, self.sha, self.native_run_id, checkout="unused",
                request_builder=factory, router=router,
            )
        self.assertEqual(plan["routeCount"], 3)
        self.assertEqual(len(seen), 3)
        self.assertEqual([x["diagnosticSignature"] for x in plan["routes"]], [
            "movie:reader_ready_identity_conflict",
            "movie:native_extraction_short_media", "movie:extraction_zero",
        ])
        self.assertTrue(all(x["providerMutationAuthority"] is False
                            and x["publicationAuthority"] is False
                            and x["nativePlaybackAuthority"] is False
                            and x["modelExecuted"] is False for x in plan["routes"]))
        self.assertNotIn("FORGED_PROVIDER_PATCH", json.dumps(plan))
        for bad in (
            {**ready, "nativeExtractionPositiveObserved": False},
            {**ready, "appSelected": False},
            {**ready, "playerStates": []},
        ):
            self.assertNotEqual(script._diagnostic_signature(bad),
                                "movie:reader_ready_identity_conflict")

    def test_exact_native_media3_ui_gap_routes_to_harness_not_provider(self):
        from niakvio_brain_llm.contracts import RepairRequest
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "requestType": "tv", "fixture": "health-tv-1396-s1e1",
            "nativeExtractionZeroObserved": False,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionReturnedCount": 1,
            "nativeHardTimeoutObserved": False,
            "playerStates": ["ready"],
            "readerEvidenceComplete": False,
            "nativeTvMedia3TrackEvidence": [{
                "index": 0, "sourceLogIndex": 0, "media3TrackState": "observed",
                "media3AudioFormats": 2, "media3AudioSupported": 2,
                "media3AudioSelected": 1, "uiAudioTrackCount": 0,
                "audioUiObserverGap": True,
                "diagnosis": "native_tracks_present_but_tv_ui_unverified",
                "nextEvidenceTool": "official_player_track_menu_vs_media3",
                "proofAuthority": False, "publicationAuthority": False,
                "nativePlaybackAuthority": False, "providerJsMutationAllowed": False,
                "contentIdentityAuthority": False, "rawAddressRetained": False,
                "url": "https://private.example/hls?token=SECRET",
            }],
        })
        adapted = _provider_android_tv_emulator_observations(
            ledger, "french-manga", current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(len(adapted), 1)
        self.assertTrue(adapted[0]["nativeTvAudioUiObserverGap"])
        self.assertNotIn("SECRET", json.dumps(adapted))
        self.assertNotIn("private.example", json.dumps(adapted))
        request = RepairRequest(
            provider_id="french-manga", status="FULL OK",
            failure_class="healthy", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": adapted[0]}],
        )
        decision = route_request(request)
        self.assertEqual(decision.mode, "probe")
        self.assertEqual(decision.target_layer, "harness")
        self.assertEqual(decision.strategy,
                         "verify_official_tv_audio_overlay_vs_attached_media3")
        self.assertEqual(decision.allowed_mutations, [])
        self.assertFalse(decision.requires_llm)
        self.assertEqual(script._diagnostic_signature(row), "tv:reader_ready_audio_ui_unverified")

        # Fake or stale observations must never grant the UI-gap routing fact.
        original = dict(row["nativeTvMedia3TrackEvidence"][0])
        for bad in (
            {**original, "media3AudioSupported": 1},
            {**original, "media3AudioSelected": 0},
            {**original, "uiAudioTrackCount": 2},
            {**original, "providerJsMutationAllowed": True},
            {**original, "sourceLogIndex": -1},
            {**original, "media3TrackState": "tracks_pending"},
            {**original, "diagnosis": "native_tracks_observation_inconclusive"},
        ):
            row["nativeTvMedia3TrackEvidence"] = [bad]
            obs = _provider_android_tv_emulator_observations(
                ledger, "french-manga", current_bundle_sha256=self.digest,
                active_manifest_scopes=["manifest.json"],
            )
            self.assertFalse(obs[0]["nativeTvAudioUiObserverGap"], bad)
        row["nativeTvMedia3TrackEvidence"] = [original]
        for field, value in (
            ("nativeExtractionPositiveObserved", False),
            ("appSelected", False),
            ("playerStates", []),
            ("providerMutationAuthority", True),
        ):
            before = row.get(field)
            row[field] = value
            obs = _provider_android_tv_emulator_observations(
                ledger, "french-manga", current_bundle_sha256=self.digest,
                active_manifest_scopes=["manifest.json"],
            )
            self.assertTrue(not obs or obs[0]["nativeTvAudioUiObserverGap"] is False)
            row[field] = before
        # Same shape from a different published JS cannot be reused.
        self.assertEqual(_provider_android_tv_emulator_observations(
            ledger, "french-manga", current_bundle_sha256="c"*64,
            active_manifest_scopes=["manifest.json"],
        ), [])

    def test_native_subtitle_ui_debt_is_harness_probe_even_for_full_ok(self):
        from niakvio_brain_llm.contracts import RepairRequest
        data = self.ledger()
        row = data["rows"][0]
        row.update({
            "requestType": "tv", "fixture": "health-tv-1396-s1e1",
            "nativeExtractionZeroObserved": False,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionReturnedCount": 1,
            "nativeHardTimeoutObserved": False,
            "playerStates": ["ready"],
            "readerEvidenceComplete": False,
            "nativeTvMedia3TrackEvidence": [{
                "index": 0, "sourceLogIndex": 0, "media3TrackState": "observed",
                "media3AudioFormats": 2, "media3AudioSupported": 2,
                "media3AudioSelected": 1, "uiAudioTrackCount": 2,
                "audioUiObserverGap": False,
                "media3TextFormats": 4, "media3TextSupported": 4,
                "media3TextSelected": 0, "uiSubtitleTrackCount": 0,
                "subtitleUiObserverGap": True,
                "diagnosis": "native_tracks_present_but_tv_ui_unverified",
                "nextEvidenceTool": "official_player_track_menu_vs_media3",
                "proofAuthority": False, "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerJsMutationAllowed": False,
                "contentIdentityAuthority": False, "rawAddressRetained": False,
            }],
        })
        adapted = _provider_android_tv_emulator_observations(
            data, "french-manga", current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(len(adapted), 1)
        self.assertTrue(adapted[0]["nativeTvSubtitleUiObserverGap"])
        self.assertFalse(adapted[0]["nativeTvAudioUiObserverGap"])
        for status, failure in (("FULL OK", "healthy"),
                                ("PARTIAL OK", "healthy"),
                                ("NO PROOF", "media_extraction_gap")):
            decision = route_request(RepairRequest(
                provider_id="french-manga", status=status,
                failure_class=failure, advisor_only=True,
                observations=[{"source": "official-android-tv-emulator",
                               "value": adapted[0]}],
            ))
            self.assertEqual(decision.mode, "probe", decision)
            self.assertEqual(decision.target_layer, "harness")
            self.assertEqual(decision.strategy,
                             "verify_official_tv_subtitle_language_card_vs_attached_media3")
            self.assertEqual(decision.allowed_mutations, [])
            self.assertFalse(decision.requires_llm)
        for fake in (
            {**adapted[0], "sourceNiakvioSha": "unverified"},
            {**adapted[0], "appSelected": False},
            {**adapted[0], "nativeExtractionPositiveObserved": False},
            {**adapted[0], "providerMutationAuthority": True},
            {**adapted[0], "nativeTvSubtitleUiObserverGap": False},
        ):
            decision = route_request(RepairRequest(
                provider_id="french-manga", status="FULL OK",
                failure_class="healthy", advisor_only=True,
                observations=[{"source": "official-android-tv-emulator", "value": fake}],
            ))
            self.assertNotEqual(
                decision.strategy,
                "verify_official_tv_subtitle_language_card_vs_attached_media3",
            )


    def test_adapter_drops_malicious_synthetic_control(self):
        rows = _provider_android_tv_emulator_observations(
            self.ledger(), "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(rows[0]["tvPromiseControl"], "promise_delivery_gap")
        self.assertTrue(rows[0]["nativeHardTimeoutObserved"])
        self.assertEqual(rows[0]["nativeHardTimeoutMs"], 25000)
        self.assertFalse(rows[0]["nativePlaybackAuthority"])
        forged = self.ledger()
        forged["rows"][0]["tvPromiseControl"] = "https://private.example/t"
        rows = _provider_android_tv_emulator_observations(
            forged, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(rows[0]["tvPromiseControl"], "not_observed")
        self.assertTrue(rows[0]["nativeHardTimeoutObserved"])
        self.assertEqual(_provider_android_tv_emulator_observations(
            self.ledger(), "french-manga",
            current_bundle_sha256="c" * 64,
            active_manifest_scopes=["manifest.json"],
        ), [])

    def test_attributed_native_zero_plus_unattributed_fetch_error_routes_client_before_provider(self):
        from niakvio_brain_llm.contracts import RepairRequest
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "tvPromiseControl": "bridge_ok",
            "nativeHardTimeoutObserved": False,
            "nativeHardTimeoutMs": 0,
            "readerEvidenceComplete": True,
            "quickJsPhases": ["call", "result"],
            "nativeExtractionZeroObserved": True,
            "nativeRuntimeUnattributedPhases": ["fetch_error"],
            "nativeRuntimeUnattributedCategories": ["unclassified_runtime_error"],
            "nativeRuntimeUnattributedHttpClasses": ["unknown"],
        })
        observations = _provider_android_tv_emulator_observations(
            ledger, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0]["nativeRuntimeUnattributedPhases"], ["fetch_error"])
        request = RepairRequest(
            provider_id="french-manga", status="PROVIDER JS BROKEN",
            failure_class="media_extraction_gap", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": observations[0]}],
        )
        decision = route_request(request)
        self.assertEqual(decision.mode, "llm_diagnose")
        self.assertEqual(decision.target_layer, "client")
        self.assertEqual(decision.strategy,
                         "discriminate_official_tv_fetch_transport_without_provider_mutation")
        self.assertEqual(decision.allowed_mutations, [])
        self.assertTrue(decision.requires_llm)
        self.assertFalse(observations[0]["providerMutationAuthority"])
        self.assertEqual(script._diagnostic_signature(row), "anime:native_runtime_unattributed")
        # No observed runtime failure: the transport decision is not inferred from a zero alone.
        row["nativeRuntimeUnattributedPhases"] = []
        observations = _provider_android_tv_emulator_observations(
            ledger, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        request.observations = [{"source": "official-android-tv-emulator", "value": observations[0]}]
        self.assertNotEqual(
            route_request(request).strategy,
            "discriminate_official_tv_fetch_transport_without_provider_mutation",
        )
        self.assertEqual(script._diagnostic_signature(row), "anime:extraction_zero")

    def test_later_source_pinned_fetch_error_wins_over_first_bare_native_zero(self):
        from niakvio_brain_llm.contracts import RepairRequest
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "nativeExtractionZeroObserved": True,
            "nativeHardTimeoutObserved": False,
            "tvPromiseControl": "bridge_ok",
            "quickJsPhases": ["call", "result"],
            "readerEvidenceComplete": True,
            "nativeRuntimeUnattributedPhases": ["fetch_error"],
            "nativeRuntimeUnattributedCategories": ["unclassified_runtime_error"],
        })
        strong = _provider_android_tv_emulator_observations(
            ledger, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )[0]
        bare = dict(strong)
        bare.update({
            "fixture": "other-anime-2015-s01e01",
            "quickJsPhases": [],
            "nativeRuntimeUnattributedPhases": [],
            "nativeRuntimeUnattributedCategories": [],
        })
        request = RepairRequest(
            provider_id="french-manga", status="REGRESSION PROVIDER",
            failure_class="route_proven_gap", advisor_only=True,
            observations=[
                {"source": "official-android-tv-emulator", "value": bare},
                {"source": "official-android-tv-emulator", "value": strong},
            ],
        )
        decision = route_request(request)
        self.assertEqual(decision.target_layer, "client")
        self.assertEqual(
            decision.strategy, "discriminate_official_tv_fetch_transport_without_provider_mutation",
        )
        self.assertEqual(decision.allowed_mutations, [])
        # Stronger independent same-HLS-root receipt takes precedence when
        # truly observed. It does NOT prove playback or provider ownership.
        bare.update({
            "sameMediaRootSuccessThenForbidden": True,
            "quickJsPhases": ["call", "result"],
            "tvPromiseControl": "bridge_ok",
        })
        request.observations = [
            {"source": "official-android-tv-emulator", "value": bare},
            {"source": "official-android-tv-emulator", "value": strong},
        ]
        self.assertEqual(
            route_request(request).strategy,
            "reuse_successful_hls_root_across_core_validation",
        )

    def test_same_hls_root_success_then_403_routes_to_core_not_provider(self):
        from niakvio_brain_llm.contracts import RepairRequest
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "tvPromiseControl": "bridge_ok",
            "nativeHardTimeoutObserved": False,
            "nativeHardTimeoutMs": 0,
            "nativeExtractionZeroObserved": True,
            "sameMediaRootSuccessThenForbidden": True,
            "quickJsPhases": ["call", "result"],
            "quickJsReturned": 0,
            "url": "https://signed.example/master.m3u8?token=SECRET",
        })
        observations = _provider_android_tv_emulator_observations(
            ledger, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(len(observations), 1)
        observed = observations[0]
        self.assertTrue(observed["sameMediaRootSuccessThenForbidden"])
        self.assertNotIn("signed.example", json.dumps(observed))
        self.assertNotIn("SECRET", json.dumps(observed))
        request = RepairRequest(
            provider_id="french-manga", status="PROVIDER JS BROKEN",
            failure_class="media_extraction_gap", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": observed}],
        )
        route = route_request(request)
        self.assertEqual(route.mode, "llm_diagnose")
        self.assertEqual(route.target_layer, "core")
        self.assertEqual(route.strategy, "reuse_successful_hls_root_across_core_validation")
        self.assertEqual(route.allowed_mutations, [])
        self.assertTrue(route.requires_llm)
        self.assertTrue(any("rematerialize" in step for step in route.next_actions))

        # Without the exact sanitized signature, the provider must not inherit
        # this Core diagnosis from a historical/user-only assumption.
        observed["sameMediaRootSuccessThenForbidden"] = False
        request.observations = [{"source": "official-android-tv-emulator", "value": observed}]
        self.assertNotEqual(
            route_request(request).strategy,
            "reuse_successful_hls_root_across_core_validation",
        )

    def test_nested_hls_master_routes_to_core_without_provider_mutation(self):
        from niakvio_brain_llm.contracts import RepairRequest
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "tvPromiseControl": "bridge_ok",
            "nativeHardTimeoutObserved": False,
            "nativeHardTimeoutMs": 0,
            "nativeExtractionZeroObserved": False,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionReturnedCount": 2,
            "readerEvidenceComplete": True,
            "playerStates": ["error"],
            "playerFailureClasses": ["playback_parser"],
            "nativeHlsTopologyPatterns": ["multivariant_child_multivariant_2xx"],
            "url": "https://private.example/master.m3u8?token=SECRET",
        })
        observations = _provider_android_tv_emulator_observations(
            ledger, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(len(observations), 1)
        observed = observations[0]
        self.assertEqual(observed["playerFailureClasses"], ["playback_parser"])
        self.assertEqual(
            observed["nativeHlsTopologyPatterns"],
            ["multivariant_child_multivariant_2xx"],
        )
        self.assertNotIn("private.example", json.dumps(observed))
        self.assertNotIn("SECRET", json.dumps(observed))
        req = RepairRequest(
            provider_id="french-manga", status="CANDIDATE OK",
            failure_class="candidate_replay_gap", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": observed}],
        )
        decision = route_request(req)
        self.assertEqual(decision.mode, "deterministic_advisor")
        self.assertEqual(decision.target_layer, "core")
        self.assertEqual(decision.strategy, "unwrap_nested_hls_master_before_native_player")
        self.assertEqual(decision.allowed_mutations, [])
        self.assertFalse(decision.requires_llm)

        def factory(root, provider):
            self.assertEqual(provider, "french-manga")
            return RepairRequest(
                provider_id=provider, status="CANDIDATE OK",
                failure_class="candidate_replay_gap", advisor_only=True,
                observations=[{"source": "official-android-tv-emulator", "value": observed}],
            )
        with (
            patch.object(script, "native_blocking_origin_priority_experiment", return_value={}),
            patch.object(script, "native_hls_root_receipt_experiment", return_value={}),
            patch.object(script, "native_hls_receipt_dedupe_experiment", return_value={}),
        ):
            routed = script.build(
                ledger, self.sha, self.native_run_id,
                checkout="unused", request_builder=factory, router=route_request,
            )
        self.assertEqual(routed["routeCount"], 1)
        self.assertEqual(
            routed["routes"][0]["diagnosticSignature"],
            "anime:hls_nested_multivariant",
        )
        self.assertEqual(
            routed["routes"][0]["strategy"],
            "unwrap_nested_hls_master_before_native_player",
        )
        self.assertFalse(routed["providerMutationAuthority"])
        self.assertFalse(routed["publicationAuthority"])

    def test_real_native_terminal_403_keeps_transport_not_provider_mutation(self):
        from niakvio_brain_llm.contracts import RepairRequest
        x = self.ledger()
        row = x["rows"][0]
        row.update({
            "tvPromiseControl": "bridge_ok",
            "nativeHardTimeoutObserved": False,
            "nativeHardTimeoutMs": 0,
            "nativeExtractionZeroObserved": False,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionReturnedCount": 2,
            "playerVideoFormatUnverified": True,
            "independentTerminalHttpStatuses": [403],
            "playerStates": ["ready"],
            "playerFailureClasses": ["healthy"],
            "quickJsReturned": 0,
            "url": "https://private.example/?token=SECRET",
        })
        observations = _provider_android_tv_emulator_observations(
            x, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        self.assertEqual(len(observations), 1)
        observation = observations[0]
        self.assertEqual(observation["nativeExtractionReturnedCount"], 2)
        self.assertTrue(observation["playerVideoFormatUnverified"])
        self.assertEqual(observation["independentTerminalHttpStatuses"], [403])
        self.assertFalse(observation["nativePlaybackAuthority"])
        self.assertNotIn("private.example", json.dumps(observation))
        from niakvio_brain_llm.contracts import RepairRequest
        req = RepairRequest(
            provider_id="french-manga", status="CANDIDATE OK",
            failure_class="candidate_replay_gap", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": observation}],
        )
        route = route_request(req)
        self.assertEqual(route.mode, "llm_diagnose")
        self.assertEqual(route.target_layer, "unknown")
        self.assertEqual(route.strategy, "trace_tv_hls_403_headers_client_fetch_and_decoded_video")
        self.assertEqual(route.allowed_mutations, [])
        self.assertTrue(route.requires_llm)
        tampered = dict(observation)
        tampered["nativeExtractionReturnedCount"] = 0
        req.observations = [{"source": "official-android-tv-emulator", "value": tampered}]
        self.assertNotEqual(
            route_request(req).strategy,
            "trace_tv_hls_403_headers_client_fetch_and_decoded_video",
        )


    def test_source_pinned_player_host_order_generates_candidate_only_brain_experiment(self):
        from niakvio_brain_llm.contracts import RepairRequest
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "tvPromiseControl": "bridge_ok",
            "nativeHardTimeoutObserved": False,
            "nativeHardTimeoutMs": 0,
            "nativeExtractionZeroObserved": True,
            "sameMediaRootSuccessThenForbidden": True,
            "hlsPlaylist2xxNearProviderBudgetZeroObserved": True,
            "nativePrePlayerHostOutcomes": [
                {"kind": "player-page", "sequence": 4, "host": "vidzy.live", "httpStatus": 522},
                {"kind": "player-page", "sequence": 5, "host": "lplaygo.com", "httpStatus": 200},
                {"kind": "hls", "sequence": 6, "host": "", "httpStatus": 200},
            ],
        })
        def factory(root, provider):
            rows = _provider_android_tv_emulator_observations(
                ledger, provider, current_bundle_sha256=self.digest,
                active_manifest_scopes=["manifest.json"],
            )
            return RepairRequest(
                provider_id=provider, status="CANDIDATE OK",
                failure_class="candidate_replay_gap", advisor_only=True,
                observations=[{"source": "official-android-tv-emulator", "value": x} for x in rows],
            )
        result = script.build(
            ledger, self.sha, self.native_run_id,
            checkout="unused", request_builder=factory,
        )
        self.assertEqual(result["routeCount"], 1)
        route = result["routes"][0]
        self.assertEqual(route["mode"], "deterministic_advisor")
        self.assertEqual(route["targetLayer"], "core")
        self.assertEqual(
            route["strategy"],
            "prioritize_native_blocking_player_origin_from_observed_outcome",
        )
        experiment = route["candidateExperiment"]
        self.assertEqual(experiment["experimentType"], "native-blocking-player-origin-priority")
        self.assertEqual(experiment["preferredHosts"], ["lplaygo.com"])
        self.assertEqual(experiment["deprioritizedHosts"], ["vidzy.live"])
        self.assertEqual(experiment["providerArtifactSha256"], self.digest)
        self.assertEqual(experiment["sourceNiakvioSha"], self.sha)
        self.assertEqual(experiment["sourceRunId"], self.native_run_id)
        self.assertTrue(experiment["generatedByBrain"])
        self.assertTrue(experiment["candidateOnly"])
        for flag in ("proofAuthority", "publicationAuthority",
                     "nativePlaybackAuthority", "providerMutationAuthority"):
            self.assertFalse(experiment[flag])
        wire = json.dumps(result)
        for sensitive in ("https://", "token=", "Cookie", "Authorization"):
            self.assertNotIn(sensitive, wire)

        blocked = self.ledger()
        blocked_row = blocked["rows"][0]
        blocked_row.update({
            "nativeExtractionZeroObserved": True,
            "hlsPlaylist2xxNearProviderBudgetZeroObserved": True,
            "nativePrePlayerHostOutcomes": row["nativePrePlayerHostOutcomes"],
        })
        blocked_rows = _provider_android_tv_emulator_observations(
            blocked, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        blocked_request = RepairRequest(
            provider_id="french-manga", status="CANDIDATE OK",
            failure_class="candidate_replay_gap", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": x}
                          for x in blocked_rows],
        )
        self.assertEqual(
            script.native_blocking_origin_priority_experiment(blocked_request), {})

    def test_executed_v29_negative_is_not_regenerated(self):
        from niakvio_brain_llm.contracts import RepairRequest
        from niakvio_brain_llm.native_origin_experiments import (
            native_blocking_origin_priority_experiment,
            native_blocking_origin_priority_prior_attempt,
        )
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "tvPromiseControl": "bridge_ok",
            "nativeHardTimeoutObserved": False,
            "nativeHardTimeoutMs": 0,
            "nativeExtractionZeroObserved": True,
            "sameMediaRootSuccessThenForbidden": True,
            "hlsPlaylist2xxNearProviderBudgetZeroObserved": True,
            "nativePrePlayerHostOutcomes": [
                {"kind": "player-page", "sequence": 4, "host": "vidzy.live", "httpStatus": 522},
                {"kind": "player-page", "sequence": 5, "host": "lplaygo.com", "httpStatus": 200},
                {"kind": "hls", "sequence": 6, "host": "", "httpStatus": 200},
            ],
        })
        observations = _provider_android_tv_emulator_observations(
            ledger, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        request = RepairRequest(
            provider_id="french-manga", status="CANDIDATE OK",
            failure_class="candidate_replay_gap", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": x}
                          for x in observations],
            provider_context={"native_candidate_experiment_history": [{
                "providerId": "french-manga",
                "providerArtifactSha256": self.digest,
                "runtimeScope": "native-blocking-fetch",
                "preferredHosts": ["lplaygo.com"],
                "deprioritizedHosts": ["vidzy.live"],
                "evidencePattern": "player-5xx-then-alternate-2xx-then-hls-2xx-near-budget-zero",
                "candidateOnly": True,
                "generatedByBrain": True,
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
                "candidateAttempts": [{
                    "candidateRunId": "44670000001",
                    "candidateSourceSha": "c" * 40,
                    "candidateJsSha256": "d" * 64,
                    "candidateExecutionObserved": True,
                    "candidateRuntimeReturnedCount": 0,
                    "candidateRestoredObserved": True,
                    "candidateExtractionNonEmpty": False,
                    "candidateTerminalReaderHealthy": False,
                    "candidateDecodedVideoObserved": False,
                    "candidateFrAudioObserved": False,
                    "candidateVerdict": "candidate_zero_stream",
                    "validatedRepair": False,
                    "publicationAllowed": False,
                }],
            }]},
        )
        self.assertEqual(native_blocking_origin_priority_experiment(request), {})
        prior = native_blocking_origin_priority_prior_attempt(request)
        self.assertEqual(prior["attempt"]["candidateVerdict"], "candidate_zero_stream")
        decision = route_request(request)
        self.assertEqual(decision.mode, "llm_diagnose")
        self.assertEqual(decision.strategy, "reuse_successful_hls_root_across_core_validation")
        self.assertEqual(decision.allowed_mutations, [])
        self.assertTrue(any("do not rerun" in step.lower() for step in decision.next_actions))
        self.assertTrue(any("identical hls root" in step.lower() for step in decision.next_actions))

        # The workflow-facing Brain router must expose a *different* bounded
        # candidate program, not the exhausted V29 origin ordering. This is
        # source-only planning, not model execution nor publication.
        workflow_plan = script.build(
            ledger, self.sha, self.native_run_id, checkout="unused",
            request_builder=lambda _root, _provider: request,
        )
        self.assertEqual(workflow_plan["routeCount"], 1)
        workflow_route = workflow_plan["routes"][0]
        self.assertNotIn("candidateExperiment", workflow_route)
        followup = workflow_route["followupCoreExperiment"]
        self.assertEqual(followup["experimentType"], "native-hls-master-receipt-v30")
        self.assertEqual(followup["priorCandidateRunId"], "44670000001")
        self.assertEqual(followup["providerArtifactSha256"], self.digest)
        self.assertFalse(followup["modelExecuted"])
        self.assertFalse(followup["publicationAuthority"])
        self.assertNotIn("https://", json.dumps(workflow_plan))

        # Regression: a runtime-nonempty / extraction-unconfirmed attempt must
        # not swallow an independent HLS 200 -> 403 Core signal. The old router
        # returned from the harness branch before it could reach this case.
        attempt = request.provider_context["native_candidate_experiment_history"][0]["candidateAttempts"][0]
        attempt["candidateVerdict"] = "candidate_runtime_nonempty_unconfirmed_extraction"
        attempt["candidateRuntimeReturnedCount"] = 1
        self.assertEqual(
            route_request(request).strategy,
            "reuse_successful_hls_root_across_core_validation",
        )

        # No independent HLS replay evidence: do not invent a Core diagnosis.
        request.observations[0]["value"]["sameMediaRootSuccessThenForbidden"] = False
        fallback = route_request(request)
        self.assertEqual(fallback.strategy, "repair_native_candidate_extraction_observability")
        self.assertEqual(fallback.target_layer, "harness")
        self.assertEqual(fallback.allowed_mutations, [])

    def test_executed_v29_terminal_decode_moves_to_family_validation(self):
        from niakvio_brain_llm.contracts import RepairRequest
        ledger = self.ledger()
        row = ledger["rows"][0]
        row.update({
            "tvPromiseControl": "bridge_ok",
            "nativeHardTimeoutObserved": False,
            "nativeHardTimeoutMs": 0,
            "nativeExtractionZeroObserved": True,
            "hlsPlaylist2xxNearProviderBudgetZeroObserved": True,
            "nativePrePlayerHostOutcomes": [
                {"kind": "player-page", "sequence": 4, "host": "vidzy.live", "httpStatus": 522},
                {"kind": "player-page", "sequence": 5, "host": "lplaygo.com", "httpStatus": 200},
                {"kind": "hls", "sequence": 6, "host": "", "httpStatus": 200},
            ],
        })
        observations = _provider_android_tv_emulator_observations(
            ledger, "french-manga",
            current_bundle_sha256=self.digest,
            active_manifest_scopes=["manifest.json"],
        )
        request = RepairRequest(
            provider_id="french-manga", status="CANDIDATE OK",
            failure_class="candidate_replay_gap", advisor_only=True,
            observations=[{"source": "official-android-tv-emulator", "value": x}
                          for x in observations],
            provider_context={"native_candidate_experiment_history": [{
                "providerId": "french-manga",
                "providerArtifactSha256": self.digest,
                "runtimeScope": "native-blocking-fetch",
                "preferredHosts": ["lplaygo.com"],
                "deprioritizedHosts": ["vidzy.live"],
                "evidencePattern": "player-5xx-then-alternate-2xx-then-hls-2xx-near-budget-zero",
                "candidateOnly": True,
                "generatedByBrain": True,
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
                "candidateAttempts": [{
                    "candidateRunId": "44670000002",
                    "candidateSourceSha": "c" * 40,
                    "candidateJsSha256": "e" * 64,
                    "candidateExecutionObserved": True,
                    "candidateRuntimeReturnedCount": 1,
                    "candidateRestoredObserved": True,
                    "candidateExtractionNonEmpty": True,
                    "candidateTerminalReaderHealthy": True,
                    "candidateDecodedVideoObserved": True,
                    "candidateFrAudioObserved": True,
                    "candidateVerdict": "candidate_terminal_decode_observed",
                    "validatedRepair": False,
                    "publicationAllowed": False,
                }],
            }]},
        )
        decision = route_request(request)
        self.assertEqual(decision.mode, "deterministic_advisor")
        self.assertEqual(
            decision.strategy,
            "validate_native_origin_priority_across_causal_family_before_promotion",
        )
        self.assertFalse(decision.requires_llm)
        self.assertEqual(decision.allowed_mutations, [])
        self.assertTrue(any("sibling provider" in step for step in decision.next_actions))

    def test_candidate_verdict_memory_is_exact_byte_scoped_and_sanitized(self):
        payload = {
            "schemaVersion": 1,
            "authority": "candidate-only",
            "publicationAuthority": False,
            "providerMutationAuthority": False,
            "rows": [{
                "providerId": "french-manga",
                "providerArtifactSha256": self.digest,
                "runtimeScope": "native-blocking-fetch",
                "preferredHosts": ["lplaygo.com"],
                "deprioritizedHosts": ["vidzy.live"],
                "evidencePattern": "player-5xx-then-alternate-2xx-then-hls-2xx-near-budget-zero",
                "candidateOnly": True,
                "generatedByBrain": True,
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
                "candidateAttempts": [{
                    "candidateRunId": "44670000003",
                    "candidateSourceSha": "c" * 40,
                    "candidateJsSha256": "d" * 64,
                    "candidateExecutionObserved": True,
                    "candidateRuntimeReturnedCount": 1,
                    "candidateRestoredObserved": True,
                    "candidateExtractionNonEmpty": True,
                    "candidateTerminalReaderHealthy": False,
                    "candidateDecodedVideoObserved": False,
                    "candidateFrAudioObserved": False,
                    "candidateVerdict": "candidate_extraction_improved_reader_unverified",
                    "validatedRepair": False,
                    "publicationAllowed": False,
                    "url": "https://private.example/do-not-leak?token=SECRET",
                }],
            }],
        }
        rows = _provider_native_candidate_experiment_history(
            payload, "french-manga", current_bundle_sha256=self.digest,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["preferredHosts"], ["lplaygo.com"])
        self.assertEqual(
            rows[0]["candidateAttempts"][0]["candidateVerdict"],
            "candidate_extraction_improved_reader_unverified",
        )
        wire = json.dumps(rows)
        for sensitive in ("https://", "private.example", "token=", "SECRET", "url"):
            self.assertNotIn(sensitive, wire)
        self.assertEqual(
            _provider_native_candidate_experiment_history(
                payload, "french-manga", current_bundle_sha256="e" * 64,
            ),
            [],
        )

    def test_historical_other_run_not_rerouted(self):
        for sha, run in ((self.sha, "44520778917"),
                         ("c" * 40, self.native_run_id)):
            with self.subTest(sha=sha, run=run):
                r = script.build(self.ledger(), sha, run, checkout="unused",
                                 request_builder=lambda *_: self.fail("stale routed"))
                self.assertEqual(r["routeCount"], 0)

    def test_bundle_mismatch_never_routes(self):
        r = script.build(self.ledger(), self.sha, self.native_run_id, checkout="unused",
                         request_builder=lambda *_: self.fake_request(observations=False))
        self.assertEqual(r["routeCount"], 0)

    def test_forged_authority_or_scope_never_routes(self):
        for field, value in (
            ("proofAuthority", True),
            ("nativePlaybackAuthority", True),
            ("providerMutationAuthority", True),
            ("manifestScope", "no-anime/manifest.json"),
        ):
            ledger = self.ledger()
            ledger["rows"][0][field] = value
            r = script.build(ledger, self.sha, self.native_run_id, checkout="unused",
                             request_builder=lambda *_: self.fail("forged routed"))
            self.assertEqual(r["routeCount"], 0)

    def test_untrusted_envelope_rejected(self):
        for key, value in (
            ("schemaVersion", 2),
            ("primaryClient", "desktop"),
            ("proofAuthority", True),
            ("authority", "verified-tv-player"),
        ):
            ledger = self.ledger()
            ledger[key] = value
            with self.assertRaises(ValueError):
                script.build(ledger, self.sha, self.native_run_id, checkout="unused")


if __name__ == "__main__":
    unittest.main()

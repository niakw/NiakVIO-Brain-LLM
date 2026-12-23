"""Brain handles official TV emulator as primary diagnostic, never provider proof."""
import unittest

from niakvio_brain_llm.niakvio_adapter import _provider_android_tv_emulator_observations


class AndroidTVEmulatorMemoryTests(unittest.TestCase):
    sha = "a" * 64

    def report(self):
        return {
            "schemaVersion": 1,
            "authority": "official-android-tv-emulator-diagnostic-only",
            "primaryClient": "tv",
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
            "rows": [{
                "provider": "french-manga",
                "providerArtifactSha256": self.sha,
                "sourceNiakvioSha": "b" * 40,
                "nativeRunId": "44514660418",
                "officialClientSha": "c" * 40,
                "manifestScope": "manifest.json",
                "fixture": "jujutsu-kaisen-s01e01",
                "requestType": "anime",
                "appSelected": True,
                "quickJsPhases": ["call", "result"],
                "quickJsErrors": ["none", "reference_error", "https://leak.invalid/x"],
                "quickJsReturned": 0,
                "playerStates": ["error", "https://secret.invalid"],
                "readerEvidenceComplete": False,
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
                "privateUrl": "https://secret.invalid",
            }],
        }

    def get(self, data=None, sha=None, scopes=None):
        return _provider_android_tv_emulator_observations(
            data if data is not None else self.report(),
            "french-manga",
            current_bundle_sha256=self.sha if sha is None else sha,
            active_manifest_scopes=["manifest.json"] if scopes is None else scopes,
        )

    def test_source_pinned_fixture_fanout_preserves_distinct_fetch_failure(self):
        data = self.report()
        base = data["rows"][0]
        data["rows"] = []
        for index in range(7):
            row = {
                **base,
                "fixture": f"synthetic-fixture-{index}",
                "nativeRunId": str(46806425064 if index == 0 else 46796598068),
                "quickJsPhases": ["call", "result"] if index in {0, 5} else [],
                "nativeRuntimeUnattributedPhases": (
                    ["fetch_error"] if index in {0, 5} else []
                ),
                "nativeRuntimeUnattributedCategories": (
                    ["connection_error"] if index == 0 else
                    ["unclassified_runtime_error"] if index == 5 else []
                ),
            }
            data["rows"].append(row)
        projected = self.get(data)
        self.assertEqual(len(projected), 4, projected)
        self.assertEqual(projected[0]["nativeRuntimeUnattributedCategories"],
                         ["connection_error"])
        self.assertTrue(any(
            r["nativeRuntimeUnattributedCategories"] ==
            ["unclassified_runtime_error"] and "fetch_error" in
            r["nativeRuntimeUnattributedPhases"]
            for r in projected
        ), projected)
        self.assertEqual(
            len({r["fixture"] for r in projected}), 4, projected,
        )
        self.assertTrue(all(r["historicalOnly"] is True for r in projected))
        self.assertTrue(all(r["proofAuthority"] is False for r in projected))
        self.assertTrue(all(r["providerMutationAuthority"] is False for r in projected))
        # The exact-byte condition is not weakened by causal sampling.
        data["rows"][5]["providerArtifactSha256"] = "f"*64
        projected = self.get(data)
        self.assertFalse(any(
            r["nativeRuntimeUnattributedCategories"] ==
            ["unclassified_runtime_error"] for r in projected
        ), projected)

    def test_consumes_non_authoritative_exact_js_telemetry(self):
        rows = self.get()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["client"], "tv")
        self.assertEqual(row["officialClientSha"], "c" * 40)
        self.assertEqual(row["nativeHardTimeoutOrigin"], "not-observed")
        self.assertEqual(row["requestType"], "anime")
        self.assertEqual(row["quickJsReturned"], 0)
        self.assertEqual(row["quickJsErrors"], ["reference_error"])
        self.assertEqual(row["playerStates"], ["error"])
        self.assertEqual(row["playerFailureClasses"], [])
        self.assertEqual(row["nativeHlsTopologyPatterns"], [])
        self.assertTrue(row["appSelected"])
        self.assertFalse(row["readerEvidenceComplete"])
        self.assertTrue(row["historicalOnly"])
        for flag in ("proofAuthority", "publicationAuthority",
                     "nativePlaybackAuthority", "providerMutationAuthority"):
            self.assertFalse(row[flag])
        self.assertNotIn("privateUrl", row)

    def test_hard_deadline_belongs_to_native_test_harness_not_provider(self):
        data = self.report()
        row = data["rows"][0]
        row["nativeHardTimeoutObserved"] = True
        row["nativeHardTimeoutMs"] = 25000
        observation = self.get(data)[0]
        self.assertTrue(observation["nativeHardTimeoutObserved"])
        self.assertEqual(observation["nativeHardTimeoutMs"], 25000)
        self.assertEqual(observation["nativeHardTimeoutOrigin"], "niakvio-test-harness")
        self.assertFalse(observation["proofAuthority"])
        self.assertFalse(observation["providerMutationAuthority"])
        self.assertFalse(observation["nativePlaybackAuthority"])

    def test_nested_hls_topology_is_enum_only_and_non_authoritative(self):
        data = self.report()
        row = data["rows"][0]
        row["nativeExtractionPositiveObserved"] = True
        row["nativeExtractionReturnedCount"] = 2
        row["playerFailureClasses"] = ["playback_parser", "SECRET"]
        row["nativeHlsTopologyPatterns"] = [
            "multivariant_child_multivariant_2xx",
            "https://secret.invalid/master.m3u8",
        ]
        actual = self.get(data)[0]
        self.assertEqual(actual["playerFailureClasses"], ["playback_parser"])
        self.assertEqual(actual["nativeHlsTopologyPatterns"], ["multivariant_child_multivariant_2xx"])
        for flag in ("proofAuthority", "publicationAuthority",
                     "nativePlaybackAuthority", "providerMutationAuthority"):
            self.assertFalse(actual[flag])
        self.assertNotIn("secret.invalid", repr(actual))
        self.assertNotIn("SECRET", repr(actual))

    def test_hls_near_budget_causal_flag_does_not_gain_repair_authority(self):
        data = self.report()
        row = data["rows"][0]
        row["hlsPlaylist2xxNearProviderBudgetZeroObserved"] = True
        row["nativeExtractionZeroObserved"] = True
        actual = self.get(data)[0]
        self.assertTrue(actual["hlsPlaylist2xxNearProviderBudgetZeroObserved"])
        self.assertTrue(actual["nativeExtractionZeroObserved"])
        self.assertFalse(actual["proofAuthority"])
        self.assertFalse(actual["publicationAuthority"])
        self.assertFalse(actual["nativePlaybackAuthority"])
        self.assertFalse(actual["providerMutationAuthority"])
        row["hlsPlaylist2xxNearProviderBudgetZeroObserved"] = "https://SECRET.invalid/token"
        self.assertFalse(self.get(data)[0]["hlsPlaylist2xxNearProviderBudgetZeroObserved"])
        row["hlsPlaylist2xxNearProviderBudgetZeroObserved"] = True
        row["providerArtifactSha256"] = "c" * 64
        self.assertEqual(self.get(data), [])

    def test_unattributed_native_runtime_transport_is_enum_only_and_cannot_authorize_provider_mutation(self):
        data = self.report()
        row = data["rows"][0]
        row.update({
            "nativeExtractionZeroObserved": True,
            "nativeRuntimeUnattributedPhases": [
                "fetch_error", "fetch_status", "https://private.example/?token=SECRET",
            ],
            "nativeRuntimeUnattributedCategories": [
                "dns_error", "unclassified_runtime_error", "private.example",
            ],
            "nativeRuntimeUnattributedHttpClasses": [
                "unknown", "4xx", "SECRET",
            ],
        })
        result = self.get(data)[0]
        self.assertEqual(result["nativeRuntimeUnattributedPhases"], ["fetch_error", "fetch_status"])
        self.assertEqual(result["nativeRuntimeUnattributedCategories"], ["dns_error", "unclassified_runtime_error"])
        self.assertEqual(result["nativeRuntimeUnattributedHttpClasses"], ["unknown", "4xx"])
        self.assertTrue(result["historicalOnly"])
        self.assertFalse(result["providerMutationAuthority"])
        self.assertFalse(result["proofAuthority"])
        self.assertNotIn("SECRET", repr(result))
        self.assertNotIn("private.example", repr(result))
        # Invalid provider digest cannot import an otherwise plausible network diagnosis.
        row["providerArtifactSha256"] = "c" * 64
        self.assertEqual(self.get(data), [])

    def test_client_ref_is_historical_and_fail_closed(self):
        actual = self.get()[0]
        self.assertEqual(actual["officialClientSha"], "c"*40)
        self.assertTrue(actual["historicalOnly"])
        self.assertFalse(actual["nativePlaybackAuthority"])
        for value in ("https://private.invalid/SECRET", "12345", "Z"*40):
            data = self.report()
            data["rows"][0]["officialClientSha"] = value
            rows = self.get(data)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["officialClientSha"], "")
        old = self.report()
        del old["rows"][0]["officialClientSha"]
        self.assertEqual(self.get(old)[0]["officialClientSha"], "")

    def test_mismatch_never_becomes_current_proof(self):
        self.assertEqual(self.get(sha="c" * 64), [])
        self.assertEqual(self.get(scopes=["vf/manifest.json"]), [])
        self.assertEqual(self.get(sha=""), [])
        for key in ("proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
                    "providerMutationAuthority"):
            data = self.report()
            data["rows"][0][key] = True
            self.assertEqual(self.get(data), [])
            data = self.report()
            data[key] = True
            self.assertEqual(self.get(data), [])

    def test_reject_untrusted_run_or_wrong_media_scope(self):
        for key, value in (
            ("nativeRunId", "oops"),
            ("sourceNiakvioSha", "broken"),
            ("manifestScope", "no-anime/manifest.json"),
            ("requestType", "unknown"),
        ):
            data = self.report()
            data["rows"][0][key] = value
            self.assertEqual(self.get(data), [])


    def test_strict_movie_identity_debt_survives_learning_handoff(self):
        data = self.report()
        row = data["rows"][0]
        row.update({
            "requestType": "movie",
            "fixture": "interstellar-2014",
            "readerEvidenceComplete": False,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionReturnedCount": 1,
            "nativeProofDebtTasks": [{
                "kind": "missing_media_identity_or_transport_proof",
                "blockedStage": "stream_identity_unverified",
                "contextRelation": "overlap_observed",
                "nextEvidenceTool": "provider_owned_movie_title_and_runtime",
                "temporalState": "transition_into_visible_scene_unverified",
                "causalHypothesisStatus": "unproven",
                "peerFixture": "",
                "proofAuthority": False, "publicationAuthority": False,
                "nativePlaybackAuthority": False, "providerMutationAuthority": False,
                "providerJsMutationAllowed": False, "rawAddressRetained": False,
                "url": "https://PRIVATE.example/?secret=TOKEN",
            }],
        })
        result = self.get(data)
        self.assertEqual(len(result), 1)
        debt = result[0]["nativeMovieTitleDebt"]
        self.assertEqual(debt["nextEvidenceTool"], "provider_owned_movie_title_and_runtime")
        self.assertEqual(debt["blockedStage"], "stream_identity_unverified")
        self.assertFalse(result[0]["readerEvidenceComplete"])
        self.assertTrue(result[0]["historicalOnly"])
        self.assertNotIn("PRIVATE", repr(result))
        self.assertNotIn("url", repr(result))
        for flag in ("proofAuthority", "publicationAuthority",
                     "nativePlaybackAuthority", "providerMutationAuthority"):
            self.assertIs(debt[flag], False)
        # Malformed or wrongly scoped debts cannot be imported as positive
        # evidence, a title oracle or a provider mutation authority.
        for change in (
            {"nextEvidenceTool": "source_episode_identity_coordinate"},
            {"blockedStage": "native_stream_not_observed"},
            {"temporalState": "static_or_low_change"},
            {"proofAuthority": True},
            {"providerMutationAuthority": True},
            {"rawAddressRetained": True},
            {"peerFixture": "other-film"},
            {"causalHypothesisStatus": "validated"},
            {"kind": "suspected_cross_work_visual_reuse"},
        ):
            poisoned = self.report()
            poisoned["rows"][0].update(row)
            poisoned["rows"][0]["nativeProofDebtTasks"] = [
                {**row["nativeProofDebtTasks"][0], **change}
            ]
            self.assertIsNone(self.get(poisoned)[0]["nativeMovieTitleDebt"], change)
        wrong = self.report()
        wrong["rows"][0].update(row)
        wrong["rows"][0]["requestType"] = "anime"
        self.assertIsNone(self.get(wrong)[0]["nativeMovieTitleDebt"])
        wrong = self.report()
        wrong["rows"][0].update(row)
        wrong["rows"][0]["providerArtifactSha256"] = "f"*64
        self.assertEqual(self.get(wrong), [])

    def test_source_pinned_audio_and_subtitle_ui_debts_remain_distinct(self):
        """New audio-positive replay must not erase the old audio-gap oracle."""
        data = self.report()
        base = dict(data["rows"][0])
        base.update({
            "requestType": "tv", "fixture": "health-tv-1396-s1e1",
            "nativeExtractionZeroObserved": False,
            "nativeExtractionPositiveObserved": True,
            "nativeExtractionReturnedCount": 1,
            "playerStates": ["ready"], "playerFailureClasses": ["healthy"],
            "readerEvidenceComplete": False,
            "quickJsErrors": [], "quickJsPhases": ["call", "result"],
        })
        evidence_base = {
            "index": 0, "sourceLogIndex": 0, "media3TrackState": "observed",
            "media3AudioFormats": 2, "media3AudioSupported": 2,
            "media3AudioSelected": 1,
            "media3TextFormats": 4, "media3TextSupported": 4,
            "media3TextSelected": 0,
            "diagnosis": "native_tracks_present_but_tv_ui_unverified",
            "nextEvidenceTool": "official_player_track_menu_vs_media3",
            "proofAuthority": False, "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerJsMutationAllowed": False,
            "contentIdentityAuthority": False, "rawAddressRetained": False,
        }
        def witness(run, *, audio_gap, subtitle_gap):
            return {
                **base, "nativeRunId": str(run),
                "nativeTvMedia3TrackEvidence": [{
                    **evidence_base,
                    "uiAudioTrackCount": 0 if audio_gap else 2,
                    "uiSubtitleTrackCount": 0 if subtitle_gap else 2,
                    "audioUiObserverGap": audio_gap,
                    "subtitleUiObserverGap": subtitle_gap,
                    "privateAddress": "https://hidden.invalid/hls?token=SECRET",
                }],
            }
        data["rows"] = [
            witness("49493273856", audio_gap=False, subtitle_gap=True),
            witness("49489006950", audio_gap=False, subtitle_gap=True),
            witness("49483091874", audio_gap=True, subtitle_gap=False),
            witness("49447486947", audio_gap=True, subtitle_gap=False),
            witness("49430900590", audio_gap=True, subtitle_gap=False),
        ]
        rows = self.get(data)
        self.assertLessEqual(len(rows), 4)
        self.assertTrue(any(x["nativeTvSubtitleUiObserverGap"]
                            and not x["nativeTvAudioUiObserverGap"]
                            for x in rows), rows)
        self.assertTrue(any(x["nativeTvAudioUiObserverGap"]
                            and not x["nativeTvSubtitleUiObserverGap"]
                            for x in rows), rows)
        self.assertTrue(all(x["historicalOnly"] is True
                            and x["providerMutationAuthority"] is False
                            and x["nativePlaybackAuthority"] is False for x in rows))
        import json
        self.assertNotIn("SECRET", json.dumps(rows))
        self.assertNotIn("hidden.invalid", json.dumps(rows))
        for bad in (
            {"media3TextSupported": 0},
            {"media3TextSupported": 5},
            {"providerJsMutationAllowed": True},
            {"sourceLogIndex": -1},
            {"media3TrackState": "tracks_pending"},
            {"diagnosis": "native_tracks_observation_inconclusive"},
        ):
            poison = self.report()
            poison["rows"] = [witness("49493273856", audio_gap=False, subtitle_gap=True)]
            poison["rows"][0]["nativeTvMedia3TrackEvidence"][0].update(bad)
            adapted = self.get(poison)
            self.assertEqual(len(adapted), 1)
            self.assertFalse(adapted[0]["nativeTvSubtitleUiObserverGap"], bad)


    def test_cross_provider_not_imported(self):
        data = self.report()
        data["rows"][0]["provider"] = "sadisflix"
        self.assertEqual(self.get(data), [])


if __name__ == "__main__":
    unittest.main()

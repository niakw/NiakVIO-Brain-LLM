import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from niakvio_brain_llm.advisor_experiments import (
    exhausted_advisor_profiles, experiment_fingerprint, next_advisor_experiment,
)
from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.niakvio_adapter import _provider_force_negative_memory, _provider_negative_memory, request_from_checkout
from niakvio_brain_llm.prompting import build_force_prompt_payload, compact_request
from niakvio_brain_llm.routing import route_request


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "publish_guidance_memory_retention", ROOT / "scripts" / "publish_niakvio_guidance.py"
)
assert SPEC and SPEC.loader
publish = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish)


class AdvisorMemoryRetentionTests(unittest.TestCase):
    def setUp(self):
        self.initial = RepairRequest(provider_id="demo", failure_class="route_proven_gap")
        self.strategy = "search_detail_player_terminal_traversal"
        self.base_fingerprint = experiment_fingerprint(next_advisor_experiment(self.initial, self.strategy))

    def memory_row(self, fingerprint, **changes):
        return {
            "providerId": "demo",
            "profile": "proven_route_terminal_traversal_v1",
            "llmAdvisorExperimentFingerprint": fingerprint,
            "consecutiveFailures": 1,
            "lastOutcome": "rejected",
            "lastReason": "terminal proof missing",
            "executionObserved": True,
            **changes,
        }

    def test_full_registry_prevents_repeating_early_or_late_failed_fingerprint(self):
        for position in (0, 70):
            with self.subTest(position=position), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "automation").mkdir()
                (root / "automation" / "provider-census-status.json").write_text(json.dumps({
                    "providers": [{"provider": "demo", "status": "ROUTE PROVEN"}],
                }))
                rows = [self.memory_row(f"{i + 100:064x}", lastReason=f"reason-{i}") for i in range(80)]
                rows[position] = self.memory_row(self.base_fingerprint, lastReason=f"reason-{position}")
                (root / "automation" / "brain-repair-memory.json").write_text(json.dumps({"entries": rows}))
                request = request_from_checkout(root, "demo")
                history = request.provider_context["advisor_experiment_history"]
                self.assertEqual(len(history), 80)
                experiment = next_advisor_experiment(request, self.strategy)
                self.assertNotEqual(experiment_fingerprint(experiment), self.base_fingerprint)
                observation = next(row for row in request.observations if row["source"] == "brain-repair-memory")
                self.assertEqual(observation["value"][0]["lastReason"], "reason-79")
                compact = compact_request(request, high_confidence=True, mutation_allowed=False)
                self.assertLessEqual(len(compact["provider_context"]["advisor_experiment_history"]), 6)
                self.assertEqual(compact["provider_context"]["advisor_experiment_history"][-1]["lastReason"], "reason-79")

    def test_cross_day_supplemental_memory_reaches_routing_before_qwen_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "automation").mkdir()
            (root / "automation" / "provider-census-status.json").write_text(json.dumps({
                "providers": [{"provider": "demo", "status": "ROUTE PROVEN"}],
            }))
            (root / "automation" / "brain-repair-memory.json").write_text(json.dumps({"entries": []}))
            cross_day = {
                "experimentMemory": {
                    "entries": [self.memory_row(f"{index:064x}") for index in (1, 2, 3)]
                }
            }
            request = request_from_checkout(root, "demo", supplemental_memory=[cross_day])
            request.advisor_only = True
            self.assertEqual(
                {row["llmAdvisorExperimentFingerprint"] for row in request.provider_context["advisor_experiment_history"]},
                {f"{index:064x}" for index in (1, 2, 3)},
            )
            decision = route_request(request)
            self.assertEqual(decision.mode, "llm_repair")
            self.assertTrue(decision.requires_llm)

    def test_supplemental_duplicate_cannot_erase_executed_negative(self):
        canonical = {"entries": [self.memory_row("a" * 64, lastReason="canonical")]}
        supplemental = {"experimentMemory": {"entries": [
            self.memory_row("a" * 64, executionObserved=False, lastReason="stale-copy")
        ]}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "automation").mkdir()
            (root / "automation" / "provider-census-status.json").write_text(json.dumps({
                "providers": [{"provider": "demo", "status": "ROUTE PROVEN"}],
            }))
            (root / "automation" / "brain-repair-memory.json").write_text(json.dumps(canonical))
            request = request_from_checkout(root, "demo", supplemental_memory=[supplemental])
            row = request.provider_context["advisor_experiment_history"][0]
            self.assertIs(row["executionObserved"], True)
            self.assertEqual(row["lastReason"], "canonical")

    def test_unexecuted_profile_does_not_block_runtime_or_publication(self):
        for changes in (
            {"executionObserved": False},
            {"executionObserved": False, "lastOutcome": "profile_unavailable"},
        ):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                rows = _provider_negative_memory({"entries": [self.memory_row(self.base_fingerprint, **changes)]}, "demo")
                request = RepairRequest(provider_id="demo", failure_class="route_proven_gap", provider_context={"advisor_experiment_history": rows})
                experiment = next_advisor_experiment(request, self.strategy)
                self.assertEqual(experiment_fingerprint(experiment), self.base_fingerprint)
                root = Path(tmp)
                (root / "automation").mkdir()
                (root / "automation" / "brain-repair-memory.json").write_text(json.dumps({"entries": [self.memory_row(self.base_fingerprint, **changes)]}))
                self.assertEqual(publish.load_blocked_fingerprints(root), {})

    def test_legacy_executed_failure_is_preserved_without_inventing_execution(self):
        row = self.memory_row(self.base_fingerprint)
        del row["executionObserved"]
        rows = _provider_negative_memory({"entries": [row]}, "demo")
        self.assertNotIn("executionObserved", rows[0])
        request = RepairRequest(provider_id="demo", failure_class="route_proven_gap", provider_context={"advisor_experiment_history": rows})
        self.assertNotEqual(experiment_fingerprint(next_advisor_experiment(request, self.strategy)), self.base_fingerprint)

    def test_unavailable_legacy_profile_is_not_executed_evidence(self):
        row = self.memory_row(self.base_fingerprint, lastOutcome="profile_unavailable")
        del row["executionObserved"]
        rows = _provider_negative_memory({"entries": [row]}, "demo")
        request = RepairRequest(provider_id="demo", failure_class="route_proven_gap", provider_context={"advisor_experiment_history": rows})
        self.assertEqual(experiment_fingerprint(next_advisor_experiment(request, self.strategy)), self.base_fingerprint)

    def test_runtime_generations_and_strong_stall_exhaust_executor_without_llm_fingerprint(self):
        rows = [
            {
                **self.memory_row("", profile=f"player_media_extractor_v1_g{generation}"),
                "experimentGeneration": generation,
                "experimentVariant": 4,
                "causalExerciseObserved": True,
                "networkExecutionDelta": {
                    "providerRequestDelta": 0,
                    "successfulProviderRequestDelta": 0,
                    "networkFailureDelta": 0,
                    "stageRankDelta": 0,
                    "stageAdvanced": False,
                    "newMethods": [],
                    "newStages": [],
                    "newResponseKinds": [],
                    "statusBucketDelta": {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "network": 0},
                    "parentDeepestStage": "player",
                    "candidateDeepestStage": "player",
                },
            }
            for generation in (2, 3, 4)
        ]
        projected = _provider_negative_memory({"entries": rows}, "demo")
        self.assertTrue(projected[0]["causalExerciseObserved"])
        self.assertEqual(projected[0]["networkExecutionDelta"]["providerRequestDelta"], 0)
        request = RepairRequest(
            provider_id="demo", failure_class="variant_coverage_gap",
            advisor_only=True, provider_context={"advisor_experiment_history": projected},
        )
        self.assertIn("player_media_extractor_v1", exhausted_advisor_profiles(request))

        search = _provider_negative_memory({"entries": [{
            **self.memory_row("b" * 64, profile="search_contract_inference_v1"),
            "causalExerciseObserved": True,
            "networkExecutionDelta": rows[0]["networkExecutionDelta"],
        }]}, "demo")
        search_request = RepairRequest(
            provider_id="demo", failure_class="variant_coverage_gap",
            advisor_only=True, provider_context={"advisor_experiment_history": search},
        )
        self.assertIn("search_contract_inference_v1", exhausted_advisor_profiles(search_request))

    def test_player_response_schema_survives_memory_and_prevents_false_strong_stall(self):
        row = {
            **self.memory_row("c" * 64, profile="search_contract_inference_v1"),
            "causalExerciseObserved": True,
            "networkExecutionSummary": {
                "providerRequestCount": 54,
                "successfulProviderRequestCount": 54,
                "networkFailureCount": 0,
                "methods": ["GET"],
                "stages": ["player"],
                "deepestStage": "player",
                "responseKinds": ["json"],
                "playerResponseFields": [
                    "results[].servers[].embed:string",
                    "https://secret.invalid/private:string",
                    "results[].token:string",
                ],
                "statusBuckets": {"2xx": 54, "3xx": 0, "4xx": 0, "5xx": 0, "network": 0},
            },
            "networkExecutionDelta": {
                "providerRequestDelta": 0,
                "successfulProviderRequestDelta": 0,
                "networkFailureDelta": 0,
                "stageRankDelta": 0,
                "stageAdvanced": False,
                "newMethods": [],
                "newStages": [],
                "newResponseKinds": [],
                "newPlayerResponseFields": [
                    "results[].servers[].embed:string",
                    "https://secret.invalid/private:string",
                    "results[].token:string",
                ],
                "statusBucketDelta": {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "network": 0},
                "parentDeepestStage": "player",
                "candidateDeepestStage": "player",
            },
        }
        projected = _provider_negative_memory({"entries": [row]}, "demo")
        self.assertEqual(
            projected[0]["networkExecutionSummary"]["playerResponseFields"],
            ["results[].servers[].embed:string"],
        )
        self.assertEqual(
            projected[0]["networkExecutionDelta"]["newPlayerResponseFields"],
            ["results[].servers[].embed:string"],
        )
        self.assertNotIn("secret.invalid", json.dumps(projected[0]))
        self.assertNotIn("token:string", json.dumps(projected[0]))
        request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            advisor_only=True,
            provider_context={"advisor_experiment_history": projected},
        )
        self.assertNotIn("search_contract_inference_v1", exhausted_advisor_profiles(request))
        compact = compact_request(request, high_confidence=True, mutation_allowed=False)
        self.assertIn(
            "results[].servers[].embed:string",
            json.dumps(compact["provider_context"]["advisor_experiment_history"]),
        )

    def test_real_corsflix_executed_reader_script_counters_survive_compaction(self):
        # Original Learning #49174017003: 9 tags with no src in scanned
        # reader documents, 0 JS fetches; aggregate player telemetry still
        # had 2 src-attribute resources elsewhere. HTTP 200 / a script
        # elsewhere is not evidence that the executed reader owns that JS.
        row = {
            **self.memory_row("d" * 64, profile="external_player_script_request_bootstrap_v1"),
            "lastOutcome": "executed_inconclusive",
            "lastReason": "external_script_src_unavailable_at_executed_reader_frontier",
            "causalExerciseObserved": False,
            "networkExecutionSummary": {
                "providerRequestCount": 54,
                "successfulProviderRequestCount": 53,
                "successfulPlayerResponseCount": 1,
                "playerScriptResourceCount": 2,
                "playerExternalScriptTagsSeenCount": 9,
                "playerExternalScriptSrcMissingCount": 9,
                "playerExternalScriptSrcSeenCount": 0,
                "playerExternalScriptCandidatesEmptyCount": 9,
                "playerExternalScriptFetchAttemptedCount": 0,
                "playerExternalScriptCodeAcceptedCount": 0,
                "rawBody": "NEVER_EXPOSE_PRIVATE_CONTENT",
                "playerCookie": "NEVER_EXPOSE_COOKIE",
            },
            "networkExecutionDelta": {
                "providerRequestDelta": 0,
                "successfulProviderRequestDelta": 2,
                "playerExternalScriptSrcMissingDelta": 9,
                "playerExternalScriptSrcSeenDelta": 0,
                "playerExternalScriptFetchAttemptedDelta": 0,
                "rawEndpoint": "NEVER_EXPOSE_URL",
            },
        }
        projected = _provider_negative_memory({"entries": [row]}, "demo")
        self.assertEqual(len(projected), 1)
        summary = projected[0]["networkExecutionSummary"]
        self.assertEqual(summary["readerScriptFrontier"], "selected-script-scan-no-src-no-fetch")
        self.assertEqual(
            summary["readerScriptResourceAttribution"],
            "aggregate-resources-not-proven-in-selected-reader",
        )
        self.assertEqual(summary["playerExternalScriptTagsSeenCount"], 9)
        self.assertEqual(summary["playerExternalScriptFetchAttemptedCount"], 0)
        self.assertEqual(projected[0]["networkExecutionDelta"]["playerExternalScriptSrcMissingDelta"], 9)
        request = RepairRequest(
            provider_id="demo",
            failure_class="media_extraction_gap",
            advisor_only=True,
            provider_context={"advisor_experiment_history": projected},
        )
        payload = compact_request(request, high_confidence=True, mutation_allowed=False)
        compact = payload["provider_context"]["advisor_experiment_history"][-1]
        self.assertEqual(
            compact["networkExecutionSummary"]["readerScriptFrontier"],
            "selected-script-scan-no-src-no-fetch",
        )
        self.assertEqual(compact["networkExecutionSummary"]["playerScriptResourceCount"], 2)
        text = json.dumps(payload)
        for sensitive in ("NEVER_EXPOSE_PRIVATE_CONTENT", "NEVER_EXPOSE_COOKIE", "NEVER_EXPOSE_URL"):
            self.assertNotIn(sensitive, text)
        self.assertEqual(projected[0]["causalExerciseObserved"], False)

        # A non-integer value, including bool, cannot invent a new frontier.
        malformed = {**row,
            "networkExecutionSummary": {
                **row["networkExecutionSummary"],
                "playerExternalScriptTagsSeenCount": "9",
                "playerExternalScriptSrcMissingCount": True,
                "playerExternalScriptSrcSeenCount": "0",
            },
        }
        invalid = _provider_negative_memory({"entries": [malformed]}, "demo")[0]
        self.assertNotIn("readerScriptFrontier", invalid["networkExecutionSummary"])
        self.assertNotIn("playerExternalScriptTagsSeenCount", invalid["networkExecutionSummary"])
        self.assertNotIn("playerExternalScriptSrcMissingCount", invalid["networkExecutionSummary"])

        # A real observed src/fetch cancels the no-src diagnosis while
        # preserving non-authoritative script data.
        fetched = {**row,
            "networkExecutionSummary": {
                **row["networkExecutionSummary"],
                "playerExternalScriptSrcSeenCount": 2,
                "playerExternalScriptFetchAttemptedCount": 1,
            },
        }
        admitted = _provider_negative_memory({"entries": [fetched]}, "demo")[0]
        self.assertNotIn("readerScriptFrontier", admitted["networkExecutionSummary"])
        self.assertEqual(admitted["networkExecutionSummary"]["playerExternalScriptFetchAttemptedCount"], 1)

    def test_batch_reservation_still_prevents_duplicate_candidate(self):
        row = self.memory_row(self.base_fingerprint, lastOutcome="candidate_reserved")
        del row["executionObserved"]
        request = RepairRequest(provider_id="demo", failure_class="route_proven_gap", provider_context={"advisor_experiment_history": [row]})
        self.assertNotEqual(experiment_fingerprint(next_advisor_experiment(request, self.strategy)), self.base_fingerprint)

    def test_force_registry_retains_all_exclusions_but_prompt_keeps_recent_three(self):
        from niakvio_brain_llm.planner import _force_memory_blocks_mutation, _force_stable_fingerprint
        mutation = {
            "scope": "provider_bloc", "operation": "upsert", "family": "resolve_player",
            "find": "function resolve(){return firstPlayer();}",
            "replace": "function resolve(){return secondPlayer();}",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "automation").mkdir()
            (root / "automation" / "provider-census-status.json").write_text(json.dumps({
                "providers": [{"provider": "demo", "status": "ROUTE PROVEN"}],
            }))
            (root / "automation" / "brain-llm-force-memory.json").write_text(json.dumps({
                "entries": [
                    {
                        "providerId": "demo",
                        "mutationFingerprint": _force_stable_fingerprint([mutation]) if index == 0 else f"{index:064x}",
                        "mutationContextFingerprint": f"{index + 100:064x}",
                        "consecutiveFailures": 1,
                        "lastOutcome": "rejected",
                        "lastReason": f"force-reason-{index}",
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                    }
                    for index in range(40)
                ],
            }))
            request = request_from_checkout(root, "demo")
            history = request.provider_context["advisor_experiment_history"]
            self.assertEqual(len(history), 40)
            observation = next(row for row in request.observations if row["source"] == "brain-force-sandbox-memory")
            self.assertEqual(len(observation["value"]), 40)
            self.assertEqual(observation["value"][-1]["lastReason"], "force-reason-0")
            self.assertTrue(_force_memory_blocks_mutation(request, mutation))
            prompt = build_force_prompt_payload(request)
            self.assertEqual(
                [row["lastReason"] for row in prompt["prior_force_sandbox_failures"]],
                ["force-reason-39", "force-reason-38", "force-reason-37"],
            )

    def test_force_ingestion_preserves_explicit_nonexecution(self):
        for changes in (
            {"executionObserved": False, "lastOutcome": "rejected"},
            {"lastOutcome": "profile_unavailable"},
            {"lastOutcome": "rejected"},
            {"executionObserved": True, "lastOutcome": "not_generated"},
        ):
            with self.subTest(changes=changes):
                rows = _provider_force_negative_memory({"entries": [{
                    "providerId": "demo", "consecutiveFailures": 1,
                    "mutationFingerprint": "a" * 64,
                    "mutationContextFingerprint": "b" * 64,
                    **changes,
                }]}, "demo")
                self.assertIs(rows[0]["executionObserved"], False)


if __name__ == "__main__":
    unittest.main()

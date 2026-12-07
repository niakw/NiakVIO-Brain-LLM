import unittest

from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.niakvio_adapter import _provider_force_negative_memory
from niakvio_brain_llm.live_evidence import non_improving_functions, verification_feedback
from niakvio_brain_llm.prompting import build_force_prompt_payload, compact_force_portfolio_reservations


class ForceExecutionFeedbackTests(unittest.TestCase):
    def test_failed_execution_keeps_measured_progress_for_the_next_model_call(self):
        coverage = {
            "streamsReturned": 0, "streamsPlayable": 0,
            "announcedPlayerCandidates": 47, "announcedVariantCandidates": 141,
            "exploredPlayerRequests": 8, "rawHeader": "must-not-retain",
        }
        rows = _provider_force_negative_memory({"entries": [{
            "providerId": "demo", "mutationFingerprint": "a" * 64,
            "mutationContextFingerprint": "b" * 64,
            "consecutiveFailures": 1, "lastOutcome": "rejected",
            "executionObserved": True, "materializedMutationObserved": True,
            "lastReason": "required_category_playable_proof:anime",
            "lastBaselineCoverage": coverage, "lastCandidateCoverage": coverage,
            "lastCoverageDelta": {"streamsPlayable": 0, "exploredPlayerRequests": 0},
        }]}, "demo")
        request = RepairRequest(
            provider_id="demo", failure_class="chain_terminal_gap",
            provider_context={"advisor_experiment_history": rows},
        )
        failure = build_force_prompt_payload(request)["prior_force_sandbox_failures"][0]
        self.assertEqual(failure["lastBaselineCoverage"]["announcedVariantCandidates"], 141)
        self.assertEqual(failure["lastCandidateCoverage"]["streamsPlayable"], 0)
        self.assertEqual(failure["lastCoverageDelta"]["exploredPlayerRequests"], 0)
        self.assertNotIn("must-not-retain", str(rows))

    def test_terminal_template_exposes_the_extractor_and_its_request_callees(self):
        source = (
            'function s(v){return String(v||"");}'
            'function decodeSource(row){return s(row.sourceUrl);}'
            'async function clockLinks(path){return fetch(path).then(r=>r.json());}'
            'function isDirect(url){return /m3u8/.test(url);}'
            'async function directPlayable(url){return fetch(url).then(r=>r.url);}'
            'async function resolveRows(rows){var out=[];for(var row of rows){'
            'var url=decodeSource(row);var links=await clockLinks(url);'
            'if(isDirect(links[0]))out.push(await directPlayable(links[0]));}return out;}'
        )
        request = RepairRequest(
            provider_id="demo", failure_class="chain_terminal_gap",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "preferredRuntimeMutationSource": source,
                "runtime_template_prior": {"reuseBeforeNovelBloc": True},
            },
        )
        units = build_force_prompt_payload(request)["new_bloc_target"]["editable_units"]
        joined = "\n".join(row["source"] for row in units)
        for name in ("resolveRows", "clockLinks", "directPlayable"):
            self.assertIn("function " + name + "(", joined)
        self.assertNotIn('function s(', joined)
            def test_compact_force_prompt_keeps_recent_reserved_hypotheses(self):
        # Construct the real raw prompt evidence and exercise the *same*
        # bounded compactor the 5600-character branch calls. This deterministic
        # fixture does not depend on unrelated source-window compression size.
        reserved = [{
            "mutationFingerprint": (f"{number:02x}" + "a"*62),
            "lastMutationSummary": [{
                "scope": "provider_bloc", "operation": "replace",
                "family": f"test-family-{number}", "path": "synthetic/demo.js",
            }],
        } for number in range(1, 5)]
        request = RepairRequest(
            provider_id="demo", failure_class="chain_terminal_gap",
            observations=[{
                "stage": "force_portfolio", "source": "brain-force-portfolio-reservation",
                "value": reserved,
            }],
        )
        payload = build_force_prompt_payload(request)
        before = payload["force_portfolio_reservations"]
        self.assertEqual(len(before), 4, before)
        self.assertEqual(
            [x["mutationFingerprint"] for x in before],
            [(f"{number:02x}" + "a"*62) for number in range(1, 5)],
        )
        compact = compact_force_portfolio_reservations(before)
        self.assertEqual(len(compact), 4, compact)
        self.assertEqual(
            [x["mutationFingerprintPrefix"] for x in compact],
            [(f"{number:02x}" + "a"*62)[:16] for number in range(1, 5)],
        )
        self.assertEqual(
            [x["reservedMechanisms"][0]["family"] for x in compact],
            [f"test-family-{number}" for number in range(1, 5)],
        )
        self.assertTrue(all(x["reservation_not_execution"] is True for x in compact))
        self.assertTrue(all("mutationFingerprint" not in x for x in compact))

        # Verify the prompt’s actual long-input branch calls the same helper:
        # otherwise a future inline [:1] regression would again hide hypotheses.
        import inspect
        source = inspect.getsource(build_force_prompt_payload)
        self.assertIn(
            'payload["force_portfolio_reservations"] = compact_force_portfolio_reservations(',
            source,
        )

erprint" not in x for x in compact))

    def test_decoded_repair_failure_rotates_only_without_real_fanout_progress(self):
        source = 'function classBlocks(html,cls){return String(html||"").slice(0,1);}'
        metric = {
            "streamsReturned": 0, "streamsPlayable": 0,
            "identityContradictions": 0, "fixtureCoverage": [],
            "variantCoverage": {
                "announcedPlayerCandidates": 16, "announcedVariantCandidates": 16,
                "exploredPlayerRequests": 1, "maxPlayableHeight": 0,
            },
        }
        previous = {
            "reason": "decoded_repair_no_new_fixture_control",
            "executionObserved": True, "materializedMutationObserved": True,
            "baseline": metric, "candidate": metric,
        }
        context = {
            "previous_verification": previous,
            "previous_executed_edits": [{"find": source}],
        }
        self.assertEqual(non_improving_functions(source, context), ["classBlocks"])
        feedback = verification_feedback(previous)
        self.assertEqual(feedback["baseline"]["variantCoverage"]["exploredPlayerRequests"], 1)
        self.assertEqual(feedback["candidate"]["variantCoverage"]["announcedPlayerCandidates"], 16)

        # A deeper crawl is evidence of progress, even if decoder proof remains zero.
        changed = {**metric, "variantCoverage": {**metric["variantCoverage"], "exploredPlayerRequests": 3}}
        progressed = {**context, "previous_verification": {**previous, "candidate": changed}}
        self.assertEqual(non_improving_functions(source, progressed), [])
        # Missing executable/materialized bytes must never blacklist a source.
        unexecuted = {**context, "previous_verification": {**previous, "executionObserved": False}}
        self.assertEqual(non_improving_functions(source, unexecuted), [])
        self.assertEqual(non_improving_functions(source, {
            **context, "previous_verification": {**previous, "reason": "decoded_repair_fixture_contract"},
        }), [])


if __name__ == "__main__":
    unittest.main()

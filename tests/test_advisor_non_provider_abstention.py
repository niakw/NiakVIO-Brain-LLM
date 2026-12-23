"""Real 67movies class: Qwen returned a non-provider advisor plan and the
Brain erroneously labeled its expected non-executable abstention as an upstream
model error, then retried generic profiles without consuming the diagnosis.

These are synthetic model outputs, NOT provider playback or repair authority.
"""
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from niakvio_brain_llm.backend import StaticBackend
from niakvio_brain_llm.contracts import RepairProposal, RepairRequest
from niakvio_brain_llm.planner import BrainPlanner
from niakvio_brain_llm.policy import build_mutation_policy


class AdvisorAbstainOrderTests(unittest.TestCase):
    def planner(self):
        return BrainPlanner(StaticBackend('{"abstain":true}'))

    def proposal(self, layer, *, mutation=False):
        return RepairProposal(
            provider_id="67movies", diagnosis="client/core origin unknown",
            strategy="discriminate_native_runtime_source_shape",
            confidence=0.73, target_layer=layer,
            experiment={"max_depth": 4, "role_order": ["player", "source"]},
            mutations=([{"scope": "provider_data", "operation": "set",
                         "path": "notes", "value": "forbidden"}] if mutation else []),
            abstain=False,
        )

    def request(self, advisor=True):
        return RepairRequest(
            provider_id="67movies", failure_class="media_extraction_gap",
            status="NO PROOF", advisor_only=advisor,
            allowed_mutations=["provider_data"],
        )

    def test_unknown_layer_model_is_preserved_as_diagnostic_abstention(self):
        req = self.request()
        prior = {"target_layer": "unknown", "confidence": 0.73}
        policy = build_mutation_policy(req, prior)
        self.assertTrue(policy["force_abstain"])
        self.assertFalse(policy["allow_mutations"])
        model = self.proposal("unknown")
        planner = self.planner()
        log = io.StringIO()
        with patch.object(planner, "_generate", return_value=(model, prior, policy)):
            with redirect_stdout(log):
                result = planner.plan(req)
        self.assertTrue(result.abstain)
        self.assertIn("causal layer is unknown", result.abstain_reason)
        self.assertEqual(result.mutations, [])
        self.assertEqual(result.experiment["max_depth"], 4)
        self.assertIn("FIELD_BRAIN_ADVISOR_NON_PROVIDER_ABSTENTION", log.getvalue())
        self.assertIn("model_executed=true mutation=false", log.getvalue())

    def test_provider_layer_policy_violation_still_raises(self):
        # The reorder must NEVER authorize a provider-layer plan which the
        # policy explicitly forbids for lack of current source/patch proof.
        req = self.request(advisor=False)
        prior = {"target_layer": "provider", "confidence": 0.73}
        policy = {
            "allow_mutations": False, "allowed_scopes": [],
            "force_abstain": True, "reason": "missing current evidence",
        }
        planner = self.planner()
        model = self.proposal("provider")
        with patch.object(planner, "_generate", return_value=(model, prior, policy)):
            with self.assertRaisesRegex(ValueError, "must abstain"):
                planner.plan(req)

    def test_non_provider_mutation_still_rejected_before_abstention(self):
        req = self.request()
        prior = {"target_layer": "unknown", "confidence": 0.73}
        policy = build_mutation_policy(req, prior)
        planner = self.planner()
        model = self.proposal("unknown", mutation=True)
        with patch.object(planner, "_generate", return_value=(model, prior, policy)):
            with self.assertRaisesRegex(ValueError, "evidence policy forbids mutation"):
                planner.plan(req)

    def test_provider_identity_and_high_confidence_layer_unchanged(self):
        req = self.request()
        prior = {"target_layer": "client", "confidence": 0.95,
                 "strategy_prior": "fixed_client_route"}
        policy = {"allow_mutations": False, "allowed_scopes": [],
                  "force_abstain": True, "reason": "client-owned"}
        planner = self.planner()
        model = self.proposal("unknown")
        with patch.object(planner, "_generate", return_value=(model, prior, policy)):
            with self.assertRaisesRegex(ValueError, "conflicts with high-confidence prior"):
                planner.plan(req)


if __name__ == "__main__":
    unittest.main()

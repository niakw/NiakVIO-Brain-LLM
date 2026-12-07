#!/usr/bin/env python3
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
workflow=(ROOT/".github/workflows/niakvio-private-guidance.yml").read_text(encoding="utf-8")

for required in (
    "same_incomplete_cycle=false",
    "continuation_brain",
    "continuation_source",
    "continuation_complete",
    "FIELD_NIAKVIO_GUIDANCE_CONTINUATION_PIN allowed=true",
    'if [ "$same_incomplete_cycle" = "true" ]',
    "reason=brain_main_advanced",
    "newer_brain_already_published",
):
    assert required in workflow, required

assert '&& [ "$continuation_complete" != "true" ]' in workflow
# Trigger and model code have different authorities: the event selects
# providers, but the verified NiakVIO gitlink selects executable Brain code.
pin_step=workflow.index("- name: Enforce exact validated Brain SHA from NiakVIO source")
cohort_step=workflow.index("- name: Resolve exact requested Repair cohort")
assert workflow.index("- name: Checkout exact NiakVIO source") < pin_step < cohort_step
for required in (
    'niakvio/automation/brain-pinned-source.json',
    'value.get("repository") != "niakw/NiakVIO-Brain-LLM"',
    'value.get("brainCiConclusion") != "success"',
    'value.get("brainSecurityConclusion") != "success"',
    'git -C brain checkout --detach "$pinned"',
    'test "$(git -C brain rev-parse HEAD)" = "$pinned"',
    'FIELD_NIAKVIO_GUIDANCE_BRAIN_PIN_MISMATCH',
    'FIELD_NIAKVIO_GUIDANCE_VALIDATED_BRAIN_PIN',
    '"$RUNNER_TEMP/niakvio-guidance-event.json"',
    'Path(os.environ["RUNNER_TEMP"])/"niakvio-guidance-event.json"',
):
    assert required in workflow,required
assert workflow.index('cp brain/.github/triggers/niakvio-guidance.json') < workflow.index('git -C brain checkout --detach "$pinned"')
assert workflow.index('git -C brain checkout --detach "$pinned"') < workflow.index('from niakvio_brain_llm.provider_context import (')
assert 'trigger=Path("brain/.github/triggers/niakvio-guidance.json")' not in workflow
print("NiakVIO guidance continuation and validated Brain pin contract passed")

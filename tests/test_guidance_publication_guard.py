from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


merge = load_module(
    "merge_niakvio_guidance_page",
    "scripts/merge_niakvio_guidance_page.py",
)


def advisor(source: str, brain: str, rows: list[dict]) -> dict:
    return {
        "schemaVersion": 2,
        "sourceNiakvioSha": source,
        "brainLlmSha": brain,
        "publicationAuthority": False,
        "directMutationAuthority": False,
        "proofAuthority": False,
        "rawMutationContentRetained": False,
        "privateContentRetained": False,
        "providerCount": len({row["providerId"] for row in rows}),
        "rows": rows,
    }


source = "a" * 40
brain = "b" * 40
previous = advisor(
    source,
    brain,
    [
        {
            "providerId": "a",
            "profile": "old-a",
            "experimentFingerprint": "1" * 64,
            "confidence": 0.9,
        },
        {
            "providerId": "b",
            "profile": "keep-b",
            "experimentFingerprint": "2" * 64,
            "confidence": 0.9,
        },
    ],
)
candidate = advisor(
    source,
    brain,
    [
        {
            "providerId": "a",
            "profile": "new-a",
            "experimentFingerprint": "3" * 64,
            "confidence": 0.95,
        }
    ],
)
selected = merge.merge(previous, candidate, {"a"}, kind="advisor")
assert {row["profile"] for row in selected["rows"]} == {"new-a", "keep-b"}
assert selected["providerCount"] == 2

new_brain = advisor(
    source,
    "c" * 40,
    [
        {
            "providerId": "a",
            "profile": "new-brain-a",
            "experimentFingerprint": "4" * 64,
            "confidence": 0.96,
        }
    ],
)
selected = merge.merge(previous, new_brain, {"a"}, kind="advisor")
assert [row["profile"] for row in selected["rows"]] == ["new-brain-a"]

workflow = (
    ROOT / ".github/workflows/niakvio-private-guidance.yml"
).read_text(encoding="utf-8")

for marker in (
    "select_niakvio_guidance_page.py",
    "merge_niakvio_guidance_page.py",
    "niakvio-guidance-state.json",
    "niakvio-guidance-page.txt",
    "Continue remaining guidance page",
    "steps.page.outputs.complete",
    "steps.source.outputs.sha",
    "steps.cohort.outputs.csv",
    "actions: write",
    "FIELD_NIAKVIO_GUIDANCE_STALE_PUBLISH",
    "newer_brain_already_published",
    "brain_main_advanced",
    "steps.publish.outputs.published == 'true'",
):
    assert marker in workflow, marker

# Publication is now page-aware. The old whole-payload coverage guard must not
# be the authority for a paged run, otherwise page 2 could be rejected merely
# because it does not repeat page 1.
assert "select_guidance_publication.py" not in workflow
assert "FIELD_NIAKVIO_GUIDANCE_PUBLICATION" not in workflow

# The public branch is deliberately tiny and complete-state aware.
assert "guidance/niakvio-guidance.json" in workflow
assert "guidance/niakvio-force-mutations.json" in workflow
assert "guidance/niakvio-guidance-state.json" in workflow
assert "guidance/niakvio-force-diagnostics.json" in workflow
assert "files=5" in workflow

# A late old Brain run must not clobber a newer published cycle merely because
# force-with-lease was refreshed just before the push.
assert 'merge-base --is-ancestor "$candidate_brain" "$published_brain"' in workflow
assert 'echo "published=false" >> "$GITHUB_OUTPUT"' in workflow
assert 'echo "published=true" >> "$GITHUB_OUTPUT"' in workflow

# Publication also fails closed when Brain/main advances while a long Qwen page is running.
assert '+refs/heads/main:refs/remotes/origin/main' in workflow
assert 'merge-base --is-ancestor "$candidate_brain" "$current_main"' in workflow
assert 'reason=brain_main_advanced' in workflow

# Source authority comes from the exact validated NiakVIO pin, even when
# Brain/main contains newer workflow files. A newer published branch still
# overrides an older candidate, and the checkout must match the validated SHA.
for required in (
    "id: validated_brain_pin",
    'echo "sha=$pinned" >> "$GITHUB_OUTPUT"',
    'validated_pin="${{ steps.validated_brain_pin.outputs.sha }}"',
    'test "$candidate_brain" = "$validated_pin"',
    'test "$(git -C brain rev-parse HEAD)" = "$validated_pin"',
    'elif [ "$candidate_brain" = "$validated_pin" ]; then',
    "FIELD_NIAKVIO_GUIDANCE_VALIDATED_PIN_PUBLISH allowed=true",
    "reason=newer_brain_already_published",
):
    assert required in workflow,required
assert workflow.index('FIELD_NIAKVIO_GUIDANCE_VALIDATED_PIN_PUBLISH') < workflow.index('reason=newer_brain_already_published')
print("paged guidance publication guard contract passed")

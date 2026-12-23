#!/usr/bin/env python3
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from niakvio_brain_llm.advisor_experiments import experiment_fingerprint, failed_advisor_fingerprints
from niakvio_brain_llm.backend import HostedResponsesBackend, LocalOpenAICompatibleBackend
from niakvio_brain_llm.batch import batch_summary, load_census, select_batch_targets
from niakvio_brain_llm.document_memory import DocumentStore
from niakvio_brain_llm.niakvio_adapter import request_from_checkout
from niakvio_brain_llm.orchestrator import BrainOrchestrator
from niakvio_brain_llm.planner import BrainPlanner
from niakvio_brain_llm.strict_counts import trusted_count
from niakvio_brain_llm.prompting import repeated_live_binding_rejection
from niakvio_brain_llm.retrieval import ExperienceStore
from niakvio_brain_llm.repair_family import repair_family_descriptor, select_family_wave
from niakvio_brain_llm.routing import REPLAYABLE_FAMILY_MECHANISMS

def force_output_token_caps(scope: str, cpu_local_single: bool = False) -> tuple[int, int]:
    """Bounded synthesis output with evidence-backed provider Bloc headroom.

    Live three-family Qwen2.5-Coder-7B guidance showed provider_bloc replies
    reaching the 320-token ceiling and being rejected as truncated before the
    exact-byte compiler could inspect them. Normal provider_bloc synthesis gets
    512 tokens; recovery stays tighter at 256. The isolated single-provider CPU
    proof path retains its explicit 1024/1408 headroom. Constrained schema,
    current-byte validation and external playback/identity gates remain mandatory.
    """
    scope_token_cap = {
        "provider_data": 192,
        "provider_patch": 640,
        "provider_js": 640,
        "provider_bloc": 512,
    }.get(scope, 320)
    recovery_token_cap = {
        "provider_data": 256,
        "provider_patch": 768,
        "provider_js": 768,
        "provider_bloc": 256,
    }.get(scope, 384)
    if cpu_local_single and scope == "provider_bloc":
        return 1024, 1408
    return scope_token_cap, recovery_token_cap


def force_feedback_temperature(request) -> float:
    """Diversify only AFTER an actual validated model edit is rejected.

    A deterministic Qwen retry after a no-op often returned the same unchanged
    function repeatedly. Keep the first synthesis at temperature zero and
    preserve all deterministic post-generation syntax/current-byte gates.
    """
    for observation in request.observations or []:
        if not isinstance(observation, dict):
            continue
        if str(observation.get("stage") or "") != "force_validation_feedback":
            continue
        reason = str(observation.get("reason") or "").strip().casefold()
        if reason in {"no_op", "causally_empty_deletion", "helper_collision", "function_identity_changed"} or (
                reason == "removed_live_binding" and observation.get("rotate_unit") is True):
            return 0.2
    return 0.0


def force_rejected_unit_hashes(observations) -> list[str]:
    """Return bounded exact-source hashes that must stay rotated across a FORCE portfolio."""
    values = []
    seen = set()
    for row in observations or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("stage") or "") != "force_validation_feedback":
            continue
        if row.get("rotate_unit") is not True:
            continue
        reason = str(row.get("reason") or "").strip().casefold()
        if reason not in {"no_op", "causally_empty_deletion", "removed_live_binding"}:
            continue
        value = str(row.get("rejected_unit_sha256") or "").strip().casefold()
        if not re.fullmatch(r"[0-9a-f]{64}", value) or value in seen:
            continue
        seen.add(value)
        values.append(value)
    return values[-4:]



def force_rejected_error_hashes(error: Exception | None) -> list[str]:
    """Retain exact-source negative identities from a failed correction chain.

    Provider source and model replacement bytes never leave the local sandbox.
    Only bounded validated SHA-256 unit identities cross portfolio boundaries.
    """
    if error is None:
        return []
    previous = getattr(error, "rejected_unit_sha256s", ())
    if not isinstance(previous, (list, tuple, set)):
        previous = ()
    candidates = [*previous, getattr(error, "rejected_unit_sha256", "")]
    hashes: list[str] = []
    for raw in candidates:
        value = str(raw or "").strip().casefold()
        if re.fullmatch(r"[0-9a-f]{64}", value) and value not in hashes:
            hashes.append(value)
    return hashes[-4:]


def force_portfolio_rejected_feedback(hashes) -> list[dict]:
    """Carry only source fingerprints, never rejected provider bytes, to later hypotheses."""
    rows = []
    seen = set()
    for raw in hashes or []:
        value = str(raw or "").strip().casefold()
        if not re.fullmatch(r"[0-9a-f]{64}", value) or value in seen:
            continue
        seen.add(value)
        rows.append({
            "stage": "force_validation_feedback",
            "source": "brain-force-portfolio-rejected-unit",
            "reason": "no_op",
            "rejected_unit_sha256": value,
            "rotate_unit": True,
            "instruction": (
                "this exact current-source unit already produced a rejected same-run edit; "
                "prefer another causal unit or scope. If no fresh unit remains in a later "
                "portfolio hypothesis, the same unit may be reopened only for a materially "
                "different mechanism/edit; never repeat the rejected candidate"
            ),
        })
    return rows[-4:]


def _reserve_advisor_experiment(request, outcome) -> bool:
    proposal = outcome.proposal
    if proposal is None or not isinstance(proposal.experiment, dict) or not proposal.experiment:
        return False
    try:
        fp = experiment_fingerprint(proposal.experiment)
    except Exception:
        return False
    context = copy.deepcopy(request.provider_context or {})
    history = [
        copy.deepcopy(value)
        for value in context.get("advisor_experiment_history") or []
        if isinstance(value, dict)
    ]
    if fp in failed_advisor_fingerprints(request):
        return False
    history.append({
        "llmAdvisorExperimentFingerprint": fp,
        "consecutiveFailures": 1,
        "failures": 1,
        "successes": 0,
        "lastOutcome": "candidate_reserved",
        "lastReason": "reserve distinct hypothesis inside current advisor batch",
        "failureClass": request.failure_class,
    })
    # The prompt clips its display; selection must keep the entire bounded
    # provider ledger, including failures older than this batch.
    context["advisor_experiment_history"] = history
    request.provider_context = context
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--niakvio-root", required=True)
    parser.add_argument("--experience", required=True)
    parser.add_argument("--extra-experience", action="append", default=[])
    parser.add_argument(
        "--advisor-memory",
        type=Path,
        action="append",
        default=[],
        help="Additional sanitized NiakVIO negative Learning/Repair memory visible to advisor routing.",
    )
    parser.add_argument("--documents", required=True)
    parser.add_argument("--extra-documents", action="append", default=[])
    parser.add_argument("--mode", choices=("repair", "diagnostic", "brain"), default="repair")
    parser.add_argument("--provider", action="append", default=[])
    parser.add_argument("--allow-disabled-explicit", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--max-hypotheses",
        type=int,
        default=3,
        help="Bounded hypotheses per provider. In Force mode these form an ordered same-run sandbox portfolio.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=int(os.environ.get("NIAKVIO_LLM_WORKERS", "2")),
        help="Bounded provider planning concurrency; output order remains deterministic.",
    )
    parser.add_argument("--output", required=True)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--live-evidence", type=Path, help="Exact-current-SHA provider execution context")
    parser.add_argument("--max-tokens", type=int, default=768)
    parser.add_argument("--timeout-seconds", type=int, default=90)
    parser.add_argument(
        "--force-provider-budget-seconds",
        type=int,
        default=int(os.environ.get("NIAKVIO_FORCE_PROVIDER_BUDGET_SECONDS", "300")),
        help="Maximum wall-clock budget per provider across all Force scopes and retries.",
    )
    parser.add_argument(
        "--advisor-only",
        action="store_true",
        help="Ask the LLM only for sanitized strategy/experiment guidance; deterministic NiakVIO owns mutations and proof.",
    )
    parser.add_argument(
        "--advisor-family-wave",
        action="store_true",
        help="In advisor-only batches, select one representative per repair family before LLM calls; deferred siblings keep deterministic/cached guidance and still require independent validation.",
    )
    parser.add_argument(
        "--stop-after-first-mutation",
        action="store_true",
        help="In sequential Force mode, publish the first executable mutation immediately instead of waiting for later providers.",
    )
    parser.add_argument("--backend", choices=("local", "hosted"), default="local")
    parser.add_argument(
        "--endpoint",
        default=os.environ.get("NIAKVIO_LLM_ENDPOINT", "http://127.0.0.1:8080"),
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Model override; otherwise use the selected backend's environment setting and default.",
    )
    args = parser.parse_args()
    advisor_memory_payloads = []
    for path in args.advisor_memory:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError(f"advisor memory must be a JSON object: {path}")
        advisor_memory_payloads.append(value)
    live_evidence = json.loads(args.live_evidence.read_text()) if args.live_evidence else None
    if live_evidence is not None:
        import subprocess
        actual_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.niakvio_root, text=True).strip()
        if not isinstance(live_evidence, dict) or live_evidence.get("sourceSha") != actual_sha:
            raise ValueError("live evidence does not match current source SHA")

    census = load_census(args.niakvio_root)
    selected = select_batch_targets(
        census,
        mode=args.mode,
        providers=set(args.provider) or None,
        allow_disabled_explicit=bool(args.allow_disabled_explicit),
    )
    if args.limit > 0:
        selected = selected[: args.limit]

    def make_backend(timeout_seconds: int, max_tokens: int, *, temperature: float = 0.0, prefill_prompt: bool = False):
        if args.backend == "hosted":
            # Forward the environment-only credential without embedding a
            # key-looking assignment in published source or logs.
            return HostedResponsesBackend.from_environment(
                model=args.model,
                timeout_seconds=timeout_seconds,
                # Responses counts reasoning tokens in the same output budget.
                # The per-scope Qwen text caps must not shrink the explicitly
                # requested hosted budget.
                max_tokens=max(128, min(int(args.max_tokens), 8192)),
            )
        return LocalOpenAICompatibleBackend(
            base_url=args.endpoint,
            model=args.model or os.environ.get("NIAKVIO_LLM_MODEL") or "niakvio-local",
            timeout_seconds=timeout_seconds,
            temperature=temperature,
            max_tokens=max_tokens,
            prefill_prompt=prefill_prompt,
        )

    backend = make_backend(
        timeout_seconds=max(30, min(int(args.timeout_seconds), 240)),
        max_tokens=max(128, min(int(args.max_tokens), 2048)),
        prefill_prompt=(args.mode == "repair" and not args.advisor_only),
    )
    base_store = ExperienceStore.from_jsonl_many(
        [args.experience, *args.extra_experience]
    )
    family_memory_path = Path(args.niakvio_root) / "automation" / "brain-llm-force-memory.json"
    family_experiences: list[dict] = []
    try:
        family_memory = json.loads(family_memory_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        family_memory = {}
    if isinstance(family_memory, dict):
        for raw in family_memory.get("validatedFamilies") or []:
            if not isinstance(raw, dict) or int(raw.get("successCount") or 0) <= 0:
                continue
            repair_family = raw.get("repairFamily") if isinstance(raw.get("repairFamily"), dict) else {}
            family_key = str(repair_family.get("key") or "").strip().casefold()
            mechanism = str(raw.get("mechanismFamily") or "").strip().casefold()
            if not re.fullmatch(r"[0-9a-f]{64}", family_key) or not mechanism:
                continue
            family_experiences.append({
                "experience_id": f"validated-family:{family_key}:{mechanism}",
                "failure_class": str(repair_family.get("failure") or ""),
                "strategy": mechanism,
                "mechanismFamily": mechanism,
                "repair_family": repair_family,
                "result": "validated",
                "providers": [str(x) for x in (raw.get("providers") or [])[:96]],
                "successCount": int(raw.get("successCount") or 0),
                "failureCount": int(raw.get("failureCount") or 0),
                "memoryRole": "sandbox-validated-repair-family",
            })
    store = ExperienceStore([*base_store.rows, *family_experiences])

    selected_before_family_wave = list(selected)
    family_wave_deferred: list[dict] = []
    request_cache: dict[str, object] = {}
    family_wave_enabled = (
        len(selected) > 1
        and (
            (args.mode == "repair" and not args.advisor_only)
            or (
                args.advisor_only
                and args.advisor_family_wave
                and args.mode in {"repair", "brain"}
            )
        )
    )
    if family_wave_enabled:
        wave_rows: list[dict] = []
        validated_family_keys = {
            str((row.get("repair_family") or {}).get("key") or "").strip().casefold()
            for row in family_experiences
            if (
                isinstance(row.get("repair_family"), dict)
                and str(row.get("mechanismFamily") or "").strip().casefold().replace("_", "-")
                in REPLAYABLE_FAMILY_MECHANISMS
            )
        }
        provider_failure_burden: dict[str, int] = {}
        if isinstance(family_memory, dict):
            for raw in family_memory.get("entries") or []:
                if not isinstance(raw, dict):
                    continue
                provider_id = str(raw.get("providerId") or "").strip().casefold()
                if not provider_id:
                    continue
                provider_failure_burden[provider_id] = (
                    provider_failure_burden.get(provider_id, 0)
                    + trusted_count(raw.get("consecutiveFailures"))
                )
        for census_row in selected:
            provider_id = str(census_row.get("provider") or "").strip()
            request = request_from_checkout(
                args.niakvio_root,
                provider_id,
                supplemental_memory=advisor_memory_payloads,
            )
            request_cache[provider_id] = request
            wave_rows.append({
                **dict(census_row),
                "repair_family": repair_family_descriptor(request),
            })
        selected, family_wave_deferred = select_family_wave(
            wave_rows,
            validated_family_keys=validated_family_keys,
            provider_failure_burden=provider_failure_burden,
            ensure_topology_coverage=True,
        )
        print(
            "FIELD_BRAIN_REPAIR_FAMILY_WAVE "
            f"input={len(selected_before_family_wave)} selected={len(selected)} "
            f"deferred={len(family_wave_deferred)} validated_families={len(validated_family_keys)}",
            flush=True,
        )
    documents = DocumentStore.from_jsonl_many([args.documents, *args.extra_documents])
    planner = BrainPlanner(backend, store, documents)
    orchestrator = BrainOrchestrator(planner, store)

    def _row(position: int, hypothesis_index: int, provider: str, request, outcome) -> dict:
        family = repair_family_descriptor(request)
        row = {
            "position": position,
            "hypothesis_index": hypothesis_index,
            "provider": provider,
            "status": request.status,
            "failure_class": request.failure_class,
            "repair_family": family,
            "ok": True,
            "routing": outcome.routing.to_dict(),
            "proposal": outcome.proposal.to_dict() if outcome.proposal else None,
        }
        rejected = force_rejected_unit_hashes(request.observations)
        if rejected:
            row["_force_rejected_unit_sha256s"] = rejected
        return row

    def _reserve_force_portfolio_candidate(request, row: dict) -> str:
        proposal = row.get("proposal") if isinstance(row, dict) else None
        mutations = proposal.get("mutations") if isinstance(proposal, dict) else None
        if not isinstance(mutations, list) or not mutations:
            return ""
        payload = [dict(value) for value in mutations if isinstance(value, dict)]
        if not payload:
            return ""
        raw = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
        mutation_fp = hashlib.sha256(raw).hexdigest()
        summary = [
            {
                "scope": str(value.get("scope") or "")[:40],
                "operation": str(value.get("operation") or "")[:40],
                **({"family": str(value.get("family") or "")[:80]} if value.get("family") else {}),
                **({"path": str(value.get("path") or "")[:160]} if value.get("path") else {}),
            }
            for value in payload[:4]
        ]
        observations = [
            copy.deepcopy(value)
            for value in (request.observations or [])
            if isinstance(value, dict)
        ]
        reservation = next(
            (
                value for value in observations
                if str(value.get("source") or "") == "brain-force-portfolio-reservation"
                and isinstance(value.get("value"), list)
            ),
            None,
        )
        if reservation is None:
            reservation = {
                "source": "brain-force-portfolio-reservation",
                "value": [],
            }
            observations.append(reservation)
        reservation["value"].append({
            "mutationFingerprint": mutation_fp,
            "lastMutationSummary": summary,
            "portfolioReserved": True,
        })
        reservation["value"] = reservation["value"][-4:]
        request.observations = observations
        return mutation_fp


    def _retryable_force_error(exc: Exception) -> bool:
        return (
            isinstance(exc, TimeoutError)
            or "timed out" in str(exc).casefold()
            or "unterminated string" in str(exc).casefold()
            or "completion truncated by max_tokens" in str(exc).casefold()
            or "jsondecodeerror" in type(exc).__name__.casefold()
        )

    def _retryable_advisor_error(exc: Exception) -> bool:
        message = str(exc).casefold()
        return (
            "jsondecodeerror" in type(exc).__name__.casefold()
            or "completion truncated by max_tokens" in message
            or "unterminated string" in message
            or "expecting property name enclosed in double quotes" in message
        )

    def _force_rejection_reason(exc: Exception) -> str:
        message = str(exc).casefold()
        for needle, code in (
            ("reserved earlier in portfolio", "portfolio_reserved"),
            ("blocked by executed negative memory", "executed_negative_memory"),
            ("missing or oversized", "missing_or_oversized"),
            ("placeholder or synthetic", "placeholder_or_synthetic"),
            ("synthetic or non-provider network endpoint", "placeholder_or_synthetic"),
            ("exactly once", "non_unique_anchor"),
            ("no-op", "no_op"),
            ("repeats current body without a repair", "no_op"),
            ("truncated source fragment", "truncated_fragment"),
            ("function anchor is structurally incomplete", "truncated_fragment"),
            ("illegal_continue_outside_loop", "illegal_continue_outside_loop"),
            ("illegal_break_outside_loop", "illegal_break_outside_loop"),
            ("javascript syntax validation failed", "syntax_error"),
            ("python syntax validation failed", "syntax_error"),
            ("duplicated javascript control tokens", "duplicated_tokens"),
            ("may not absorb a neighboring helper", "neighbor_absorption"),
            ("helper name collides with current runtime", "helper_collision"),
            ("selected function declaration/signature changed", "function_identity_changed"),
            ("removes live binding still referenced nearby", "removed_live_binding"),
            ("pure deletion of existing logic", "causally_empty_deletion"),
            ("helper function declaration", "helper_declaration_removed"),
            ("forbidden runtime capability", "forbidden_capability"),
            ("remains ambiguous after causal-focus resolution", "ambiguous_window_occurrence"),
            ("remains ambiguous across causal source windows", "ambiguous_window_occurrence"),
            ("does not occur in any current causal source window", "window_mismatch"),
            ("does not occur in selected source window", "window_mismatch"),
            ("unit_id is not valid for current source", "invalid_current_unit_id"),
            ("unit_id must come from editable_units", "invalid_current_unit_id"),
            ("outside request scope", "wrong_scope"),
            ("exact source is unavailable", "missing_source"),
        ):
            if needle in message:
                return code
        return type(exc).__name__.casefold()

    def _force_scope_order(request) -> list[str]:
        from niakvio_brain_llm.force_scope_order import select_force_scopes
        return select_force_scopes(request)

    def _run_force_scope(
        position: int,
        provider: str,
        base_request,
        scope: str,
        force_deadline: float,
    ):
        scoped_request = copy.deepcopy(base_request)
        scoped_request.advisor_only = False
        scoped_request.allowed_mutations = [scope]
        portfolio_reserved = any(
            isinstance(observation, dict)
            and str(observation.get("source") or "") == "brain-force-portfolio-reservation"
            and bool(observation.get("value"))
            for observation in (base_request.observations or [])
        )

        cpu_long_call = os.environ.get("NIAKVIO_FORCE_CPU_LONG_CALL") == "1"
        cpu_output_budget = (
            os.environ.get("NIAKVIO_FORCE_CPU_OUTPUT_BUDGET") == "1"
            and cpu_long_call and args.backend == "local"
            and len(args.provider) == 1 and int(args.max_hypotheses) == 1
            and not portfolio_reserved
        )
        scope_token_cap, recovery_token_cap = force_output_token_caps(
            scope, cpu_local_single=cpu_output_budget
        )
        primary_tokens = max(128, min(int(args.max_tokens), scope_token_cap))
        retry_tokens = max(128, min(int(args.max_tokens), recovery_token_cap))
        speculative_portfolio_slot = portfolio_reserved
        if cpu_output_budget and scope == "provider_bloc":
            print(
                "FIELD_BRAIN_FORCE_OUTPUT_BUDGET "
                f"provider={provider} scope={scope} tokens={primary_tokens} "
                f"recovery_tokens={retry_tokens}",
                flush=True,
            )
        validation_timeout = max(
            45 if speculative_portfolio_slot else 60,
            min(
                int(args.timeout_seconds),
                (60 if speculative_portfolio_slot else 150)
                if scope == "provider_bloc"
                else (60 if speculative_portfolio_slot else 90),
            ),
        )
        primary_timeout = max(
            45,
            min(
                int(args.timeout_seconds),
                60
                if speculative_portfolio_slot
                else (300 if scope == "provider_bloc" else 180),
            ),
        )
        # A single CPU-Qwen proof may need longer than 180 s even with exact
        # source-backed prompt compaction. Explicit local-only opt-in; normal
        # multi-provider FORCE and speculative portfolio budgets are unchanged.
        if cpu_long_call and not speculative_portfolio_slot:
            primary_timeout = max(primary_timeout, min(300, int(args.timeout_seconds)))
        transport_timeout = max(
            45 if speculative_portfolio_slot else 90,
            min(
                int(args.timeout_seconds),
                60 if speculative_portfolio_slot else 180,
            ),
        )
        max_validation_corrections = (
            0
            if speculative_portfolio_slot
            else (3 if scope == "provider_bloc" else 1)
        )

        def _remaining_timeout(desired: int) -> int:
            remaining = force_deadline - time.monotonic()
            if remaining < 5:
                raise TimeoutError("force provider budget exhausted")
            return max(5, min(int(desired), int(remaining)))

        def _run_once(request, *, timeout_seconds: int, max_tokens: int):
            bounded_timeout = _remaining_timeout(timeout_seconds)
            retry_backend = make_backend(
                timeout_seconds=bounded_timeout,
                max_tokens=max_tokens,
                temperature=force_feedback_temperature(request),
                prefill_prompt=False,
            )
            return BrainOrchestrator(
                BrainPlanner(retry_backend, store, documents),
                store,
            ).run(request, compact_force=True)

        def _run_retry(request, *, timeout_seconds: int):
            return _run_once(
                request,
                timeout_seconds=timeout_seconds,
                max_tokens=retry_tokens,
            )

        def _validation_feedback(request, exc: ValueError, correction_index: int):
            reason = _force_rejection_reason(exc)
            retry_request = copy.deepcopy(request)
            instructions = {
                "portfolio_reserved": (
                    "this candidate is already reserved in this same-run portfolio but has "
                    "not necessarily executed. Select a distinct current-byte mechanism or "
                    "abstain; a changed diagnosis or confidence is not a new edit"
                ),
                "executed_negative_memory": (
                    "this exact candidate was executed and rejected in a prior sandbox; "
                    "use bounded negative evidence to choose a materially different "
                    "current-byte mechanism or abstain. Do not claim a new execution"
                ),
                "syntax_error": (
                    "previous edit broke syntax; change only one complete expression "
                    "or statement copied from the selected window, preserve surrounding "
                    "quotes/braces/parentheses and never emit a partial function declaration"
                ),
                "function_identity_changed": (
                    "previous edit returned a different function wrapper than the exact selected "
                    "function_unit. Keep the SAME unit_id and return ONLY the new statements inside "
                    "that selected function's braces. Do not output function/async function, do not "
                    "rename the function or parameters, and do not transplant a sibling helper. "
                    "Historical implementation hints are intentionally suppressed on this correction"
                ),
                "illegal_continue_outside_loop": (
                    "previous edit introduced continue outside a surrounding for/while "
                    "loop. The selected exact block is NOT a loop body; never add "
                    "break/continue to this unit. Modify a bounded expression or "
                    "return a valid value from its existing function, otherwise abstain"
                ),
                "illegal_break_outside_loop": (
                    "previous edit introduced break outside a surrounding loop or "
                    "switch. Never add break/continue to this selected block unless "
                    "its exact current source already proves an enclosing construct; "
                    "propose an expression edit or abstain"
                ),
                "window_mismatch": (
                    "previous find was not present in the chosen causal window; copy the "
                    "smallest exact current-byte find from one provided window and keep the "
                    "same causal intent, or abstain"
                ),
                "invalid_current_unit_id": (
                    "the previous unit_id does not identify any editable unit in the "
                    "exact current-source request. Copy one unit_id verbatim from "
                    "editable_units supplied in THIS prompt, retain its exact scope "
                    "and edit only its bounded current-source body. Never invent or "
                    "reuse a historical unit_id; abstain if no suitable current unit exists"
                ),
                "ambiguous_window_occurrence": (
                    "previous anchor remained structurally ambiguous; choose a smaller exact "
                    "current-byte expression nearest the causal operation, or abstain"
                ),
                "placeholder_or_synthetic": (
                    "never invent a URL, host, route, token, header value or placeholder; "
                    "use only concrete current-source facts, otherwise abstain"
                ),
                "truncated_fragment": (
                    "previous edit used a truncated function fragment; choose one complete "
                    "expression or statement and preserve helper/function boundaries"
                ),
                "neighbor_absorption": (
                    "previous replacement absorbed neighboring helper code; edit only the "
                    "minimal expression or statement inside the intended helper"
                ),
                "helper_collision": (
                    "previous Bloc redeclared a helper that already exists in the current runtime; "
                    "reuse/call the existing helper instead of declaring it again, and change only "
                    "the selected statement or add a uniquely named helper if genuinely required"
                ),
                "helper_declaration_removed": (
                    "the selected unit is a complete existing function; preserve its exact original "
                    "function name/signature and change only its body/logic. Brain will preserve the "
                    "declaration envelope when you return only the new body"
                ),
                "removed_live_binding": (
                    "previous edit removed a local variable that later code still uses; preserve or "
                    "replace that binding and make the repair behavior explicit instead of deleting it"
                ),
                "causally_empty_deletion": (
                    "previous traversal repair erased live media-producing behavior. Preserve the "
                    "current resolver/crawler and terminal streams push/return paths; a guard-only "
                    "episode/identity condition is not a repair. Add an evidenced alternative "
                    "terminal producer or change a causal lookup/reader step without deleting "
                    "existing producers. If no current evidence supports one, abstain"
                ),
            }
            feedback = {
                "stage": "force_validation_feedback",
                "reason": reason,
                "correction_index": correction_index,
                "instruction": instructions.get(
                    reason,
                    "previous edit rejected; choose a materially different minimal exact "
                    "window-local edit in the same scope or abstain",
                ),
            }
            rejected_hash = str(getattr(exc, "rejected_unit_sha256", "") or "")
            existing_observations = [
                row for row in list(retry_request.observations or [])
                if isinstance(row, dict)
            ]
            if re.fullmatch(r"[0-9a-f]{64}", rejected_hash) and reason in {
                    "causally_empty_deletion", "no_op", "removed_live_binding"}:
                feedback["rejected_unit_sha256"] = rejected_hash
                rotate = (reason != "removed_live_binding"
                          or repeated_live_binding_rejection(
                              existing_observations, reason, rejected_hash))
                if rotate:
                    feedback["rotate_unit"] = True
                    feedback["instruction"] += (
                        "; Brain has excluded that exact rejected source unit "
                        "from this retry. Choose another current causal unit or abstain."
                    )
            prior_feedback = [
                row for row in existing_observations
                if str(row.get("stage") or "") == "force_validation_feedback"
            ][:3]
            required_evidence = [
                row for row in existing_observations
                if str(row.get("source") or "").strip().casefold()
                in {
                    "census_current",
                    "targeted-regression-current",
                    "brain-force-sandbox-memory",
                    "brain-force-portfolio-reservation",
                }
            ]
            retained = [feedback, *prior_feedback, *required_evidence]
            seen = set()
            retry_request.observations = []
            for row in retained:
                fingerprint = (
                    str(row.get("stage") or ""),
                    str(row.get("source") or ""),
                    str(row.get("reason") or ""),
                    str(row.get("rejected_unit_sha256") or ""),
                )
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
                retry_request.observations.append(row)
            print(
                "FIELD_BRAIN_FORCE_SCOPE_FEEDBACK "
                f"provider={provider} scope={scope} reason={reason} "
                f"correction={correction_index}/{max_validation_corrections}",
                flush=True,
            )
            return retry_request

        def _run_validation_chain(request, first_exc: ValueError):
            current_request = request
            current_exc = first_exc
            rejected_hashes = force_rejected_error_hashes(first_exc)

            def _retain_error_hashes(error: ValueError) -> ValueError:
                retained = list(dict.fromkeys([
                    *rejected_hashes, *force_rejected_error_hashes(error)
                ]))[-4:]
                error.rejected_unit_sha256s = retained
                return error

            if max_validation_corrections <= 0:
                print(
                    "FIELD_BRAIN_FORCE_SPECULATIVE_FAST_FAIL "
                    f"provider={provider} scope={scope} reason={_force_rejection_reason(first_exc)} "
                    "retry=validation-suppressed",
                    flush=True,
                )
                return None, _retain_error_hashes(first_exc)
            for correction_index in range(1, max_validation_corrections + 1):
                retry_request = _validation_feedback(
                    current_request,
                    current_exc,
                    correction_index,
                )
                try:
                    corrected = _run_retry(
                        retry_request,
                        timeout_seconds=validation_timeout,
                    )
                    return _row(position, 1, provider, retry_request, corrected), None
                except ValueError as validation_exc:
                    current_request = retry_request
                    current_exc = validation_exc
                    rejected_hashes.extend(force_rejected_error_hashes(validation_exc))
                    if correction_index >= max_validation_corrections:
                        return None, _retain_error_hashes(validation_exc)
                    continue
                except Exception as retry_exc:
                    print(
                        "FIELD_BRAIN_FORCE_SCOPE_RETRY_ERROR "
                        f"provider={provider} scope={scope} error={type(retry_exc).__name__} "
                        f"preserving_validation_reason={_force_rejection_reason(current_exc)}",
                        flush=True,
                    )
                    # A transport timeout while correcting an already-invalid edit
                    # must not erase the causal local rejection. The next portfolio
                    # hypothesis needs the no-op/syntax/window reason to diversify.
                    return None, _retain_error_hashes(current_exc)
            return None, _retain_error_hashes(current_exc)

        try:
            outcome = _run_once(
                scoped_request,
                timeout_seconds=primary_timeout,
                max_tokens=primary_tokens,
            )
            return _row(position, 1, provider, scoped_request, outcome), None
        except ValueError as validation_exc:
            return _run_validation_chain(scoped_request, validation_exc)
        except Exception as exc:
            truncated_completion = "completion truncated by max_tokens" in str(exc).casefold()
            if not _retryable_force_error(exc) or (truncated_completion and not cpu_output_budget):
                return None, exc
            if speculative_portfolio_slot:
                print(
                    "FIELD_BRAIN_FORCE_SPECULATIVE_FAST_FAIL "
                    f"provider={provider} scope={scope} reason={type(exc).__name__} "
                    "retry=transport-suppressed",
                    flush=True,
                )
                return None, exc
            transport_request = copy.deepcopy(scoped_request)
            if cpu_output_budget and truncated_completion:
                transport_timeout = max(transport_timeout, primary_timeout)
            try:
                retry = _run_once(
                    transport_request,
                    timeout_seconds=transport_timeout,
                    max_tokens=(
                        retry_tokens
                        if cpu_output_budget and truncated_completion else primary_tokens
                    ),
                )
                return _row(position, 1, provider, transport_request, retry), None
            except ValueError as validation_exc:
                # A transport retry can finally return parseable code that is
                # structurally invalid. Preserve the same bounded validation
                # correction chain instead of dropping that useful progress.
                return _run_validation_chain(transport_request, validation_exc)
            except Exception as retry_exc:
                return None, retry_exc

    def plan_one(position: int, census_row: dict) -> list[dict]:
        provider = str(census_row["provider"])
        request = request_cache.get(provider) or request_from_checkout(
            args.niakvio_root,
            provider,
            supplemental_memory=advisor_memory_payloads,
        )
        if live_evidence is not None and live_evidence.get("provider") == provider:
            from niakvio_brain_llm.live_context_ingest import attach_live_runtime_evidence
            current = attach_live_runtime_evidence(
                request, live_evidence, source_sha=actual_sha,
                explicit_providers=list(args.provider), repair_mode=args.mode == "repair",
            )
            print(
                "FIELD_BRAIN_LIVE_CONTEXT "
                f"provider={provider} network={current['network_count']} "
                f"fixtures={current['fixture_count']} "
                f"functions={current['active_function_count']} "
                f"historical_positive_overridden={str(current['historical_prior_overridden']).lower()}",
                flush=True,
            )
            # Log source-free current causal facts, never raw provider hosts,
            # paths, response bodies, credentials or private memory. This
            # differentiates an upstream transport/no-source gap from a parser
            # gap before another costly CPU FORCE portfolio is attempted.
            from niakvio_brain_llm.current_evidence import current_causal_signatures
            causal = current_causal_signatures(
                (request.provider_context or {}).get("live_runtime_evidence")
            )
            stage_codes = ",".join(causal["observed_stages"]) or "none"
            signal_codes = ",".join(causal["signals"]) or "none"
            kind_codes = ",".join(
                f"{key}:{value}" for key, value in
                sorted(causal["response_kinds"].items())
            ) or "none"
            print(
                "FIELD_BRAIN_LIVE_CAUSAL_TRACE "
                f"provider={provider} stages={stage_codes} "
                f"signals={signal_codes} response_kinds={kind_codes} "
                f"failed_fixtures={causal['failed_fixtures']} "
                "source_content_logged=false proof_authority=false",
                flush=True,
            )
        request.advisor_only = bool(args.advisor_only)
        max_hypotheses = max(
            1,
            min(
                int(args.max_hypotheses or request.max_hypotheses or 1),
                4 if args.mode == "repair" and not args.advisor_only else 3,
            ),
        )
        planned: list[dict] = []

        if args.mode == "repair" and not args.advisor_only:
            from niakvio_brain_llm.routing import route_request
            from niakvio_brain_llm.force_scope_order import (
                diagnostic_only_route, non_mutating_probe_route,
            )
            causal_route = route_request(request, store)
            if non_mutating_probe_route(causal_route):
                # Real routing may require an observational experiment before
                # any fix. Never silently replace a probe or healthy skip with
                # a guessed provider_patch/provider_bloc synthesis portfolio.
                # Such observations are not "fixed" or even model diagnoses.
                print(
                    "FIELD_BRAIN_FORCE_PROBE_ONLY "
                    f"provider={provider} mode={causal_route.mode} "
                    "scopes=none model_executed=false mutation_authority=false",
                    flush=True,
                )
                return [{
                    "position": position,
                    "hypothesis_index": 1,
                    "provider": provider,
                    "status": request.status,
                    "failure_class": request.failure_class,
                    "repair_family": repair_family_descriptor(request),
                    "ok": True,
                    "routing": causal_route.to_dict(),
                    "proposal": None,
                    "probe_only": True,
                    "model_executed": False,
                    "provider_mutation_authority": False,
                }]
            if diagnostic_only_route(causal_route):
                # Real native extraction/transport evidence may establish that
                # media exists without identifying the repair owner. FORCE's
                # historical scope-order fallback used to manufacture a
                # provider_patch/provider_bloc scope here, wasting local LLM
                # budget and hiding missing Core/client/HLS proof behind a
                # provider synthesis timeout. Diagnose once with no edits.
                strategy = re.sub(
                    r"[^a-z0-9_-]", "_",
                    str(causal_route.strategy or "").strip().casefold(),
                )[:95] or "unclassified"
                print(
                    "FIELD_BRAIN_FORCE_DIAGNOSTIC_ONLY "
                    f"provider={provider} strategy={strategy} "
                    "scopes=none mutation_authority=false",
                    flush=True,
                )
                try:
                    outcome = orchestrator.run(request, compact_force=False)
                    if outcome.routing.mode != "llm_diagnose":
                        raise RuntimeError("causal routing drift during diagnosis")
                    proposal = outcome.proposal
                    if proposal is not None and proposal.mutations:
                        raise RuntimeError("diagnostic model emitted unauthorized mutations")
                    result = _row(position, 1, provider, request, outcome)
                    result["diagnostic_only"] = True
                    result["provider_mutation_authority"] = False
                    bundle = (request.provider_context or {}).get("published_bundle") or {}
                    digest = str(bundle.get("sha256") or "").strip().lower() if isinstance(bundle, dict) else ""
                    result["diagnostic_exact_bundle_sha256"] = (
                        digest if re.fullmatch(r"[0-9a-f]{64}", digest) else ""
                    )
                    return [result]
                except Exception as exc:
                    print(
                        "FIELD_BRAIN_FORCE_DIAGNOSIS_STALLED "
                        f"provider={provider} error={type(exc).__name__} "
                        "mutation_authority=false",
                        flush=True,
                    )
                    return [{
                        "position": position,
                        "hypothesis_index": 1,
                        "provider": provider,
                        "status": request.status,
                        "failure_class": request.failure_class,
                        "repair_family": repair_family_descriptor(request),
                        "ok": False,
                        "routing": causal_route.to_dict(),
                        "diagnostic_only": True,
                        "provider_mutation_authority": False,
                        "diagnostic_exact_bundle_sha256": (
                            str(((request.provider_context or {}).get("published_bundle") or {}).get("sha256") or "").lower()
                            if re.fullmatch(r"[0-9a-f]{64}", str(((request.provider_context or {}).get("published_bundle") or {}).get("sha256") or "").lower())
                            else ""
                        ),
                        "error": type(exc).__name__ + ": causal diagnosis not completed",
                    }]
            scopes = _force_scope_order(request)
            budget_cap = max(60, min(int(args.force_provider_budget_seconds), 900))
            failure_key = str(request.failure_class or "").strip().casefold().replace("-", "_")
            status_key = str(request.status or "").strip().upper()
            context = request.provider_context or {}
            template_prior = (
                context.get("runtime_template_prior")
                if isinstance(context.get("runtime_template_prior"), dict)
                else {}
            )
            exact_runtime_template = bool(
                template_prior.get("reuseBeforeNovelBloc")
                and context.get("preferredRuntimeMutationSource")
            )
            if (
                exact_runtime_template
                and (
                    failure_key in {
                        "chain_terminal_gap",
                        "media_extraction_gap",
                        "route_proven_gap",
                        "variant_coverage_gap",
                    }
                    or status_key in {"CHAIN REACHED", "ROUTE PROVEN"}
                )
            ):
                # One provider run may now emit several causally distinct
                # hypotheses, so keep a larger shared portfolio budget while
                # retaining the same bounded per-call timeouts.
                budget_seconds = min(
                    budget_cap,
                    600,
                )
            elif failure_key in {"chain_terminal_gap", "media_extraction_gap"} or status_key == "CHAIN REACHED":
                budget_seconds = budget_cap
            elif failure_key == "route_proven_gap" or status_key == "ROUTE PROVEN":
                budget_seconds = min(budget_cap, 600)
            elif failure_key == "provider_transport_gap":
                budget_seconds = min(budget_cap, 300)
            elif failure_key == "transport_environment_gap":
                budget_seconds = min(budget_cap, 180)
            else:
                budget_seconds = min(budget_cap, 150)
            budget_seconds = max(60, budget_seconds)
            print(
                "FIELD_BRAIN_FORCE_PROVIDER_BUDGET "
                f"provider={provider} failure={failure_key or 'unknown'} status={status_key or 'unknown'} "
                f"budget_seconds={budget_seconds} cap_seconds={budget_cap} portfolio={max_hypotheses}",
                flush=True,
            )
            force_deadline = time.monotonic() + budget_seconds
            terminal_error: Exception | None = None
            terminal_trace: list[dict[str, object]] = []

            def _carry_force_portfolio_feedback(
                reason: str,
                candidate_index: int,
                scope_trace: list[dict[str, object]],
                rejected_hashes: list[str] | None = None,
            ) -> None:
                feedback = {
                    "stage": "force_validation_feedback",
                    "source": "brain-force-portfolio-rejection",
                    "reason": str(reason or "rejected")[:120],
                    "correction_index": 0,
                    "portfolio_candidate_index": candidate_index,
                    "instruction": (
                        "previous same-run candidate did not yield an executable distinct mutation; "
                        "produce one materially different minimal causal edit, do not repeat reserved "
                        "mechanisms/fingerprints, and abstain rather than emit a no-op"
                    ),
                    "scope_trace": copy.deepcopy(scope_trace[-4:]),
                }
                retained = [
                    copy.deepcopy(row)
                    for row in (request.observations or [])
                    if isinstance(row, dict)
                    and str(row.get("stage") or "") != "force_validation_feedback"
                    and (
                        str(row.get("source") or "").strip().casefold()
                        in {
                            "census_current",
                            "census-sharded-current",
                            "targeted-regression-current",
                            "brain-force-sandbox-memory",
                            "brain-force-portfolio-reservation",
                        }
                    )
                ][:12]
                rejected_feedback = force_portfolio_rejected_feedback([
                    *force_rejected_unit_hashes(request.observations),
                    *(rejected_hashes or []),
                ])
                request.observations = [feedback, *rejected_feedback, *retained]
                negative_memory_rows = sum(
                    1
                    for row in retained
                    if str(row.get("source") or "").strip().casefold()
                    == "brain-force-sandbox-memory"
                )
                print(
                    "FIELD_BRAIN_FORCE_PORTFOLIO_FEEDBACK "
                    f"provider={provider} after_index={candidate_index} reason={reason or 'rejected'} "
                    f"negative_memory_rows={negative_memory_rows} "
                    f"rejected_units_carried={len(rejected_feedback)}",
                    flush=True,
                )

            for candidate_index in range(1, max_hypotheses + 1):
                remaining_candidates = max(1, max_hypotheses - candidate_index + 1)
                now = time.monotonic()
                remaining_provider_seconds = max(0.0, force_deadline - now)
                # Do not starve the first real synthesis merely because a
                # multi-hypothesis portfolio is allowed. Before any executable
                # candidate exists, reserve only a small bounded tail for later
                # hypotheses and give the current candidate enough time to
                # complete one 7B provider_bloc call. Once a mutation has been
                # reserved, the existing speculative fast-fail path keeps later
                # hypotheses cheap.
                if remaining_provider_seconds <= 0:
                    candidate_budget_seconds = 0.0
                elif not planned:
                    future_reserve = max(0, remaining_candidates - 1) * 45.0
                    cpu_long_call = os.environ.get("NIAKVIO_FORCE_CPU_LONG_CALL") == "1"
                    structural_bloc_first = bool(
                        scopes
                        and scopes[0] == "provider_bloc"
                        and (
                            failure_key in {
                                "chain_terminal_gap",
                                "media_extraction_gap",
                                "route_proven_gap",
                            }
                            or status_key in {"CHAIN REACHED", "ROUTE PROVEN"}
                        )
                        and budget_seconds >= 300
                    )
                    normal_first_cap = 300.0 if structural_bloc_first else 180.0
                    candidate_budget_seconds = min(
                        330.0 if cpu_long_call and max_hypotheses == 1 else normal_first_cap,
                        remaining_provider_seconds,
                        max(
                            90.0,
                            remaining_provider_seconds - future_reserve,
                        ),
                    )
                else:
                    candidate_budget_seconds = (
                        remaining_provider_seconds / remaining_candidates
                    )
                candidate_deadline = min(
                    force_deadline,
                    now + max(5.0, candidate_budget_seconds),
                )
                print(
                    "FIELD_BRAIN_FORCE_CANDIDATE_BUDGET "
                    f"provider={provider} index={candidate_index}/{max_hypotheses} "
                    f"seconds={max(0.0, candidate_deadline - now):.1f} "
                    f"provider_remaining={remaining_provider_seconds:.1f}",
                    flush=True,
                )
                last_error: Exception | None = None
                last_row: dict | None = None
                scope_trace: list[dict[str, object]] = []
                selected_row: dict | None = None
                rejected_hashes_seen: list[str] = []

                for scope in scopes:
                    if time.monotonic() >= candidate_deadline:
                        last_error = TimeoutError("force candidate budget exhausted")
                        scope_trace.append({
                            "scope": scope,
                            "outcome": "budget_exhausted",
                            "reason": "candidate_budget_exhausted",
                        })
                        print(
                            "FIELD_BRAIN_FORCE_CANDIDATE_BUDGET_EXHAUSTED "
                            f"provider={provider} index={candidate_index}/{max_hypotheses} "
                            f"portfolio_generated={len(planned)}",
                            flush=True,
                        )
                        break

                    row, error = _run_force_scope(
                        position,
                        provider,
                        request,
                        scope,
                        candidate_deadline,
                    )
                    if error is not None:
                        last_error = error
                        rejected_hashes_seen.extend(force_rejected_error_hashes(error))
                        rejection_reason = _force_rejection_reason(error)
                        scope_trace.append({
                            "scope": scope,
                            "outcome": "rejected",
                            "reason": rejection_reason,
                            "errorType": type(error).__name__,
                        })
                        error_detail = re.sub(r"[^a-zA-Z0-9._:/ -]+", "_", str(error).strip())[:240] or "unspecified"
                        print(
                            "FIELD_BRAIN_FORCE_SCOPE_REJECTED "
                            f"provider={provider} scope={scope} error={type(error).__name__} "
                            f"reason={rejection_reason} detail={error_detail} "
                            f"portfolio_index={candidate_index}",
                            flush=True,
                        )
                        continue
                    if row is None:
                        continue

                    last_row = row
                    proposal = row.get("proposal") if isinstance(row, dict) else None
                    mutations = proposal.get("mutations") if isinstance(proposal, dict) else None
                    if isinstance(mutations, list) and mutations:
                        scope_trace.append({
                            "scope": scope,
                            "outcome": "selected",
                            "reason": "executable_mutation",
                        })
                        row["hypothesis_index"] = candidate_index
                        row["force_scope_trace"] = copy.deepcopy(scope_trace)
                        selected_row = row
                        print(
                            "FIELD_BRAIN_FORCE_SCOPE_SELECTED "
                            f"provider={provider} scope={scope} portfolio_index={candidate_index}",
                            flush=True,
                        )
                        break

                    abstain_reason = ""
                    if isinstance(proposal, dict):
                        abstain_reason = str(proposal.get("abstain_reason") or "")
                    safe_reason = re.sub(r"[^a-zA-Z0-9._:-]+", "_", abstain_reason.strip())[:160] or "unspecified"
                    scope_trace.append({
                        "scope": scope,
                        "outcome": "abstain",
                        "reason": safe_reason,
                    })
                    print(
                        "FIELD_BRAIN_FORCE_SCOPE_ABSTAIN "
                        f"provider={provider} scope={scope} reason={safe_reason} "
                        f"portfolio_index={candidate_index}",
                        flush=True,
                    )

                if selected_row is None:
                    terminal_error = last_error
                    terminal_trace = copy.deepcopy(scope_trace)
                    if last_row is not None and not planned:
                        last_row["hypothesis_index"] = candidate_index
                        last_row["force_scope_trace"] = copy.deepcopy(scope_trace)
                        planned.append(last_row)
                    if candidate_index < max_hypotheses and time.monotonic() < force_deadline:
                        continuation_reason = (
                            _force_rejection_reason(last_error)
                            if last_error is not None
                            else "abstain"
                        )
                        rejected_hashes = list(dict.fromkeys([
                            *(list(last_row.get("_force_rejected_unit_sha256s") or [])
                              if isinstance(last_row, dict) else []),
                            *rejected_hashes_seen,
                        ]))[-4:]
                        _carry_force_portfolio_feedback(
                            continuation_reason,
                            candidate_index,
                            scope_trace,
                            rejected_hashes,
                        )
                        print(
                            "FIELD_BRAIN_FORCE_PORTFOLIO_CONTINUE "
                            f"provider={provider} after={continuation_reason} "
                            f"next_index={candidate_index + 1}/{max_hypotheses}",
                            flush=True,
                        )
                        continue
                    break

                planned.append(selected_row)
                selected_rejected = list(selected_row.get("_force_rejected_unit_sha256s") or [])
                if selected_rejected:
                    request.observations = [
                        *force_portfolio_rejected_feedback(selected_rejected),
                        *[copy.deepcopy(row) for row in (request.observations or [])
                          if isinstance(row, dict)],
                    ]
                mutation_fp = _reserve_force_portfolio_candidate(request, selected_row)
                print(
                    "FIELD_BRAIN_FORCE_PORTFOLIO_RESERVED "
                    f"provider={provider} index={candidate_index}/{max_hypotheses} "
                    f"fingerprint={mutation_fp or '-'}",
                    flush=True,
                )

            executable_rows = [
                row for row in planned
                if isinstance(row.get("proposal"), dict)
                and isinstance(row["proposal"].get("mutations"), list)
                and bool(row["proposal"]["mutations"])
            ]
            if executable_rows:
                print(
                    "FIELD_BRAIN_FORCE_PORTFOLIO_READY "
                    f"provider={provider} candidates={len(executable_rows)} "
                    f"requested={max_hypotheses}",
                    flush=True,
                )
                return executable_rows

            if planned:
                return planned
            exc = terminal_error or RuntimeError("no bounded Force mutation scope is available")
            return [{
                "position": position,
                "hypothesis_index": 1,
                "provider": provider,
                "status": request.status,
                "failure_class": request.failure_class,
                "repair_family": repair_family_descriptor(request),
                "ok": False,
                "error": type(exc).__name__ + ": " + str(exc),
                "force_scope_trace": copy.deepcopy(terminal_trace),
            }]

        try:
            for hypothesis_index in range(1, max_hypotheses + 1):
                outcome = orchestrator.run(request, compact_force=False)
                planned.append(_row(position, hypothesis_index, provider, request, outcome))
                if not args.advisor_only:
                    break
                if not _reserve_advisor_experiment(request, outcome):
                    break
            return planned
        except Exception as exc:
            if args.advisor_only and _retryable_advisor_error(exc):
                retry_tokens = max(256, min(768, int(args.max_tokens) * 2))
                retry_timeout = max(60, min(180, int(args.timeout_seconds) + 60))
                print(
                    "FIELD_BRAIN_ADVISOR_RETRY "
                    f"provider={provider} reason={type(exc).__name__} "
                    f"max_tokens={retry_tokens} timeout_seconds={retry_timeout}",
                    flush=True,
                )
                retry_backend = make_backend(
                    timeout_seconds=retry_timeout,
                    max_tokens=retry_tokens,
                    temperature=0.0,
                    prefill_prompt=False,
                )
                retry_orchestrator = BrainOrchestrator(
                    BrainPlanner(retry_backend, store, documents),
                    store,
                )
                try:
                    outcome = retry_orchestrator.run(request, compact_force=False)
                    planned.append(_row(
                        position,
                        len(planned) + 1,
                        provider,
                        request,
                        outcome,
                    ))
                    return planned
                except Exception as retry_exc:
                    exc = retry_exc
            planned.append({
                "position": position,
                "hypothesis_index": len(planned) + 1,
                "provider": provider,
                "status": request.status,
                "failure_class": request.failure_class,
                "repair_family": repair_family_descriptor(request),
                "ok": False,
                "error": type(exc).__name__ + ": " + str(exc),
            })
            return planned

    workers = max(1, min(int(args.workers or 1), 8, len(selected) or 1))
    rows: list[dict] = []
    stopped_after_first_mutation = False
    unprocessed_after_first_mutation: list[str] = []
    if workers == 1:
        for index, census_row in enumerate(selected):
            position = index + 1
            planned_rows = plan_one(position, census_row)
            rows.extend(planned_rows)
            if args.stop_after_first_mutation and args.mode == "repair" and not args.advisor_only:
                executable = any(
                    isinstance(row.get("proposal"), dict)
                    and isinstance(row["proposal"].get("mutations"), list)
                    and bool(row["proposal"]["mutations"])
                    for row in planned_rows
                    if isinstance(row, dict)
                )
                if executable:
                    stopped_after_first_mutation = True
                    unprocessed_after_first_mutation = [
                        str(row.get("provider") or "")
                        for row in selected[index + 1 :]
                        if str(row.get("provider") or "")
                    ]
                    print(
                        "FIELD_BRAIN_FORCE_EARLY_PUBLISH "
                        f"provider={census_row.get('provider')} "
                        f"deferred={len(unprocessed_after_first_mutation)}",
                        flush=True,
                    )
                    break
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="niakvio-llm") as pool:
            futures = {
                pool.submit(plan_one, position, census_row): position
                for position, census_row in enumerate(selected, start=1)
            }
            for future in as_completed(futures):
                rows.extend(future.result())
        rows.sort(key=lambda row: (int(row["position"]), int(row.get("hypothesis_index") or 1)))

    routing_modes: Counter[str] = Counter()
    llm_calls = 0
    for row in rows:
        routing = row.get("routing")
        if not isinstance(routing, dict):
            continue
        mode = str(routing.get("mode") or "")
        if mode:
            routing_modes[mode] += 1
        llm_calls += int(bool(routing.get("requires_llm")))

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "\n".join(json.dumps(row, ensure_ascii=True) for row in rows)
        + ("\n" if rows else ""),
        encoding="utf-8",
    )

    safe_errors = []
    for row in rows:
        if row.get("ok") is not False:
            continue
        message = str(row.get("error") or "")
        message = __import__("re").sub(r"https?://[^\\s]+", "<url>", message)
        message = __import__("re").sub(
            r"(?i)(?:authorization|cookie|token|secret|password|api[_-]?key)\\s*[:=]\\s*[^\\s,;]+",
            "<credential-omitted>",
            message,
        )
        safe_errors.append({
            "provider": str(row.get("provider") or ""),
            "error": message[:600],
        })
    if safe_errors:
        print("FIELD_BRAIN_FORCE_PLAN_ERRORS " + json.dumps(safe_errors, ensure_ascii=True))

    repair_family_counts: Counter[str] = Counter()
    repair_family_keys: set[str] = set()
    for row in rows:
        family = row.get("repair_family")
        if not isinstance(family, dict):
            continue
        key = str(family.get("key") or "")
        archetype = str(family.get("archetype") or key or "unknown")
        if key:
            repair_family_keys.add(key)
        repair_family_counts[archetype] += 1

    summary = {
        "mode": args.mode,
        **batch_summary(selected),
        "planned": sum(1 for row in rows if row["ok"]),
        "plannedProviders": len({str(row.get("provider") or "") for row in rows if row.get("ok") is True}),
        "plannedHypotheses": sum(1 for row in rows if row.get("ok") is True),
        "maxHypothesesPerProvider": max(1, min(int(args.max_hypotheses or 1), 3 if args.advisor_only else 4)),
        "errors": sum(1 for row in rows if not row["ok"]),
        "model_processes": 1,
        "parallel_workers": workers,
        "llm_calls": llm_calls,
        "llm_call_rate": (llm_calls / len(selected)) if selected else 0.0,
        "repairFamilyCount": len(repair_family_keys),
        "repairFamilies": dict(sorted(repair_family_counts.items(), key=lambda item: (-item[1], item[0]))),
        "providersPerRepairFamily": (len(selected) / len(repair_family_keys)) if repair_family_keys else 0.0,
        "routing_modes": dict(sorted(routing_modes.items())),
        "ordered_by": "evidence_depth",
        "experience_sources": 1 + len(args.extra_experience),
        "advisor_memory_sources": len(advisor_memory_payloads),
        "validatedFamilyExperiences": len(family_experiences),
        "familyWaveEnabled": family_wave_enabled,
        "familyWaveInputProviders": len(selected_before_family_wave),
        "familyWaveSelectedProviders": len(selected),
        "familyWaveDeferredProviders": len(family_wave_deferred),
        "familyWaveDeferredProviderIds": [
            str(row.get("provider") or "")
            for row in family_wave_deferred[:128]
            if str(row.get("provider") or "")
        ],
        "stopAfterFirstMutation": bool(args.stop_after_first_mutation),
        "stoppedAfterFirstMutation": stopped_after_first_mutation,
        "earlyPublishDeferredProviders": unprocessed_after_first_mutation[:128],
        "document_sources": 1 + len(args.extra_documents),
    }
    print(json.dumps(summary, sort_keys=True))
    return 2 if args.strict and summary["errors"] else 0

if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import time
from typing import Any

from .backend import ModelBackend
from .advisor_experiments import (
    available_advisor_strategies,
    exhausted_advisor_profiles,
    experiment_fingerprint,
    failed_advisor_fingerprints,
    next_advisor_experiment,
    profile_for_strategy,
    strategy_profile_exhausted,
)
from .source_units import javascript_function_end as _deterministic_function_end, javascript_if_block_span
from .contracts import RepairProposal, RepairRequest
from .strict_counts import trusted_count
from .document_memory import DocumentStore
from .mutation_guard import validate_mutations
from .policy import build_mutation_policy
from .priors import build_causal_prior
from .prompting import _force_edit_units, _force_source_windows, _force_structural_focus_keywords, _force_window_kwargs_for_request, build_force_prompt_payload, build_prompt_payload, _source_contract_prompt_witness, selectable_force_units, rejected_force_unit_hashes
from .retrieval import ExperienceStore
from .schema import REPAIR_PROPOSAL_SCHEMA, advisor_schema_for, compact_force_schema_for, proposal_schema_for
from .verification_plan import recommended_tests

SYSTEM_PROMPT = """You are NiakVIO Brain LLM, a bounded repair planner.
Use high-confidence causal_prior and strategy_prior as authoritative planning constraints. If causal_prior.confidence >= 0.90 and strategy_prior is non-empty, copy strategy_prior verbatim into the strategy field.
Use mutation_policy as an execution boundary, not a suggestion.
Verification tests are owned and enforced by the deterministic Brain after your proposal. Do not use test names as the repair strategy.
NiakVIO tests are the only proof authority.
Retrieved experiences and documents are memory/context, not proof.
provider_context.same_provider_execution_prior is a bounded same-provider historical implementation prior, not proof. It may guide mechanism shape only when current provider-owned evidence supports replay; current network/media/identity must still be revalidated.
Respect document authority: current census/state > recent MEMORY > field evidence > historical docs.
Never let stale historical text override current repository state.
Never mutate outside allowed_mutations or touch forbidden_mutations.
If mutation_policy forbids mutation, mutations must be empty.
Never invent placeholder URLs, example domains, fake endpoints, fake diffs or unobserved current facts.
If a fresh value required for a patch is absent, abstain and request the exact diagnostic/probe needed.
Prefer the smallest causal change. Reject mere regex character-class reordering and self-canceling split/join substitutions: they do not restore terminal media. If current source offers no causally distinct executable change, abstain instead of manufacturing an edit.\nFor provider-layer repairs, also propose an abstract experiment spec. It may only steer existing deterministic sandbox knobs: route_policy, recipe_policy, role_order, terminal_only, alias_search, response_salvage, document_request_mining, session_bootstrap, max_depth, max_pages, max_embeds, and max_recipe_passes. Never put URLs, routes, headers, tokens, cookies, source text, diffs, or private-memory text in experiment. Different specs are distinct hypotheses even inside the same strategy family.\nWhen advisor_only context contains provider_context.advisor_experiment_history, those rows are negative execution memory. Keep any high-confidence strategy_prior unchanged, but materially vary the experiment from exhausted advisor attempts; do not deliberately repeat a failed experiment fingerprint. Prefer changes that target the recorded lastReason or observed pipeline stage.\nprovider_context.published_bundle is the exact generated bundle referenced by NiakVIO manifest.json. Treat it as read-only current-byte evidence: compare its providerBlocks against registered_patch_sources/authored_module/override to locate projection or runtime drift, but NEVER target providers/*.js or provider-disabled/*.js as a mutation path.\n\nMutation DSL:
- provider_data paths are relative to provider-overrides.json > provider_patches[provider_id], never file paths.
- provider_patch may target only an already-registered scripts/provider_patches/* Bloc listed in provider_context.registered_patch_scripts.
- provider_bloc may request one bounded managed runtime Bloc synthesized from current provider-owned runtime bytes; it supplies family + exact unique find + replace, never a file path or Python source.
- provider_js may target only engine_v2/providers/<provider_id>.mjs.
Never return shell commands or edits to unrelated files.
Return one JSON object only with provider_id, diagnosis, strategy, confidence, target_layer,
evidence, mutations, experiment, tests, abstain and abstain_reason.
"""

ADVISOR_SYSTEM_PROMPT = """NiakVIO Brain advisor. JSON only.
Return exactly: provider_id, strategy, confidence, target_layer, experiment, abstain, abstain_reason.
Never return mutations, source text, evidence, tests, URLs, routes, headers, tokens, cookies or private-memory text.
Keep the high-confidence causal layer exactly when constrained by schema. Keep strategy too unless provider_context.exhausted_advisor_profiles proves its executor exhausted.
When exhausted_advisor_profiles is non-empty, NEVER propose a strategy whose installed executor is in that list. Choose a different strategy allowed by the schema, or abstain if current evidence cannot justify one.
experiment is the only provider guidance payload: use only the abstract deterministic sandbox knobs allowed by the schema.
Abstain only if current evidence cannot justify a distinct bounded experiment."""

ADVISOR_SOURCE_CONTRACT_SYSTEM_PROMPT = """NiakVIO Brain source-contract challenger. JSON only.
Return exactly: provider_id, strategy, confidence, target_layer, experiment, abstain, abstain_reason.
The top-level source_contract_witness is an independently observed source shape,
strictly matched to an official Android TV pre-player failure. It is NOT
client playback, identity, a verified domain, or permission to mutate.
If it contradicts a high-confidence historical strategy_prior, DO NOT
copy that old strategy simply because its confidence was high. Re-evaluate
the causal layer; propose a distinct diagnostic strategy or abstain.
Never invent URLs, titles, routes, hosts, signed media or token resolvers.
Return no mutations, code, tests or raw evidence. Treat failed experiments
as negatives. A new strategy label is NOT executable until a reusable Bloc
is separately compiled, materially tested and validated. Publication=false."""

COMPACT_FORCE_SYSTEM_PROMPT = """NiakVIO Brain Force. JSON only:
{"edit":<one provider-local edit or null>,"abstain_reason":"<short>"}
Use current evidence and editable_units for proof. same_provider_execution_prior is the only bounded historical implementation exception: it may guide mechanism shape for this same provider when current provider-owned observations show progress, but it never proves a route, host, response or media is current. Current replay must revalidate it.
Historical memory fields are planning priors only: retrieved_strategy_memory is abstract validated strategy; retrieved_structured_provider_memory is same-provider route-free ProviderBase/Bloc mechanism shape; retrieved_document_hints is sanitized Markdown/private-chat context; retrieved_executed_negative_memory is a same-provider edit/fingerprint that executed without decoded gain. Use these only to choose a materially different current-byte mechanism. Never copy historical literals or treat memory as current proof, and never repeat an identical executed-negative edit without new causal evidence.
Never invent network facts, URLs, routes, hosts, headers, tokens, cookies or placeholders.
One edit max:
- provider_data: {scope,operation,path,value?}
- provider_patch/provider_js: {scope,path,unit_id,replace}
- provider_bloc: {scope:"provider_bloc",family,unit_id,replace}
unit_id MUST come from editable_units; Brain owns exact find bytes.
For kind=function_unit, replace is the NEW FUNCTION BODY ONLY. Never emit or rename the function declaration/name/signature; Brain preserves it. Return statements inside the braces only: replace MUST NOT start with function or async function and MUST NOT contain a sibling function wrapper.
For kind=block_unit, replace is the NEW IF-BLOCK BODY ONLY. Brain preserves the current if-condition and braces; do not repeat them.
Existing-file replace <=640 chars unless function_unit; provider_bloc replace <=1200 chars.
Prefer runtime_template_prior/current runtime reuse before a novel Bloc. A new provider-local mechanism is allowed when current evidence supports it.
Never cosmetically repeat prior_force_sandbox_failures. force_portfolio_reservations are same-run candidates already reserved for sandbox; do not repeat them. force_validation_feedback requires a materially different valid edit or abstention. A regex character-class permutation such as [:=] to [=:] and replacement of escaped-separator decoding with split("/").join("/") are semantic no-ops; choose a different observable player/terminal mechanism or abstain.
current_residential_provider_replay is a byte-matched full-provider execution over a different network, not a playback success. If its debugStage is provider_zero_before_provider_network, investigate invocation, title/episode matching and route selection *before* any HTTP/WAF strategy. Browser content reached is only transport evidence.
For route/player/media gaps, preserve actual terminal-producing paths in the selected current code. Never replace resolver/crawler/streams.push branches with only a guard, label or episode check. Identity guards must supplement working traversal, not erase it. If current observations cannot justify a concrete alternative terminal path, abstain.
An avoid_function focus marks a previously tested edit locality with no verified gain; repair an offered neighboring helper instead of rewriting that dispatcher again.
Abstain only when required current network facts are absent or no complete syntax-safe unit can carry the repair."""


def _extract_json(text: str) -> dict[str, Any]:
    value = text.strip()
    for fence in ("~~~", chr(96) * 3):
        if value.startswith(fence):
            lines = value.splitlines()
            value = "\n".join(lines[1:-1]).strip()
            if value.casefold().startswith("json"):
                value = value[4:].lstrip()
            break
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("model response must be a JSON object")
    return parsed


def _function_names(value: str) -> set[str]:
    return set(re.findall(
        r"\b(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
        value,
    ))


def _preserve_selected_function_envelope(
    find: str,
    replace: str,
    *,
    normalize_explicit_wrapper: bool = False,
) -> str:
    """Keep the exact selected function declaration for function-unit edits.

    ``unit_id`` binds the mutation to exact current bytes. Body-only output is
    always wrapped in the selected declaration. For generated provider_bloc
    synthesis only, a complete single-function wrapper may also be normalized
    to the selected identity; authored provider_patch/provider_js surfaces keep
    explicit signature drift fail-closed.
    """
    find_names = _function_names(find)
    if len(find_names) != 1:
        return replace
    match = re.match(
        r"(?s)^(\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*\s*\([^)]*\)\s*\{)(.*)(\}\s*)$",
        find,
    )
    if not match:
        return replace

    stripped = str(replace or "").strip()
    declaration = re.compile(
        r"^\s*(?P<async>async\s+)?function\s+"
        r"(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*"
        r"\((?P<params>[^)]*)\)\s*\{",
        re.S,
    )
    find_decl = declaration.match(find)
    replace_decl = declaration.match(stripped)
    if replace_decl:
        replace_names = _function_names(stripped)
        if len(replace_names) != 1 or not stripped.endswith("}") or not find_decl:
            return replace
        find_identity = (
            bool(find_decl.group("async")),
            find_decl.group("name"),
            re.sub(r"\s+", "", find_decl.group("params")),
        )
        replace_identity = (
            bool(replace_decl.group("async")),
            replace_decl.group("name"),
            re.sub(r"\s+", "", replace_decl.group("params")),
        )
        if replace_identity == find_identity:
            return stripped
        # A model may copy a nearby helper and return its full wrapper while
        # the constrained unit_id points at another exact current function.
        # Earlier FORCE normalized that mismatched wrapper onto the selected
        # declaration. Live Sekai A/B proved this can transplant an unrelated
        # helper body (for example title aliases into episode indexing) while
        # remaining syntactically valid. Exact-unit authority includes function
        # identity: a different explicit wrapper is therefore a hard rejection.
        raise ValueError("selected function declaration/signature changed")

    return match.group(1) + stripped + match.group(3)

def _preserve_selected_block_envelope(find: str, replacement_body: str) -> str:
    """Preserve an exact current braced if-condition around a model body edit.

    A block_unit is emitted only for complete JS control blocks within an
    oversized provider helper; modifying its condition is not model authority.
    The full resulting provider runtime must still pass syntax and replay gates.
    """
    bounds = javascript_if_block_span(find, 0)
    if bounds is None or bounds[1] != len(find):
        raise ValueError("selected block is not a complete exact braced if")
    brace, end = bounds
    body = str(replacement_body or "").strip()
    if not body:
        raise ValueError("selected block replacement body is empty")
    # A small CPU model may reproduce the entire selected if-block despite
    # being asked for its body. Unwrap only the *identical* current condition;
    # otherwise a duplicated wrapper silently synthesizes a no-op or an
    # unintended nested branch, as observed in hosted FORCE run 44327993359.
    # Changing the selected condition is not permitted by block_unit.
    if re.match(r"^if\s*\(", body):
        nested = javascript_if_block_span(body, 0)
        if nested is not None and nested[1] == len(body):
            nested_brace, _ = nested
            if body[:nested_brace + 1] != find[:brace + 1]:
                raise ValueError("selected if condition changed in full-block replacement")
            body = body[nested_brace + 1:-1].strip()
    if not body:
        raise ValueError("selected block replacement body is empty")
    if body == find[brace + 1:end - 1].strip():
        raise ValueError("block_unit replacement repeats current body without a repair")
    return find[:brace + 1] + "\n" + body + "\n" + find[end - 1:]


def _compact_without_space(value: str) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def _normalized_js_identity(value: str) -> str:
    """Remove only obvious boolean identity operands for no-op detection."""
    text = str(value or "")
    previous = None
    patterns = (
        (r"\s*\|\|\s*(?:false|0)(?=\s*[,;)\]}]|\s*\b(?:return|throw)\b|\s*$)", ""),
        (r"\s*&&\s*(?:true|1)(?=\s*[,;)\]}]|\s*\b(?:return|throw)\b|\s*$)", ""),
    )
    while previous != text:
        previous = text
        for pattern, replacement in patterns:
            text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return re.sub(r"\s+", "", text)


def _reject_semantic_identity_edit(find: str, replace: str) -> None:
    if find == replace:
        raise ValueError("compact Force edit is a no-op")
    if _normalized_js_identity(find) == _normalized_js_identity(replace):
        raise ValueError("compact Force edit is a semantic no-op")


def _reject_sibling_helper_body_transplant(
    source: str,
    find: str,
    replace: str,
    *,
    selected_offset: int | None = None,
) -> None:
    """Reject exact bodies copied from a different named JS helper.

    This is deliberately narrow: only a replacement that is effectively the
    complete body of another current helper is rejected. Calling/reusing a
    helper remains allowed. Historical/RAG hints cannot make sibling source
    bytes authoritative for a different exact unit.
    """
    candidate = _compact_without_space(replace)
    if len(candidate) < 48:
        return
    pattern = re.compile(
        r"\b(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\([^)]*\)\s*\{"
    )
    for match in pattern.finditer(source):
        end = _deterministic_function_end(source, match.start())
        if end is None or end <= match.end():
            continue
        # The selected unit may itself be this function; edits to its own body
        # are legitimate and handled by the normal no-op/signature guards.
        if selected_offset is not None and match.start() <= selected_offset < end:
            continue
        whole = source[match.start():end]
        brace = whole.find("{")
        if brace < 0:
            continue
        body = whole[brace + 1:-1].strip()
        if len(body) < 48:
            continue
        if candidate == _compact_without_space(body):
            raise ValueError("compact Force replacement copies a different current helper body")



_JS_SIMPLE_STRING = re.compile(r'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')''')
_JS_PRESENTATION_ASSIGNMENT = re.compile(
    r"\b([A-Za-z_$][A-Za-z0-9_$]*)\."
    r"(name|title|language|provider|player|sourceLabel|sourceName)"
    r"\s*=\s*[^;{}]+;?"
)


def _terminal_causal_js_identity(value: str) -> str:
    """Canonicalize extraction logic while ignoring presentation-only metadata.

    This intentionally keeps URLs, selectors, request parameters, x.url and
    control flow exact. It only erases stream display-label assignments that
    cannot repair a route/media terminal gap. If JavaScript contains an
    ASI-sensitive newline after a control keyword, fail open and keep the raw
    source so this helper cannot collapse a behaviorally meaningful newline.
    """
    text = str(value or "")
    if re.search(r"\b(?:return|throw|break|continue)\s*\n", text):
        return text

    def normalize_string(match: re.Match[str]) -> str:
        token = match.group(0)
        try:
            decoded = ast.literal_eval(token)
        except (SyntaxError, ValueError):
            return token
        if not isinstance(decoded, str):
            return token
        return json.dumps(decoded, ensure_ascii=True)

    text = _JS_SIMPLE_STRING.sub(normalize_string, text)
    text = _JS_PRESENTATION_ASSIGNMENT.sub(
        lambda match: f"{match.group(1)}.{match.group(2)}=<presentation>;",
        text,
    )
    # Renaming an unused empty catch binding is not a repair mechanism.
    text = re.sub(
        r"catch\s*\(\s*[A-Za-z_$][A-Za-z0-9_$]*\s*\)\s*\{\s*\}",
        "catch{}",
        text,
    )
    # Optional semicolons and pretty-printing are not causal changes in this
    # bounded, syntax-checked comparison. ASI-sensitive cases returned above.
    return re.sub(r"\s+", "", text).replace(";", "")


def _reject_causally_irrelevant_stream_metadata_edit(
    failure_class: str,
    find: str,
    replace: str,
) -> None:
    failure = str(failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {
        "route_proven_gap",
        "chain_terminal_gap",
        "media_extraction_gap",
    }:
        return
    if find == replace:
        return
    if _terminal_causal_js_identity(find) == _terminal_causal_js_identity(replace):
        raise ValueError(
            "compact Force edit is a causally irrelevant no-op "
            "(presentation metadata/formatting only)"
        )


def _reject_partial_function_anchor(
    find: str,
    replace: str,
    *,
    allow_new_helpers: bool = False,
) -> None:
    """Reject structurally partial or neighbor-smashing helper edits."""
    find_names = _function_names(find)
    replace_names = _function_names(replace)
    if find_names:
        # Compact Force may replace an entire helper, but it must anchor a complete
        # function body. Replacing only a prefix leaves the old tail behind.
        declarations = re.finditer(r"\b(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*\s*\(", find)
        if any(_deterministic_function_end(find, match.start()) < 0 for match in declarations):
            raise ValueError("compact Force function anchor is structurally incomplete")
        missing = find_names - replace_names
        if missing:
            raise ValueError("compact Force replacement may not silently remove a helper function declaration")
    added = replace_names - find_names
    if added and not allow_new_helpers:
        raise ValueError("compact Force replacement may not absorb a neighboring helper function")
    if re.search(r"\basync\s+async\b|\bfunction\s+function\b|\breturn\s+return\b", replace):
        raise ValueError("compact Force replacement contains duplicated JavaScript control tokens")

    # Neutral boolean constants inside a control condition are a common LLM
    # pseudo-fix: they change bytes but not behavior.
    if re.search(r"\b(?:if|while)\s*\(", replace):
        neutral = re.sub(r"\|\|\s*(?:0|false)\b|&&\s*(?:1|true)\b", "", replace, flags=re.I)
        if _compact_without_space(neutral) == _compact_without_space(find) and _compact_without_space(replace) != _compact_without_space(find):
            raise ValueError("compact Force replacement is a boolean-neutral no-op")


def _reject_removed_live_binding(source: str, absolute_start: int, find: str, replace: str) -> None:
    declared = set(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\b", find))
    retained = set(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\b", replace))
    removed = declared - retained
    if not removed:
        return
    tail = source[absolute_start + len(find): absolute_start + len(find) + 1400]
    for name in sorted(removed):
        use = re.search(rf"\b{re.escape(name)}\b", tail)
        if not use:
            continue
        redeclare = re.search(rf"\b(?:const|let|var)\s+{re.escape(name)}\b", tail)
        if redeclare is None or use.start() < redeclare.start():
            raise ValueError(
                f"compact Force replacement removes live binding still referenced nearby: {name}"
            )


def _reject_causally_empty_deletion(failure_class: str, find: str, replace: str) -> None:
    failure = str(failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {
        "route_proven_gap",
        "content_identity_gap",
        "chain_terminal_gap",
        "media_extraction_gap",
        "provider_transport_gap",
    }:
        return
    compact_find = _compact_without_space(find)
    compact_replace = _compact_without_space(replace)
    if not compact_replace or compact_replace == compact_find:
        return
    if compact_replace in compact_find and len(compact_replace) < len(compact_find):
        raise ValueError(
            "compact Force traversal repair may not be a pure deletion of existing logic"
        )
    # A live terminal branch can push multiple resolved/crawled media streams
    # into the surrounding result. Replacing the whole branch with only an
    # identity/episode guard is not a repair, even if the new guard changes
    # bytes and evades simple substring deletion detection. Preserve a
    # concrete terminal-producing path or use a validated alternate producer.
    stream_emitter = re.compile(
        r"\b(?:streams|sources|mediaStreams|playableStreams)\s*\.\s*"
        r"(?:push|unshift|splice)\s*\("
    )
    emitter_count = len(stream_emitter.findall(find))
    if emitter_count >= 2 and not stream_emitter.search(replace):
        alternate_producer = re.search(
            r"\b(?:streams|sources|mediaStreams|playableStreams)\s*"
            r"(?:(?<![!<>=])=(?!=)|\+=)\s*|"
            r"\b(?:return|yield)\s+[^;{}]{1,180}",
            replace,
        )
        if not alternate_producer:
            raise ValueError(
                "compact Force traversal repair may not be a pure deletion of existing logic "
                "(all terminal stream producers erased)"
            )
    # A selected network/helper body that already performs the request and
    # returns its response cannot be replaced by a side-effect-only fragment.
    # Doing so silently turns the helper into an undefined-return path even
    # when the new fragment mentions causally relevant headers/referers.
    if (
        ("fetch(" in compact_find or "await_fetch(" in compact_find)
        and "return" in compact_find
        and "return" not in compact_replace
        and "throw" not in compact_replace
    ):
        raise ValueError(
            "compact Force network repair may not discard request return semantics"
        )


def _node_check_javascript(source: str) -> None:
    node = shutil.which("node")
    if not node:
        raise ValueError("node is required for compact Force JavaScript syntax validation")
    # Validate provider-owned source through stdin. Writing the complete
    # candidate into a temporary clear-text file is unnecessary and makes
    # ephemeral provider literals visible to filesystem scanners/recovery.
    proc = subprocess.run(
        [node, "--check", "-"],
        input=source,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )
    if proc.returncode != 0:
        # Node prints source lines, paths and potentially provider-owned
        # sensitive values in its stderr. Return fixed diagnostic classes to
        # the model so retries learn the *cause* without echoing source.
        detail = (proc.stderr or proc.stdout or "").casefold()
        if "illegal continue statement" in detail or (
                "continue" in detail and "no surrounding iteration" in detail):
            problem = "illegal_continue_outside_loop"
        elif "illegal break statement" in detail or (
                "break" in detail and "no surrounding iteration" in detail):
            problem = "illegal_break_outside_loop"
        elif "unexpected token" in detail:
            problem = "unexpected_token"
        elif "unexpected end of input" in detail:
            problem = "incomplete_statement"
        else:
            problem = "syntax_error"
        raise ValueError("compact Force JavaScript syntax validation failed: " + problem)


def _validate_compact_updated_source(scope: str, updated: str) -> None:
    if scope == "provider_js":
        _node_check_javascript(updated)
        return
    if scope != "provider_patch":
        return
    try:
        tree = ast.parse(updated)
    except SyntaxError as exc:
        raise ValueError(f"compact Force provider Bloc Python syntax validation failed: {exc.msg}") from exc
    wrappers: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        value = getattr(node, "value", None)
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        targets = list(getattr(node, "targets", []) or [])
        target = getattr(node, "target", None)
        if target is not None:
            targets.append(target)
        if any(isinstance(item, ast.Name) and item.id in {"WRAPPER", "JS", "RUNTIME"} for item in targets):
            wrappers.append(value.value)
    for wrapper in wrappers:
        _node_check_javascript(wrapper)


def _minimize_local_edit(find: str, replace: str) -> tuple[str, str, int]:
    """Trim unchanged context while preserving the exact replacement semantics."""
    if not find:
        return find, replace, 0
    prefix = 0
    limit = min(len(find), len(replace))
    while prefix < limit and find[prefix] == replace[prefix]:
        prefix += 1
    find_tail = find[prefix:]
    replace_tail = replace[prefix:]
    suffix = 0
    suffix_limit = min(len(find_tail), len(replace_tail))
    while (
        suffix < suffix_limit
        and find_tail[len(find_tail) - suffix - 1]
        == replace_tail[len(replace_tail) - suffix - 1]
    ):
        suffix += 1
    if suffix:
        minimized_find = find_tail[:-suffix]
        minimized_replace = replace_tail[:-suffix]
    else:
        minimized_find = find_tail
        minimized_replace = replace_tail
    # Pure insertion cannot be represented by exact find/replace. Keep the
    # original bounded edit rather than inventing an insertion anchor.
    if not minimized_find:
        return find, replace, 0
    return minimized_find, minimized_replace, prefix


def _resolve_structured_anchor(
    source: str,
    failure_class: str,
    window_id: str,
    find: str,
    replace: str,
    *,
    max_find: int,
    max_replace: int,
    window_kwargs: dict[str, int] | None = None,
    absolute_start_hint: int | None = None,
    allow_new_helpers: bool = False,
) -> tuple[str, str]:
    """Compile a window-local semantic edit into one globally unique anchor.

    The model is not responsible for textual uniqueness inside the chosen
    causal window. If the same exact snippet appears several times there, Brain
    deterministically selects the occurrence closest to the window's causal
    focus. A tie remains ambiguous and fails closed.
    """
    if not source:
        raise ValueError("compact Force exact source is unavailable")
    if not find:
        raise ValueError("compact Force find snippet is missing")

    absolute_start: int
    if absolute_start_hint is not None:
        absolute_start = int(absolute_start_hint)
        if absolute_start < 0 or source[absolute_start:absolute_start + len(find)] != find:
            raise ValueError("compact Force edit unit drifted from current exact bytes")
    elif window_id:
        windows = _force_source_windows(source, failure_class, **(window_kwargs or {}))
        window = next(
            (row for row in windows if str(row.get("id") or "") == window_id),
            None,
        )
        if window is None:
            raise ValueError("compact Force window_id is not valid for current source")
        def _occurrences(row: dict) -> list[int]:
            window_source = str(row.get("source") or "")
            found: list[int] = []
            cursor = 0
            while True:
                local = window_source.find(find, cursor)
                if local < 0:
                    break
                found.append(local)
                cursor = local + max(1, len(find))
            return found

        def _focus_rank(row: dict, position: int) -> tuple[int, int, int]:
            window_source = str(row.get("source") or "")
            focus = int(row.get("focus_offset") or (len(window_source) // 2))
            end = position + len(find)
            if position <= focus < end:
                relation = 0
                distance = 0
            elif position >= focus:
                relation = 1
                distance = position - focus
            else:
                relation = 2
                distance = focus - end
            absolute = int(row.get("offset") or 0) + position
            return relation, max(0, distance), absolute

        occurrences = _occurrences(window)
        selected_window = window
        if not occurrences:
            # Qwen may identify the right exact bytes but attach the wrong window id.
            # Brain owns structural targeting, so relocate that exact snippet across
            # the current causal windows instead of spending another model call.
            candidates: dict[int, tuple[tuple[int, int, int], dict, int]] = {}
            for candidate_window in windows:
                for local in _occurrences(candidate_window):
                    absolute = int(candidate_window.get("offset") or 0) + local
                    rank = _focus_rank(candidate_window, local)
                    previous = candidates.get(absolute)
                    if previous is None or rank < previous[0]:
                        candidates[absolute] = (rank, candidate_window, local)
            if not candidates:
                raise ValueError(
                    "compact Force find snippet does not occur in any current causal source window"
                )
            ranked_candidates = sorted(candidates.values(), key=lambda item: item[0])
            best_rank = ranked_candidates[0][0][:2]
            best = [item for item in ranked_candidates if item[0][:2] == best_rank]
            if len(best) != 1:
                raise ValueError(
                    "compact Force find snippet remains ambiguous across causal source windows"
                )
            _, selected_window, local_start = best[0]
        elif len(occurrences) == 1:
            local_start = occurrences[0]
        else:
            ranked = sorted((_focus_rank(window, position), position) for position in occurrences)
            best_rank = ranked[0][0][:2]
            best = [
                position
                for rank, position in ranked
                if rank[:2] == best_rank
            ]
            if len(best) != 1:
                raise ValueError(
                    "compact Force selected source window remains ambiguous after causal-focus resolution"
                )
            local_start = best[0]
        absolute_start = int(selected_window.get("offset") or 0) + local_start
        if source[absolute_start:absolute_start + len(find)] != find:
            raise ValueError("compact Force causal source window drifted from current bytes")
    else:
        # Backward-compatible internal/test path. Real compact-wire schemas
        # require window_id; without it only a globally unique snippet is safe.
        if source.count(find) != 1:
            raise ValueError("compact Force find snippet must occur exactly once in exact source")
        absolute_start = source.index(find)

    _reject_semantic_identity_edit(find, replace)
    _reject_causally_irrelevant_stream_metadata_edit(
        failure_class, find, replace
    )
    # Preserve declaration identity before minimization can strip common
    # "function _" prefixes or closing braces. Otherwise a full-function edit
    # such as _routeKind -> _extractUrls can collapse to routeKind -> extractUrls
    # and bypass the helper-removal guard below.
    _reject_partial_function_anchor(
        find,
        replace,
        allow_new_helpers=allow_new_helpers,
    )
    must_minimize = source.count(find) != 1 or bool(_function_names(find))
    if must_minimize:
        minimized_find, minimized_replace, prefix = _minimize_local_edit(find, replace)
    else:
        minimized_find, minimized_replace, prefix = find, replace, 0
    target_start = absolute_start + prefix
    target_end = target_start + len(minimized_find)

    anchor_find = minimized_find
    anchor_replace = minimized_replace
    _reject_semantic_identity_edit(anchor_find, anchor_replace)

    # If minimization made the local change globally ambiguous, deterministically
    # restore exact unchanged bytes around the selected occurrence. The LLM does
    # not have to solve repository-global or window-local textual uniqueness.
    while source.count(anchor_find) != 1:
        if len(anchor_find) >= max_find:
            raise ValueError(
                "compact Force selected window occurrence cannot be resolved to a globally unique anchor"
            )
        remaining = max_find - len(anchor_find)
        step = min(12, max(1, remaining // 2))
        left = min(step, target_start)
        right = min(step, len(source) - target_end)
        if left <= 0 and right <= 0:
            raise ValueError(
                "compact Force selected window occurrence cannot be resolved to a globally unique anchor"
            )
        new_start = target_start - left
        new_end = target_end + right
        prefix_text = source[new_start:target_start]
        suffix_text = source[target_end:new_end]
        anchor_find = prefix_text + anchor_find + suffix_text
        anchor_replace = prefix_text + anchor_replace + suffix_text
        target_start = new_start
        target_end = new_end
        if len(anchor_replace) > max_replace:
            raise ValueError("compact Force resolved replacement exceeds bounded size")

    if len(anchor_find) > max_find or len(anchor_replace) > max_replace:
        raise ValueError("compact Force resolved find/replace is oversized")
    _reject_partial_function_anchor(
        anchor_find,
        anchor_replace,
        allow_new_helpers=allow_new_helpers,
    )
    _reject_removed_live_binding(source, absolute_start, find, replace)
    _reject_causally_empty_deletion(failure_class, find, replace)
    return anchor_find, anchor_replace


class RejectedForceUnitError(ValueError):
    """Sanitized rejection tied to exact current source, never provider text."""

    def __init__(self, message: str, source_sha256: str):
        super().__init__(message)
        self.rejected_unit_sha256 = source_sha256


def tagged_force_deletion(
    request: RepairRequest,
    edit: dict[str, Any] | None,
    exc: ValueError,
    *,
    focus_keywords: tuple[str, ...] = (),
) -> ValueError:
    """Bind failed Bloc edits to exact source for causal retry diversification."""
    if (
        not isinstance(edit, dict)
        or edit.get("scope") != "provider_bloc"
        or not any(reason in str(exc).casefold() for reason in ("pure deletion", "no-op", "repeats current body without a repair", "removes live binding still referenced nearby"))
    ):
        return exc
    unit_id = str(edit.get("unit_id") or "")
    if not re.fullmatch(r"w[0-9]+u[0-9]+", unit_id):
        return exc
    context = request.provider_context or {}
    source = str(context.get("preferredRuntimeMutationSource") or context.get("runtimeMutationSource") or "")
    try:
        unit, _ = _force_unit_for_edit(
            request, source, unit_id, focus_keywords=focus_keywords
        )
    except ValueError:
        return exc
    exact = str(unit.get("source") or "")
    if not exact:
        return exc
    return RejectedForceUnitError(str(exc), hashlib.sha256(exact.encode("utf-8")).hexdigest())


def _force_unit_for_edit(
    request: RepairRequest,
    source: str,
    unit_id: str,
    *,
    focus_keywords: tuple[str, ...] = (),
) -> tuple[dict[str, Any], dict[str, int]]:
    if not unit_id:
        raise ValueError("compact Force unit_id is missing")
    # The constrained wire and exact-byte converter must reject the same
    # previously failed units, even if a backend ignores the schema.

    edit_kwargs = _force_window_kwargs_for_request(request)
    selected_focus = tuple(focus_keywords) or _force_structural_focus_keywords(request)
    units = _force_edit_units(
        source,
        request.failure_class,
        focus_keywords=selected_focus,
        **edit_kwargs,
    )
    window_kwargs = {
        key: value
        for key, value in edit_kwargs.items()
        if key in {"max_chars", "max_windows"}
    }
    unit = next(
        (row for row in units if str(row.get("id") or "") == unit_id),
        None,
    )
    if unit is None:
        raise ValueError("compact Force unit_id is not valid for current source")
    if not selectable_force_units(request, [unit]):
        raise ValueError("compact Force unit_id was rejected in this repair attempt")
    find = str(unit.get("source") or "")
    absolute = int(unit.get("offset") or 0)
    if not find or source[absolute:absolute + len(find)] != find:
        raise ValueError("compact Force edit unit drifted from current exact bytes")
    return unit, window_kwargs


def _compact_edit_to_mutation(
    request: RepairRequest,
    edit: dict[str, Any] | None,
    *,
    focus_keywords: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    if not isinstance(edit, dict):
        return None
    scope = str(edit.get("scope") or "")
    if scope == "provider_data":
        return dict(edit)

    if scope == "provider_bloc":
        family = str(edit.get("family") or "").strip().casefold()
        unit_id = str(edit.get("unit_id") or "").strip()
        window_id = str(edit.get("window_id") or "").strip()
        find = str(edit.get("find") or "")
        replace = str(edit.get("replace") or "")
        context = request.provider_context or {}
        source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if not family or not replace or len(replace) > 1800:
            raise ValueError("compact Force provider_bloc edit is missing or oversized")
        if not source:
            raise ValueError("compact Force provider_bloc runtime source is unavailable")
        window_kwargs = {
            key: value
            for key, value in _force_window_kwargs_for_request(request).items()
            if key in {"max_chars", "max_windows"}
        }
        absolute_start_hint = None
        if unit_id:
            unit, window_kwargs = _force_unit_for_edit(
                request, source, unit_id, focus_keywords=focus_keywords
            )
            window_id = str(unit.get("window_id") or "")
            find = str(unit.get("source") or "")
            absolute_start_hint = int(unit.get("offset") or 0)
            _reject_sibling_helper_body_transplant(
                source, find, replace, selected_offset=absolute_start_hint
            )
            if str(unit.get("kind") or "") in {"function_unit", "block_unit"}:
                # Keep deletion/live-behavior guards meaningful on the raw model
                # body before adding the selected exact-source envelope.
                _reject_causally_empty_deletion(request.failure_class, find, replace)
                if str(unit.get("kind") or "") == "function_unit":
                    replace = _preserve_selected_function_envelope(find, replace, normalize_explicit_wrapper=True)
                else:
                    replace = _preserve_selected_block_envelope(find, replace)
        elif not find or len(find) > 320:
            raise ValueError("compact Force provider_bloc exact edit target is missing or oversized")
        # A provider_bloc selected through a complete function_unit may need
        # the full bounded function bytes to remain a unique exact anchor. The
        # free-form/backward-compatible path stays capped at 320 above.
        bloc_max_find = 1800 if unit_id else 320
        find, replace = _resolve_structured_anchor(
            source,
            request.failure_class,
            window_id,
            find,
            replace,
            max_find=bloc_max_find,
            max_replace=1800,
            window_kwargs=window_kwargs,
            absolute_start_hint=absolute_start_hint,
            allow_new_helpers=True,
        )
        added_helpers = _function_names(replace) - _function_names(find)
        existing_helpers = _function_names(source)
        collisions = sorted(added_helpers & existing_helpers)
        if collisions:
            raise ValueError(
                "compact Force provider_bloc helper name collides with current runtime: "
                + ",".join(collisions)
            )
        updated = source.replace(find, replace, 1)
        _node_check_javascript(updated)
        return {
            "scope": "provider_bloc",
            "operation": "upsert",
            "family": family,
            "find": find,
            "replace": replace,
        }

    if scope not in {"provider_patch", "provider_js"}:
        raise ValueError("compact Force edit has unsupported scope")
    path = str(edit.get("path") or "")
    unit_id = str(edit.get("unit_id") or "").strip()
    window_id = str(edit.get("window_id") or "").strip()
    find = str(edit.get("find") or "")
    replace = str(edit.get("replace") or "")
    if len(replace) > 1800:
        raise ValueError("compact Force replacement is oversized")
    context = request.provider_context or {}
    if scope == "provider_patch":
        sources = context.get("registered_patch_sources")
        if not isinstance(sources, dict) or path not in sources:
            raise ValueError("compact Force edit does not target a registered provider Bloc")
        source = str(sources[path])
    else:
        expected = f"engine_v2/providers/{request.provider_id}.mjs"
        if path != expected:
            raise ValueError("compact Force provider_js edit targets the wrong provider")
        source = str(context.get("authored_module") or "")

    if not source:
        raise ValueError("compact Force exact source is unavailable")
    window_kwargs = {
        key: value
        for key, value in _force_window_kwargs_for_request(request).items()
        if key in {"max_chars", "max_windows"}
    }
    absolute_start_hint = None
    max_find = 320
    max_replace = 640
    if unit_id:
        unit, window_kwargs = _force_unit_for_edit(
                request, source, unit_id, focus_keywords=focus_keywords
            )
        window_id = str(unit.get("window_id") or "")
        find = str(unit.get("source") or "")
        absolute_start_hint = int(unit.get("offset") or 0)
        _reject_sibling_helper_body_transplant(
            source, find, replace, selected_offset=absolute_start_hint
        )
        if str(unit.get("kind") or "") in {"function_unit", "block_unit"}:
            # A bounded function or complete inner control block is an exact
            # current-byte anchor. Brain preserves the outer declaration or
            # conditional; the model changes only the selected body.
            _reject_causally_empty_deletion(request.failure_class, find, replace)
            if str(unit.get("kind") or "") == "function_unit":
                replace = _preserve_selected_function_envelope(find, replace)
            else:
                replace = _preserve_selected_block_envelope(find, replace)
            max_find = 1800
            max_replace = 1800
    elif not find or len(find) > 320:
        raise ValueError("compact Force exact edit target is missing or oversized")
    if len(replace) > max_replace:
        raise ValueError("compact Force replacement is oversized for selected edit unit")

    stripped_find = find.strip()
    stripped_replace = replace.strip()
    if (
        stripped_replace
        and len(stripped_find) >= 48
        and len(stripped_replace) * 2 < len(stripped_find)
        and stripped_replace in stripped_find
    ):
        raise ValueError("compact Force replacement looks like a truncated source fragment")

    find, replace = _resolve_structured_anchor(
        source,
        request.failure_class,
        window_id,
        find,
        replace,
        max_find=max_find,
        max_replace=max_replace,
        window_kwargs=window_kwargs,
        absolute_start_hint=absolute_start_hint,
    )

    updated = source.replace(find, replace, 1)
    _validate_compact_updated_source(scope, updated)
    diff = "".join(
        difflib.unified_diff(
            source.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=path,
            tofile=path,
            n=3,
        )
    )
    if not diff:
        raise ValueError("compact Force edit produced no diff")
    return {
        "scope": scope,
        "operation": "unified_diff",
        "path": path,
        "diff": diff,
    }


def _deterministic_exact_function_mutation(
    request: RepairRequest,
    *,
    path: str,
    source: str,
    unit: dict[str, Any],
    replacement_body: str,
) -> dict[str, Any]:
    """Compile one Brain-owned exact function unit without re-running prompt selection.

    Deterministic progression already resolved this unit from exact current bytes.
    Re-selecting it through the compact LLM prompt budget can hide the next helper
    and turn a valid internal progression into a false unit_id drift. This helper
    accepts no model-controlled path/unit lookup: callers must provide the exact
    registered source, unit offset and current function bytes.
    """
    if str(unit.get("kind") or "") != "function_unit":
        raise ValueError("deterministic Force exact unit is not a function")
    find = str(unit.get("source") or "")
    raw_offset = unit.get("offset")
    offset = int(raw_offset) if raw_offset is not None else -1
    if not path or not find or offset < 0:
        raise ValueError("deterministic Force exact unit metadata is incomplete")
    if len(find) > 1800 or len(str(replacement_body or "")) > 1800:
        raise ValueError("deterministic Force exact function is oversized")
    if source[offset:offset + len(find)] != find:
        raise ValueError("deterministic Force exact unit drifted from current bytes")
    if source.count(find) != 1:
        raise ValueError("deterministic Force exact function anchor is not unique")

    _reject_causally_empty_deletion(request.failure_class, find, replacement_body)
    replace = _preserve_selected_function_envelope(find, replacement_body)
    _reject_removed_live_binding(source, offset, find, replace)

    updated = source[:offset] + replace + source[offset + len(find):]
    _validate_compact_updated_source("provider_patch", updated)
    diff = "".join(
        difflib.unified_diff(
            source.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=path,
            tofile=path,
            n=3,
        )
    )
    if not diff:
        raise ValueError("deterministic Force exact function produced no diff")
    return {
        "scope": "provider_patch",
        "operation": "unified_diff",
        "path": path,
        "diff": diff,
    }


def _deterministic_exact_bloc_function_mutation(
    request: RepairRequest,
    *,
    source: str,
    unit: dict[str, Any],
    replacement_body: str,
    family: str,
) -> dict[str, Any]:
    """Compile one exact current-runtime function into a provider_bloc mutation."""
    if str(unit.get("kind") or "") != "function_unit":
        raise ValueError("deterministic Force exact Bloc unit is not a function")
    find = str(unit.get("source") or "")
    raw_offset = unit.get("offset")
    offset = int(raw_offset) if raw_offset is not None else -1
    family = str(family or "").strip().casefold().replace("-", "_")
    if not family or not find or offset < 0:
        raise ValueError("deterministic Force exact Bloc metadata is incomplete")
    if len(find) > 1800 or len(str(replacement_body or "")) > 1800:
        raise ValueError("deterministic Force exact Bloc function is oversized")
    if source[offset:offset + len(find)] != find:
        raise ValueError("deterministic Force exact Bloc unit drifted from current bytes")
    if source.count(find) != 1:
        raise ValueError("deterministic Force exact Bloc function anchor is not unique")

    _reject_causally_empty_deletion(request.failure_class, find, replacement_body)
    replace = _preserve_selected_function_envelope(
        find,
        replacement_body,
        normalize_explicit_wrapper=True,
    )
    _reject_removed_live_binding(source, offset, find, replace)
    anchor_find, anchor_replace = _resolve_structured_anchor(
        source,
        request.failure_class,
        "",
        find,
        replace,
        max_find=1800,
        max_replace=1800,
        absolute_start_hint=offset,
        allow_new_helpers=True,
    )
    updated = source.replace(anchor_find, anchor_replace, 1)
    _node_check_javascript(updated)
    return {
        "scope": "provider_bloc",
        "operation": "upsert",
        "family": family,
        "find": anchor_find,
        "replace": anchor_replace,
    }


def _mixed_nested_class_container_evidence(
    request: RepairRequest,
    focus_keywords: tuple[str, ...],
) -> bool:
    """Return true only for bounded current evidence of nested mixed-tag class containers."""
    focused = {str(value or "").casefold() for value in focus_keywords if str(value or "")}
    for observation in request.observations or []:
        if (
            not isinstance(observation, dict)
            or str(observation.get("source") or "") not in {"targeted-regression-current", "census-sharded-current"}
        ):
            continue
        value = observation.get("value") if isinstance(observation.get("value"), dict) else {}
        for hint in (value.get("structureHints") or [])[:8]:
            text = str(hint or "")
            if "classFacts=" not in text:
                continue
            facts_text = text.split("classFacts=", 1)[1]
            for fragment in facts_text.split("[")[1:]:
                raw_fact = fragment.split("]", 1)[0]
                fields: dict[str, str] = {}
                for raw_field in raw_fact.split(";"):
                    key, sep, raw_value = raw_field.partition("=")
                    if sep:
                        fields[key.strip()] = raw_value.strip()
                    elif raw_field.strip() and "token" not in fields:
                        fields["token"] = raw_field.strip()
                token = str(fields.get("token") or "").casefold()
                try:
                    count = int(fields.get("count") or 0)
                    self_href = int(fields.get("selfHref") or 0)
                    nested_anchors = int(fields.get("nestedAnchors") or 0)
                except ValueError:
                    continue
                tags = {
                    item.strip().casefold()
                    for item in str(fields.get("tags") or "").split(",")
                    if item.strip()
                }
                if (
                    token in focused
                    and count >= 2
                    and nested_anchors > 0
                    and len(tags) >= 2
                    and self_href < count
                ):
                    return True
    return False


def _force_stable_fingerprint(value: object) -> str:
    raw = json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def _force_memory_blocks_mutation(
    request: RepairRequest,
    mutation: dict[str, Any],
) -> bool:
    return _force_memory_blocks_mutations(request, [mutation])


def _force_memory_block_reason(
    request: RepairRequest,
    mutations: list[dict[str, Any]],
) -> str:
    """Report exact current-portfolio reservation versus executed failure.

    provider_patch remains byte-context-sensitive because the mutation targets an
    authored generator file directly. provider_bloc mutations already carry the
    exact current-byte find/replace payload in their mutation fingerprint; if
    that identical Bloc edit was executed and rejected, a Core/release/version
    drift must not make Brain publish it again unchanged.
    """
    scopes = {str(mutation.get("scope") or "") for mutation in mutations}
    if not scopes or not scopes.issubset({"provider_patch", "provider_bloc"}):
        return ""

    mutation_fp = _force_stable_fingerprint(mutations)
    context_fp = ""
    if "provider_bloc" not in scopes:
        context = request.provider_context or {}
        digests = context.get("registered_patch_sha256")
        if not isinstance(digests, dict):
            return ""
        surfaces = []
        for mutation in mutations:
            path = str(mutation.get("path") or "")
            digest = str(digests.get(path) or "").strip().casefold()
            if not path or not re.fullmatch(r"[0-9a-f]{64}", digest):
                return ""
            surfaces.append({"scope": "provider_patch", "path": path, "sha256": digest})
        context_fp = _force_stable_fingerprint(surfaces)

    for observation in request.observations or []:
        if not isinstance(observation, dict):
            continue
        source = str(observation.get("source") or "")
        if source not in {"brain-force-sandbox-memory", "brain-force-portfolio-reservation"}:
            continue
        rows = observation.get("value")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            if str(row.get("mutationFingerprint") or "").strip().casefold() != mutation_fp:
                continue
            if source == "brain-force-portfolio-reservation":
                # Same-run portfolio candidates are not failures; they are only
                # reserved so later hypotheses must be causally distinct.
                return "portfolio_reserved"
            failures = trusted_count(row.get("consecutiveFailures"))
            if (failures <= 0
                    or row.get("executionObserved") is not True
                    or row.get("materializedMutationObserved") is not True):
                # Exact executed and materialized bytes are mandatory for
                # every mutation scope; legacy patch negatives are not proof.
                continue
            # An executed child which never exercised the proposed causal
            # mechanism is not evidence that the hypothesis was disproved.
            if row.get("causalExerciseObserved") is False:
                continue
            # Old Brain memories sometimes claimed an executed failure
            # without any child bytes. Never block a viable exact mutation on
            # such ungenerated/unavailable outcomes, even with legacy True.
            outcome = str(row.get("lastOutcome") or "").strip().casefold().replace("-", "_")
            if outcome in {"profile_unavailable", "not_generated",
                           "accepted", "verified", "success"}:
                continue
            if "provider_bloc" in scopes:
                return "executed_negative_memory"
            if str(row.get("mutationContextFingerprint") or "").strip().casefold() == context_fp:
                return "executed_negative_memory"
    return ""




def _force_memory_blocks_mutations(
    request: RepairRequest,
    mutations: list[dict[str, Any]],
) -> bool:
    """Compatibility boolean for consumers enforcing either safe block."""
    return bool(_force_memory_block_reason(request, mutations))


def _deterministic_complete_line_function_units(source: str) -> list[dict[str, Any]]:
    """Extract compact named JavaScript helpers from exact current source.

    A balanced scanner owns the closing boundary so the last helper remains
    selectable even when wrapper registration statements follow it. This is
    required for provider runtimes that end with resolve and then register that
    resolver on the global object.
    """
    text = str(source or "")
    declaration = re.compile(
        r"(?m)(?:^|[\s;])((?:async\s+)?function\s+"
        r"[A-Za-z_$][A-Za-z0-9_$]*\s*\([^\r\n]*?\)\s*\{)"
    )
    starts = [match.start(1) for match in declaration.finditer(text)]
    units: list[dict[str, Any]] = []
    for index, offset in enumerate(starts, start=1):
        end = _deterministic_function_end(text, offset)
        if end <= offset:
            continue
        find = text[offset:end].strip()
        leading = len(text[offset:end]) - len(text[offset:end].lstrip())
        exact_offset = offset + leading
        if not find or len(find) > 1800:
            continue
        if text[exact_offset: exact_offset + len(find)] != find:
            continue
        units.append({
            "id": f"detline{index}",
            "kind": "function_unit",
            "source": find,
            "offset": exact_offset,
            "end_offset": exact_offset + len(find),
            "window_id": "deterministic-full-source",
        })
    return units


def _deterministic_class_text_boundary_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Return the next exact class-selector repair after a failed container fix.

    The progression is surface-neutral: exact-runtime-first requests may expose
    only provider_bloc, while older/generator-owned cases may expose
    provider_patch. The same current-byte helper is compiled on whichever
    provider-local surface the scoped FORCE request actually owns.
    """
    focus_keywords = _force_structural_focus_keywords(request)
    if not focus_keywords:
        return None
    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    if not ({"provider_patch", "provider_bloc"} & allowed):
        return None
    context = request.provider_context or {}

    source_rows: list[tuple[str, str, str]] = []
    sources = context.get("registered_patch_sources")
    if "provider_patch" in allowed and isinstance(sources, dict):
        source_rows.extend(
            ("provider_patch", str(path), str(source_raw or ""))
            for path, source_raw in sources.items()
            if str(path) and str(source_raw or "")
        )
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))

    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        # This is a deterministic local scan, not model prompt context. The
        # compact route-gap prompt intentionally exposes only two causal units,
        # but negative-memory progression must still inspect the next exact
        # provider-owned helper after the first mechanism failed.
        window_units = _force_edit_units(
            source,
            request.failure_class,
            max_chars=5000,
            max_windows=4,
            max_units=32,
            focus_keywords=focus_keywords,
        )
        units = _deterministic_complete_line_function_units(source)
        seen_units = {
            (int(unit.get("offset") or -1), str(unit.get("source") or ""))
            for unit in units
        }
        for unit in window_units:
            key = (int(unit.get("offset") or -1), str(unit.get("source") or ""))
            if key not in seen_units:
                units.append(unit)
                seen_units.add(key)

        for unit in units:
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\((?P<params>[^)]*)\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            params = [
                value.strip()
                for value in str(signature.group("params") or "").split(",")
                if value.strip()
            ]
            if len(params) < 2:
                continue
            class_param = params[1]
            if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", class_param):
                continue
            body = str(signature.group("body") or "")
            compact_body = re.sub(r"\s+", "", body)
            if (
                "starts=[]" in compact_body
                or "starts[i+1].at" in compact_body
                or "out.push({html:" in compact_body
            ):
                continue
            marker = class_param + ".replace("
            marker_at = body.find(marker)
            if marker_at < 0 or "class=" not in body:
                continue
            boundary = ')+"\\\\b'
            boundary_at = body.find(boundary, marker_at)
            if boundary_at < 0:
                continue
            replacement_body = (
                body[:boundary_at]
                + ')+"(?![-_])\\\\b'
                + body[boundary_at + len(boundary):]
            )
            candidates.append((scope, path, source, unit, replacement_body))

    if len(candidates) > 1:
        # The authored generator and exact materialized runtime can expose the
        # same helper. Collapse byte-identical semantic candidates and keep the
        # durable provider_patch surface when both are available.
        groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
        for candidate in candidates:
            key = (str(candidate[3].get("source") or ""), candidate[4])
            groups.setdefault(key, []).append(candidate)
        if len(groups) == 1:
            same = next(iter(groups.values()))
            candidates = [
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                )
            ]

    if len(candidates) != 1:
        return None
    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        return _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="class_text_boundary",
    )

def _deterministic_class_attribute_tokens_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Replace regex class-prefix matching with exact class-attribute tokens.

    This progression is current-byte-derived and provider-independent. It only
    activates for the already-proven mixed/nested class-container family, keeps
    the existing tag family and slice cap from the selected helper, and requires
    an existing local attr() helper instead of inventing a DOM/network contract.
    """
    focus_keywords = _force_structural_focus_keywords(request)
    if not focus_keywords or not _mixed_nested_class_container_evidence(request, focus_keywords):
        return None
    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    if not ({"provider_patch", "provider_bloc"} & allowed):
        return None
    context = request.provider_context or {}
    source_rows: list[tuple[str, str, str]] = []
    sources = context.get("registered_patch_sources")
    if "provider_patch" in allowed and isinstance(sources, dict):
        source_rows.extend(
            ("provider_patch", str(path), str(source_raw or ""))
            for path, source_raw in sources.items()
            if str(path) and str(source_raw or "")
        )
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))

    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        units = _deterministic_complete_line_function_units(source)
        has_attr_helper = any(
            re.match(
                r"^\s*(?:async\s+)?function\s+attr\s*\(",
                str(unit.get("source") or ""),
            )
            for unit in units
            if str(unit.get("kind") or "") == "function_unit"
        )
        if not has_attr_helper:
            continue
        window_units = _force_edit_units(
            source,
            request.failure_class,
            max_chars=5000,
            max_windows=4,
            max_units=32,
            focus_keywords=focus_keywords,
        )
        seen = {
            (int(unit.get("offset") if unit.get("offset") is not None else -1), str(unit.get("source") or ""))
            for unit in units
        }
        for unit in window_units:
            key = (
                int(unit.get("offset") if unit.get("offset") is not None else -1),
                str(unit.get("source") or ""),
            )
            if key not in seen:
                units.append(unit)
                seen.add(key)

        for unit in units:
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\((?P<params>[^)]*)\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            params = [
                value.strip()
                for value in str(signature.group("params") or "").split(",")
                if value.strip()
            ]
            if len(params) != 2 or not all(
                re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", value)
                for value in params
            ):
                continue
            html_param, class_param = params
            body = str(signature.group("body") or "")
            compact = re.sub(r"\s+", "", body)
            if (
                "starts=[]" not in compact
                or "starts[i+1].at" not in compact
                or "out.push({html:" not in compact
                or class_param + ".replace(" not in body
            ):
                continue
            tags_match = re.search(r"<\(\?:([A-Za-z0-9|]+)\)\\\\b", body)
            cap_match = re.search(r"starts\[i\]\.at\+(\d{2,6})", compact)
            if not tags_match or not cap_match:
                continue
            tags = tags_match.group(1)
            if not re.fullmatch(r"[A-Za-z0-9]+(?:\|[A-Za-z0-9]+){0,12}", tags):
                continue
            cap = max(256, min(int(cap_match.group(1)), 50000))
            replacement_body = (
                f'var re=/<(?:{tags})\\b[^>]*>/gi,starts=[],m;'
                f'while((m=re.exec({html_param}||""))!==null){{'
                'var names=attr(m[0],"class").split(/\\s+/).filter(Boolean);'
                f'if(names.indexOf({class_param})>=0)starts.push({{at:m.index,tag:m[0]}})}}'
                'var out=[];for(var i=0;i<starts.length;i++){'
                'var end=i+1<starts.length?starts[i+1].at:'
                f'Math.min(String({html_param}||"").length,starts[i].at+{cap});'
                f'out.push({{html:String({html_param}||"").slice(starts[i].at,end),tag:starts[i].tag}})}}'
                'return out'
            )
            candidates.append((scope, path, source, unit, replacement_body))

    if len(candidates) > 1:
        groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
        for candidate in candidates:
            key = (str(candidate[3].get("source") or ""), candidate[4])
            groups.setdefault(key, []).append(candidate)
        if len(groups) == 1:
            same = next(iter(groups.values()))
            candidates = [
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                )
            ]
    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        return _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="exact_class_attribute_tokens",
    )



def _deterministic_optional_format_gate_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Make a search-result media-format guard fail-open only when metadata is absent.

    Some catalogue pages retain the result card/title/href structure while the
    optional format label is absent or no longer extractable. A hard format
    guard then drops every otherwise valid identity candidate before any detail
    request is attempted. This repair is network-neutral: it preserves the
    existing movie/series check whenever a format value exists and changes no
    routes, hosts, identity threshold or terminal-media logic.
    """
    focus_keywords = _force_structural_focus_keywords(request)
    if not focus_keywords:
        return None
    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    if not ({"provider_patch", "provider_bloc"} & allowed):
        return None
    context = request.provider_context or {}
    source_rows: list[tuple[str, str, str]] = []
    sources = context.get("registered_patch_sources")
    if "provider_patch" in allowed and isinstance(sources, dict):
        source_rows.extend(
            ("provider_patch", str(path), str(source_raw or ""))
            for path, source_raw in sources.items()
            if str(path) and str(source_raw or "")
        )
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))

    tv_guard = re.compile(
        r'if\((?P<media>[A-Za-z_$][A-Za-z0-9_$]*)\.type==='
        r'(?P<quote>["\'])tv(?P=quote)&&!/series/i\.test\('
        r'(?P<format>[A-Za-z_$][A-Za-z0-9_$]*)\)\)continue;'
    )
    movie_guard = re.compile(
        r'if\((?P<media>[A-Za-z_$][A-Za-z0-9_$]*)\.type==='
        r'(?P<quote>["\'])movie(?P=quote)&&!/movies\?/i\.test\('
        r'(?P<format>[A-Za-z_$][A-Za-z0-9_$]*)\)\)continue;'
    )
    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        units = _deterministic_complete_line_function_units(source)
        for unit in units:
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\([^)]*\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            body = str(signature.group("body") or "")
            if not all(token in body for token in ("classBlocks(", "classText(", "anchors(", "scoreTitle(")):
                continue
            tv = tv_guard.search(body)
            movie = movie_guard.search(body)
            if not tv or not movie:
                continue
            if tv.group("media") != movie.group("media") or tv.group("format") != movie.group("format"):
                continue
            format_var = tv.group("format")
            if not re.search(rf"\b{re.escape(format_var)}\s*=\s*classText\(", body):
                continue
            replacement_body = body
            replacement_body = replacement_body.replace(
                tv.group(0),
                tv.group(0).replace("&&!", f"&&{format_var}&&!", 1),
                1,
            )
            replacement_body = replacement_body.replace(
                movie.group(0),
                movie.group(0).replace("&&!", f"&&{format_var}&&!", 1),
                1,
            )
            if replacement_body == body:
                continue
            candidates.append((scope, path, source, unit, replacement_body))

    if len(candidates) > 1:
        groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
        for candidate in candidates:
            key = (str(candidate[3].get("source") or ""), candidate[4])
            groups.setdefault(key, []).append(candidate)
        if len(groups) == 1:
            same = next(iter(groups.values()))
            candidates = [
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                )
            ]
    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        return _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="optional_metadata_format_gate",
    )


def _deterministic_catalog_identity_query_variants_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Retry a bounded catalogue lookup with canonical + original-title variants.

    Route-proven HTML scrapers can fail before the detail request even when the
    catalogue is live: the provider may index an original/English title while
    TMDB supplies a localized title, or a series search may reject a synthetic
    "Season N" suffix. This compiler preserves all downstream identity gates and
    terminal extraction. It only broadens the *search queries* and scores cards
    against both the canonical and original TMDB titles, with a hard six-query
    cap and the existing year/season checks.
    """
    focus_keywords = _force_structural_focus_keywords(request)
    if not focus_keywords:
        return None
    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    if not ({"provider_patch", "provider_bloc"} & allowed):
        return None
    context = request.provider_context or {}
    source_rows: list[tuple[str, str, str]] = []
    sources = context.get("registered_patch_sources")
    if "provider_patch" in allowed and isinstance(sources, dict):
        source_rows.extend(
            ("provider_patch", str(path), str(source_raw or ""))
            for path, source_raw in sources.items()
            if str(path) and str(source_raw or "")
        )
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))

    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        if not (
            ("async function meta(" in source or "function meta(" in source)
            and "function scoreTitle(" in source
            and "function classBlocks(" in source
            and "function classText(" in source
        ):
            continue
        for unit in _deterministic_complete_line_function_units(source):
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\((?P<params>[^)]*)\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            params = [
                value.strip()
                for value in str(signature.group("params") or "").split(",")
                if value.strip()
            ]
            if len(params) != 2 or not all(
                re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", value)
                for value in params
            ):
                continue
            q, meta_view = params
            body = str(signature.group("body") or "")
            required = (
                "var query=",
                "encodeURIComponent(query)",
                'classBlocks(sr.text,"movie-card")',
                'classText(card.html,"movie-card-title")',
                'classText(card.html,"movie-card-format")',
                "scoreTitle(" + meta_view + ".title,title)",
                "return await fetchText(best.url,sr.url)",
            )
            if not all(token in body for token in required):
                continue
            if "queries.length&&qi<6" in body or "original_title||raw.title" in body:
                continue
            replacement_body = (
                'var b=base();if(!b||!' + meta_view + '.title)return null;'
                'var raw=null,alt="";try{raw=await meta(' + q + ');'
                'alt=s(raw&&(' + q + '.type==="tv"?(raw.original_name||raw.name):'
                '(raw.original_title||raw.title)))}catch(_){}'
                'var names=[' + meta_view + '.title];'
                'if(alt&&norm(alt)!==norm(' + meta_view + '.title))names.push(alt);'
                'var queries=[];for(var ni=0;ni<names.length;ni++){var n=names[ni];'
                'if(' + q + '.type==="tv"){queries.push(n+" Season "+' + q + '.season);'
                'if(' + meta_view + '.year)queries.push(n+" "+' + meta_view + '.year);queries.push(n)}'
                'else{if(' + meta_view + '.year)queries.push(n+" "+' + meta_view + '.year);queries.push(n)}}'
                'var seenQ={},best=null,bestRef="";'
                'for(var qi=0;qi<queries.length&&qi<6;qi++){var query=queries[qi];'
                'if(seenQ[query])continue;seenQ[query]=1;'
                'var sr=await fetchText(b+"/?s="+encodeURIComponent(query),b+"/");if(!sr)continue;'
                'var cards=classBlocks(sr.text,"movie-card");for(var i=0;i<cards.length;i++){'
                'var card=cards[i],title=classText(card.html,"movie-card-title")||visible(card.html),'
                'format=classText(card.html,"movie-card-format"),metaText=classText(card.html,"movie-card-meta"),'
                'href=attr(card.tag,"href"),aa=anchors(card.html,sr.url);'
                'if(!href&&aa.length)href=aa[0].url;href=abs(href,sr.url);if(!href)continue;'
                'if(' + q + '.type==="tv"&&!/series/i.test(format))continue;'
                'if(' + q + '.type==="movie"&&!/movies?/i.test(format))continue;'
                'var sc=Math.max(scoreTitle(' + meta_view + '.title,title),alt?scoreTitle(alt,title):0),'
                'ym=metaText.match(/\\b(19|20)\\d{2}\\b/),y=ym?Number(ym[0]):0,w=Number(' + meta_view + '.year)||0;'
                'if(w&&y){if(y===w)sc+=0.35;else if(Math.abs(y-w)>1)sc-=0.5}'
                'if(' + q + '.type==="tv"){var sm=title.match(/(?:season\\s*|s)(\\d+)/i);'
                'if(sm&&Number(sm[1])===' + q + '.season)sc+=0.4;else if(sm)sc-=0.6}'
                'if(!best||sc>best.score){best={url:href,score:sc,title:title};bestRef=sr.url}}'
                'if(best&&best.score>=0.7)break}'
                'if(!best||best.score<0.7)return null;return await fetchText(best.url,bestRef)'
            )
            if len(replacement_body) > 1800:
                continue
            candidates.append((scope, path, source, unit, replacement_body))

    if len(candidates) > 1:
        groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
        for candidate in candidates:
            key = (str(candidate[3].get("source") or ""), candidate[4])
            groups.setdefault(key, []).append(candidate)
        if len(groups) == 1:
            same = next(iter(groups.values()))
            candidates = [
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                )
            ]
    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        return _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="catalog_identity_query_variants",
    )


def _current_observed_quality_heights(request: RepairRequest) -> list[int]:
    """Return bounded current quality dimensions from observation-only evidence."""
    heights: set[int] = set()

    def collect(value: Any, depth: int = 0) -> None:
        if depth > 5:
            return
        if isinstance(value, dict):
            for key, child in list(value.items())[:48]:
                key_norm = str(key or "").strip().casefold().replace("_", "")
                if key_norm in {
                    "qualityheights",
                    "announcedqualityheights",
                    "returnedqualityheights",
                } and isinstance(child, list):
                    for raw in child[:16]:
                        try:
                            height = int(raw or 0)
                        except (TypeError, ValueError):
                            continue
                        if 144 <= height <= 4320:
                            heights.add(height)
                else:
                    collect(child, depth + 1)
        elif isinstance(value, list):
            for child in value[:32]:
                collect(child, depth + 1)

    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    current_structure = context.get("current_structure_evidence")
    if isinstance(current_structure, dict):
        collect(current_structure)
    for observation in request.observations or []:
        if not isinstance(observation, dict):
            continue
        if str(observation.get("source") or "") not in {
            "current-provider-structure",
            "census-sharded-current",
        }:
            continue
        collect(observation.get("value"))
    return sorted(heights)


def _deterministic_source_slice_variant_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Widen one bounded upstream source slice to current observed quality count.

    This is a negative-memory progression for variant coverage. It never removes
    deadline/output guards. It only activates when current observation-only
    evidence proves more distinct quality heights than an existing small
    provider-local source/file/release slice can retain.
    """
    failure = str(request.failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {"variant_coverage_gap", "variant_coverage_truncation"}:
        return None
    observed = _current_observed_quality_heights(request)
    if len(observed) < 2:
        return None

    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    coverage = context.get("runtime_variant_coverage")
    if not isinstance(coverage, dict) or coverage.get("riskKind") != "variant-coverage-truncation":
        return None
    dimensions = {
        str(value or "").strip().casefold()
        for value in coverage.get("dimensions") or []
        if str(value or "").strip()
    }
    if "quality" not in dimensions and "source" not in dimensions:
        return None

    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    source_rows: list[tuple[str, str, str]] = []
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))
    if "provider_patch" in allowed:
        sources = context.get("registered_patch_sources")
        if isinstance(sources, dict):
            source_rows.extend(
                ("provider_patch", str(path), str(source or ""))
                for path, source in sources.items()
                if str(path) and str(source or "")
            )
    if not source_rows:
        return None

    target_count = min(16, len(observed))
    slice_cap = re.compile(
        r"(?P<prefix>\.slice\s*\(\s*0\s*,\s*)(?P<cap>[1-9]|1[0-6])(?P<suffix>\s*\))",
        re.I,
    )
    semantic = re.compile(
        r"\b(?:file|files|source|sources|release|releases|quality|qualities|resolution|stream|streams)\b"
        r"|\.(?:mkv|mp4|avi|m3u8)\b",
        re.I,
    )
    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        for unit in _deterministic_complete_line_function_units(source):
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            name_match = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)",
                unit_source,
            )
            function_name = str(name_match.group("name") if name_match else "")
            if not (
                semantic.search(unit_source)
                or re.search(r"(?:file|source|release|quality|stream)", function_name, re.I)
            ):
                continue
            matches = [
                match for match in slice_cap.finditer(unit_source)
                if int(match.group("cap")) < target_count
            ]
            if len(matches) != 1:
                continue
            match = matches[0]
            cap = int(match.group("cap"))
            if cap <= 0 or target_count <= cap:
                continue
            replacement = (
                unit_source[:match.start("cap")]
                + str(target_count)
                + unit_source[match.end("cap"):]
            )
            candidates.append((scope, path, source, unit, replacement))

    if not candidates:
        return None

    groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
    for candidate in candidates:
        key = (str(candidate[3].get("source") or ""), candidate[4])
        groups.setdefault(key, []).append(candidate)
    if len(groups) == 1:
        same = next(iter(groups.values()))
        candidates = [
            next(
                (candidate for candidate in same if candidate[0] == "provider_bloc"),
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                ),
            )
        ]
    else:
        bloc_candidates = [candidate for candidate in candidates if candidate[0] == "provider_bloc"]
        if len(bloc_candidates) == 1:
            candidates = bloc_candidates

    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        return _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="bounded_variant_enumeration_before_cap",
    )


def _deterministic_quality_diversity_source_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Prefer bounded source diversity across currently observed quality heights."""
    failure = str(request.failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {"variant_coverage_gap", "variant_coverage_truncation"}:
        return None
    observed = _current_observed_quality_heights(request)
    if len(observed) < 2:
        return None

    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    coverage = context.get("runtime_variant_coverage")
    if not isinstance(coverage, dict) or coverage.get("riskKind") != "variant-coverage-truncation":
        return None
    dimensions = {
        str(value or "").strip().casefold()
        for value in coverage.get("dimensions") or []
        if str(value or "").strip()
    }
    if "quality" not in dimensions and "source" not in dimensions:
        return None

    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    source_rows: list[tuple[str, str, str]] = []
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))
    if "provider_patch" in allowed:
        sources = context.get("registered_patch_sources")
        if isinstance(sources, dict):
            source_rows.extend(
                ("provider_patch", str(path), str(source or ""))
                for path, source in sources.items()
                if str(path) and str(source or "")
            )
    if not source_rows:
        return None

    target_count = min(16, len(observed))
    quality_alternation = "|".join(str(value) for value in sorted(observed, reverse=True))
    return_slice = re.compile(
        r"return\s+(?P<array>[A-Za-z_$][A-Za-z0-9_$]*)"
        r"\.slice\s*\(\s*0\s*,\s*(?P<cap>[1-9]|1[0-6])\s*\)\s*;?",
        re.I,
    )
    semantic = re.compile(
        r"\b(?:file|files|source|sources|release|releases|quality|qualities|resolution|stream|streams)\b"
        r"|\.(?:mkv|mp4|avi|m3u8)\b",
        re.I,
    )
    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        observed_tokens = sum(
            1
            for height in observed
            if re.search(rf"(?<!\\d){int(height)}(?!\\d)", source)
        )
        if observed_tokens < min(2, len(observed)):
            continue
        for unit in _deterministic_complete_line_function_units(source):
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            name_match = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)",
                unit_source,
            )
            function_name = str(name_match.group("name") if name_match else "")
            if not (
                semantic.search(unit_source)
                or re.search(r"(?:file|source|release|quality|stream)", function_name, re.I)
            ):
                continue
            matches = list(return_slice.finditer(unit_source))
            if len(matches) != 1:
                continue
            match = matches[0]
            cap = int(match.group("cap"))
            if cap <= 0 or cap > target_count:
                continue
            array_name = str(match.group("array") or "")
            if not array_name:
                continue
            replacement_return = (
                f'var __qv=[],__qs={{}},__qm,__qh,__qi;'
                f'for(__qi=0;__qi<{array_name}.length;__qi++){{'
                f'__qm=/(?:^|[^0-9])({quality_alternation})p(?:[^0-9]|$)/i.exec(String({array_name}[__qi]||""));'
                f'__qh=__qm?String(__qm[1]):"";'
                f'if(__qh&&!__qs[__qh]){{__qs[__qh]=1;__qv.push({array_name}[__qi])}}'
                f'}}'
                f'for(__qi=0;__qi<{array_name}.length&&__qv.length<{target_count};__qi++){{'
                f'if(__qv.indexOf({array_name}[__qi])<0)__qv.push({array_name}[__qi])'
                f'}}'
                f'return __qv.slice(0,{target_count})'
            )
            replacement = unit_source[:match.start()] + replacement_return + unit_source[match.end():]
            candidates.append((scope, path, source, unit, replacement))

    if not candidates:
        return None

    # A terminal URL extractor may contain query keys such as "?file=" and an
    # unrelated return slice, which is not evidence that it enumerates source
    # qualities. Prefer the unique candidate whose own helper identity/body is
    # closest to upstream file/source/release enumeration. This ranking is
    # provider-neutral and only resolves ambiguity between already-safe exact
    # current-byte candidates.
    if len(candidates) > 1:
        def quality_source_rank(
            candidate: tuple[str, str, str, dict[str, Any], str],
        ) -> int:
            unit_source = str(candidate[3].get("source") or "")
            name_match = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)",
                unit_source,
            )
            function_name = str(name_match.group("name") if name_match else "")
            score = 0
            if re.search(r"(?:file|source|release|quality|stream)", function_name, re.I):
                score += 4
            if re.search(r"\.(?:mkv|mp4|avi|m3u8)\b", unit_source, re.I):
                score += 2
            if sum(
                1
                for height in observed
                if re.search(rf"(?<!\\d){int(height)}(?!\\d)", unit_source)
            ) >= 2:
                score += 2
            if re.search(r"https?://|workers\.dev|[?&]file=", unit_source, re.I):
                score -= 2
            return score

        ranked = [(quality_source_rank(candidate), candidate) for candidate in candidates]
        best_score = max(score for score, _candidate in ranked)
        best = [candidate for score, candidate in ranked if score == best_score]
        if best_score > 0 and len({
            str(candidate[3].get("source") or "")
            for candidate in best
        }) == 1:
            candidates = best
        elif best_score > 0:
            # Keep duplicate provider_bloc/provider_patch views of the same
            # semantic helper for the normal exact-source grouping below.
            best_sources = {
                str(candidate[3].get("source") or "")
                for candidate in best
            }
            if len(best_sources) == 1:
                candidates = best

    groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
    for candidate in candidates:
        groups.setdefault((str(candidate[3].get("source") or ""), candidate[4]), []).append(candidate)
    if len(groups) == 1:
        same = next(iter(groups.values()))
        candidates = [
            next(
                (candidate for candidate in same if candidate[0] == "provider_bloc"),
                next((candidate for candidate in same if candidate[0] == "provider_patch"), same[0]),
            )
        ]
    else:
        bloc_candidates = [candidate for candidate in candidates if candidate[0] == "provider_bloc"]
        if len(bloc_candidates) == 1:
            candidates = bloc_candidates
    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        mutation = _deterministic_exact_function_mutation(
            request, path=path, source=source, unit=unit, replacement_body=replacement_body
        )
        mutation["family"] = "quality_stratified_variant_enumeration"
        return mutation
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="quality_stratified_variant_enumeration",
    )


def _deterministic_cross_source_round_robin_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Spread a bounded global stream budget across upstream sources.

    This post-negative-memory compiler preserves the existing bounded outer
    source loop, deadline checks and global output break. It only limits how many
    terminal rows one upstream source may contribute before traversal advances,
    preventing same-source mirrors from consuming the complete global budget.
    """
    failure = str(request.failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {"variant_coverage_gap", "variant_coverage_truncation"}:
        return None
    observed = _current_observed_quality_heights(request)
    if len(observed) < 2:
        return None
    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    coverage = context.get("runtime_variant_coverage")
    if not isinstance(coverage, dict) or coverage.get("riskKind") != "variant-coverage-truncation":
        return None
    dimensions = {
        str(value or "").strip().casefold()
        for value in coverage.get("dimensions") or []
        if str(value or "").strip()
    }
    if "quality" not in dimensions and "source" not in dimensions:
        return None

    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    source_rows: list[tuple[str, str, str]] = []
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))
    if "provider_patch" in allowed:
        sources = context.get("registered_patch_sources")
        if isinstance(sources, dict):
            source_rows.extend(
                ("provider_patch", str(path), str(source or ""))
                for path, source in sources.items()
                if str(path) and str(source or "")
            )
    if not source_rows:
        return None

    outer_prefix = re.compile(
        r"for\s*\(\s*(?:var|let)\s+(?P<outer>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*0\s*;"
        r"\s*(?P=outer)\s*<\s*(?P<sources>[A-Za-z_$][A-Za-z0-9_$]*)\.length"
        r"\s*&&\s*(?P=outer)\s*<\s*(?P<source_cap>\d+)",
        re.I,
    )
    global_break = re.compile(
        r"if\s*\(\s*(?P<out>[A-Za-z_$][A-Za-z0-9_$]*)\.length\s*>=\s*"
        r"(?P<cap>[2-9]|1[0-6])\s*\)\s*break\s*;?",
        re.I,
    )

    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        for unit in _deterministic_complete_line_function_units(source):
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\([^)]*\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            body = str(signature.group("body") or "")
            outers = list(outer_prefix.finditer(body))
            breaks = list(global_break.finditer(body))
            if len(outers) != 1 or len(breaks) != 1:
                continue
            outer = outers[0]
            breaker = breaks[0]
            source_name = str(outer.group("sources") or "")
            outer_index = str(outer.group("outer") or "")
            out_name = str(breaker.group("out") or "")
            global_cap = int(breaker.group("cap"))
            if not source_name or not outer_index or not out_name:
                continue

            call = re.compile(
                rf"(?:var|let|const)\s+(?P<result>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*"
                rf"await\s+[A-Za-z_$][A-Za-z0-9_$.]*\s*\(\s*"
                rf"{re.escape(source_name)}\s*\[\s*{re.escape(outer_index)}\s*\]",
                re.I,
            ).search(body, outer.end())
            if not call or call.start() >= breaker.start():
                continue
            result_name = str(call.group("result") or "")
            inner_re = re.compile(
                rf"for\s*\(\s*(?:var|let)\s+(?P<inner>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*0\s*;"
                rf"\s*(?P=inner)\s*<\s*{re.escape(result_name)}\.length"
                rf"(?P<extra>[^;]*)\s*;\s*(?P=inner)\+\+\s*\)",
                re.I,
            )
            inners = list(inner_re.finditer(body, call.end(), breaker.start()))
            if len(inners) != 1:
                continue
            inner = inners[0]
            inner_index = str(inner.group("inner") or "")
            extra = str(inner.group("extra") or "")
            if not inner_index or re.search(
                rf"\b{re.escape(inner_index)}\s*<\s*\d+",
                extra,
            ):
                continue
            contribution = body[inner.end():breaker.start()]
            if not re.search(
                rf"\b{re.escape(out_name)}\.push\s*\(\s*"
                rf"{re.escape(result_name)}\s*\[\s*{re.escape(inner_index)}\s*\]",
                contribution,
            ):
                continue

            diversity_target = min(global_cap, max(2, len(observed)))
            per_source_cap = max(
                1,
                (global_cap + diversity_target - 1) // diversity_target,
            )
            insertion = inner.end("extra")
            replacement_body = (
                body[:insertion]
                + f"&&{inner_index}<{per_source_cap}"
                + body[insertion:]
            )
            if replacement_body != body:
                candidates.append((scope, path, source, unit, replacement_body))

    if not candidates:
        return None
    groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
    for candidate in candidates:
        groups.setdefault(
            (str(candidate[3].get("source") or ""), candidate[4]),
            [],
        ).append(candidate)
    if len(groups) == 1:
        same = next(iter(groups.values()))
        candidates = [
            next(
                (candidate for candidate in same if candidate[0] == "provider_bloc"),
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                ),
            )
        ]
    else:
        bloc_candidates = [candidate for candidate in candidates if candidate[0] == "provider_bloc"]
        if len(bloc_candidates) == 1:
            candidates = bloc_candidates
    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        mutation = _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
        mutation["family"] = "cross_source_round_robin_before_global_cap"
        return mutation
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="cross_source_round_robin_before_global_cap",
    )



def _deterministic_quality_aware_global_stop_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Delay a global stream stop until bounded quality diversity is observed.

    This is a post-negative-memory hypothesis for runtimes where widening source
    lists, quality-stratifying one page, and source round-robin all failed.  It
    preserves the existing bounded outer source loop and deadline guard.  The
    original global quota remains the preferred stop, but traversal may continue
    up to a hard secondary aggregate cap while looking for distinct observed
    quality heights.  No route, host, identity rule, or terminal extractor is
    changed.
    """
    failure = str(request.failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {"variant_coverage_gap", "variant_coverage_truncation"}:
        return None
    observed = _current_observed_quality_heights(request)
    if len(observed) < 2:
        return None
    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    coverage = context.get("runtime_variant_coverage")
    if not isinstance(coverage, dict) or coverage.get("riskKind") != "variant-coverage-truncation":
        return None
    dimensions = {
        str(value or "").strip().casefold()
        for value in coverage.get("dimensions") or []
        if str(value or "").strip()
    }
    if "quality" not in dimensions:
        return None

    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    source_rows: list[tuple[str, str, str]] = []
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))
    if "provider_patch" in allowed:
        sources = context.get("registered_patch_sources")
        if isinstance(sources, dict):
            source_rows.extend(
                ("provider_patch", str(path), str(source or ""))
                for path, source in sources.items()
                if str(path) and str(source or "")
            )
    if not source_rows:
        return None

    outer_prefix = re.compile(
        r"for\s*\(\s*(?:var|let)\s+(?P<outer>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*0\s*;"
        r"\s*(?P=outer)\s*<\s*(?P<sources>[A-Za-z_$][A-Za-z0-9_$]*)\.length"
        r"\s*&&\s*(?P=outer)\s*<\s*(?P<source_cap>\d+)",
        re.I,
    )
    global_break = re.compile(
        r"if\s*\(\s*(?P<out>[A-Za-z_$][A-Za-z0-9_$]*)\.length\s*>=\s*"
        r"(?P<cap>[2-9]|1[0-6])\s*\)\s*break\s*;?",
        re.I,
    )

    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        for unit in _deterministic_complete_line_function_units(source):
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\([^)]*\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            body = str(signature.group("body") or "")
            outers = list(outer_prefix.finditer(body))
            breaks = list(global_break.finditer(body))
            if len(outers) != 1 or len(breaks) != 1:
                continue
            outer = outers[0]
            breaker = breaks[0]
            if breaker.start() <= outer.end():
                continue
            source_name = str(outer.group("sources") or "")
            outer_index = str(outer.group("outer") or "")
            out_name = str(breaker.group("out") or "")
            global_cap = int(breaker.group("cap"))
            source_cap = int(outer.group("source_cap"))
            if not source_name or not outer_index or not out_name or source_cap < 2:
                continue

            call = re.compile(
                rf"(?:var|let|const)\s+(?P<result>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*"
                rf"await\s+[A-Za-z_$][A-Za-z0-9_$.]*\s*\(\s*"
                rf"{re.escape(source_name)}\s*\[\s*{re.escape(outer_index)}\s*\]",
                re.I,
            ).search(body, outer.end(), breaker.start())
            if not call:
                continue
            result_name = str(call.group("result") or "")
            inner_re = re.compile(
                rf"for\s*\(\s*(?:var|let)\s+(?P<inner>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*0\s*;"
                rf"\s*(?P=inner)\s*<\s*{re.escape(result_name)}\.length"
                rf"(?P<extra>[^;]*)\s*;\s*(?P=inner)\+\+\s*\)",
                re.I,
            )
            inners = list(inner_re.finditer(body, call.end(), breaker.start()))
            if len(inners) != 1:
                continue
            inner = inners[0]
            inner_index = str(inner.group("inner") or "")
            extra = str(inner.group("extra") or "")
            if not inner_index or re.search(
                rf"\b{re.escape(out_name)}\.length\s*<\s*\d+",
                extra,
                re.I,
            ):
                continue
            contribution = body[inner.end():breaker.start()]
            if not re.search(
                rf"\b{re.escape(out_name)}\.push\s*\(\s*"
                rf"{re.escape(result_name)}\s*\[\s*{re.escape(inner_index)}\s*\]",
                contribution,
            ):
                continue

            diversity_target = min(global_cap, len(observed))
            if diversity_target < 2:
                continue
            hard_cap = min(16, max(global_cap + 1, global_cap * 2))
            heights = "|".join(str(int(value)) for value in sorted(set(observed), reverse=True))
            if not heights:
                continue

            bounded_inner = f"&&{out_name}.length<{hard_cap}"
            guard = (
                f"if({out_name}.length>={global_cap}){{"
                "var __qh={};"
                f"for(var __qi=0;__qi<{out_name}.length;__qi++){{"
                f"var __qm=/({heights})p/i.exec(String("
                f"({out_name}[__qi]&&{out_name}[__qi].quality)||"
                f"({out_name}[__qi]&&{out_name}[__qi].title)||\"\"));"
                "if(__qm)__qh[__qm[1]]=1}"
                f"if(Object.keys(__qh).length>={diversity_target}||"
                f"{out_name}.length>={hard_cap})break}}"
            )

            edits: list[tuple[int, int, str]] = [
                (inner.end("extra"), inner.end("extra"), bounded_inner),
                (breaker.start(), breaker.end(), guard),
            ]
            replacement_body = body
            for start, end, value in sorted(edits, reverse=True):
                replacement_body = replacement_body[:start] + value + replacement_body[end:]
            if replacement_body != body:
                candidates.append((scope, path, source, unit, replacement_body))

    if not candidates:
        return None
    groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
    for candidate in candidates:
        groups.setdefault(
            (str(candidate[3].get("source") or ""), candidate[4]),
            [],
        ).append(candidate)
    if len(groups) == 1:
        same = next(iter(groups.values()))
        candidates = [
            next(
                (candidate for candidate in same if candidate[0] == "provider_bloc"),
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                ),
            )
        ]
    else:
        bloc_candidates = [candidate for candidate in candidates if candidate[0] == "provider_bloc"]
        if len(bloc_candidates) == 1:
            candidates = bloc_candidates
    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        mutation = _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
        mutation["family"] = "quality_aware_global_stop"
        return mutation
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="quality_aware_global_stop",
    )

def _deterministic_bidirectional_source_frontier_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Explore the bounded source list from both ends before the global stop.

    This is a late negative-memory hypothesis for quality/source completeness
    debt. It changes only source traversal order: 0,last,1,last-1,... while
    preserving the exact source count bound, deadline guard, routes, identity,
    per-source extraction and global stream cap. It is intentionally cheaper and
    less invasive than adding concurrency when current evidence only proves that
    later sources may be starved by sequential first-N traversal.
    """
    failure = str(request.failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {"variant_coverage_gap", "variant_coverage_truncation"}:
        return None
    observed = _current_observed_quality_heights(request)
    if len(observed) < 2:
        return None
    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    coverage = context.get("runtime_variant_coverage")
    if not isinstance(coverage, dict) or coverage.get("riskKind") != "variant-coverage-truncation":
        return None
    dimensions = {
        str(value or "").strip().casefold()
        for value in coverage.get("dimensions") or []
        if str(value or "").strip()
    }
    if not (dimensions & {"quality", "source"}):
        return None

    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    source_rows: list[tuple[str, str, str]] = []
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))
    if "provider_patch" in allowed:
        sources = context.get("registered_patch_sources")
        if isinstance(sources, dict):
            source_rows.extend(
                ("provider_patch", str(path), str(source or ""))
                for path, source in sources.items()
                if str(path) and str(source or "")
            )
    if not source_rows:
        return None

    outer_loop = re.compile(
        r"for\s*\(\s*(?:var|let)\s+(?P<outer>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*0\s*;"
        r"\s*(?P=outer)\s*<\s*(?P<sources>[A-Za-z_$][A-Za-z0-9_$]*)\.length"
        r"\s*&&\s*(?P=outer)\s*<\s*(?P<source_cap>\d+)(?P<extra>[^;]{0,180}?)"
        r";\s*(?P=outer)\+\+\s*\)\s*\{",
        re.I,
    )
    global_break = re.compile(
        r"if\s*\(\s*[A-Za-z_$][A-Za-z0-9_$]*\.length\s*>=\s*(?:[2-9]|1[0-6])\s*\)\s*break\s*;?",
        re.I,
    )

    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        for unit in _deterministic_complete_line_function_units(source):
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\([^)]*\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            body = str(signature.group("body") or "")
            outers = list(outer_loop.finditer(body))
            breaks = list(global_break.finditer(body))
            if len(outers) != 1 or len(breaks) != 1:
                continue
            outer = outers[0]
            breaker = breaks[0]
            if breaker.start() <= outer.end():
                continue
            outer_index = str(outer.group("outer") or "")
            source_name = str(outer.group("sources") or "")
            source_cap = int(outer.group("source_cap") or 0)
            if not outer_index or not source_name or source_cap < 2:
                continue
            source_expr = re.compile(
                rf"(?P<expr>{re.escape(source_name)}\s*\[\s*{re.escape(outer_index)}\s*\])"
            )
            call = re.compile(
                rf"await\s+[A-Za-z_$][A-Za-z0-9_$.]*\s*\([^)]*"
                rf"(?P<expr>{re.escape(source_name)}\s*\[\s*{re.escape(outer_index)}\s*\])",
                re.I,
            ).search(body, outer.end(), breaker.start())
            if not call:
                continue
            if source_expr.search(str(call.group(0) or "")) is None:
                continue
            frontier = (
                f"{source_name}[({outer_index}%2===0)?Math.floor({outer_index}/2):"
                f"({source_name}.length-1-Math.floor({outer_index}/2))]"
            )
            replacement_body = (
                body[:call.start("expr")]
                + frontier
                + body[call.end("expr"):]
            )
            if replacement_body != body:
                candidates.append((scope, path, source, unit, replacement_body))

    if not candidates:
        return None
    groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
    for candidate in candidates:
        groups.setdefault(
            (str(candidate[3].get("source") or ""), candidate[4]),
            [],
        ).append(candidate)
    if len(groups) == 1:
        same = next(iter(groups.values()))
        candidates = [
            next(
                (candidate for candidate in same if candidate[0] == "provider_bloc"),
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                ),
            )
        ]
    else:
        bloc_candidates = [candidate for candidate in candidates if candidate[0] == "provider_bloc"]
        if len(bloc_candidates) == 1:
            candidates = bloc_candidates
    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        mutation = _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
        mutation["family"] = "bidirectional_source_frontier_before_global_cap"
        return mutation
    return _deterministic_exact_bloc_function_mutation(
        request,
        source=source,
        unit=unit,
        replacement_body=replacement_body,
        family="bidirectional_source_frontier_before_global_cap",
    )


def _deterministic_variant_coverage_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Defer a premature global stream quota until bounded variant enumeration completes.

    This compiler is deliberately fail-closed. It activates only for current
    high-risk variant-coverage evidence and only when the quota break sits inside
    a loop that already has its own explicit numeric iteration bound. Removing
    the quota break therefore cannot make traversal unbounded.
    """
    failure = str(request.failure_class or "").strip().casefold().replace("-", "_")
    if failure not in {"variant_coverage_gap", "variant_coverage_truncation"}:
        return None
    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    coverage = context.get("runtime_variant_coverage")
    if not isinstance(coverage, dict) or coverage.get("risk") != "high":
        return None
    if coverage.get("riskKind") != "variant-coverage-truncation":
        return None

    allowed = {
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
    }
    source_rows: list[tuple[str, str, str]] = []
    if "provider_bloc" in allowed:
        runtime_source = str(
            context.get("preferredRuntimeMutationSource")
            or context.get("runtimeMutationSource")
            or ""
        )
        if runtime_source:
            source_rows.append(("provider_bloc", "", runtime_source))
    if "provider_patch" in allowed:
        sources = context.get("registered_patch_sources")
        if isinstance(sources, dict):
            source_rows.extend(
                ("provider_patch", str(path), str(source or ""))
                for path, source in sources.items()
                if str(path) and str(source or "")
            )
    if not source_rows:
        return None

    quota_break = re.compile(
        r"if\s*\(\s*out\.length\s*>=\s*(?:\d+|[A-Za-z_$][A-Za-z0-9_$.]*)\s*\)\s*break\s*;?",
        re.I,
    )
    bounded_loop = re.compile(
        r"for\s*\((?P<header>.{1,280}?)\)\s*\{",
        re.I | re.S,
    )
    numeric_bound = re.compile(r"(?:^|[^A-Za-z0-9_$])\w+\s*<=?\s*\d+\b")
    length_guard = re.compile(
        r"\b(?P<index>[A-Za-z_$][A-Za-z0-9_$]*)\s*<\s*"
        r"[A-Za-z_$][A-Za-z0-9_$.[\]]*\.length\b",
        re.I,
    )
    output_header_cap = re.compile(
        r"(?P<prefix>out\.length\s*<\s*)(?P<cap>\d+)\b",
        re.I,
    )

    candidates: list[tuple[str, str, str, dict[str, Any], str]] = []
    for scope, path, source in source_rows:
        for unit in _deterministic_complete_line_function_units(source):
            if str(unit.get("kind") or "") != "function_unit":
                continue
            unit_source = str(unit.get("source") or "")
            signature = re.match(
                r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                r"\s*\([^)]*\)\s*\{(?P<body>.*)\}\s*$",
                unit_source,
            )
            if not signature:
                continue
            body = str(signature.group("body") or "")
            breaks = list(quota_break.finditer(body))
            break_candidate_added = False
            for break_match in breaks:
                prior_loops = [
                    match
                    for match in bounded_loop.finditer(body[:break_match.start()])
                    if numeric_bound.search(str(match.group("header") or ""))
                ]
                if not prior_loops:
                    continue
                loop_match = prior_loops[-1]
                header = str(loop_match.group("header") or "")
                if ".length" not in header:
                    continue
                replacement_body = body[:break_match.start()] + body[break_match.end():]
                if replacement_body == body or header not in replacement_body:
                    continue
                candidates.append((scope, path, source, unit, replacement_body))
                break_candidate_added = True
                break
            if break_candidate_added:
                continue

            # Some current provider runtimes truncate fan-out directly in loop
            # headers rather than through an explicit quota break, e.g.
            #   i<players.length&&i<8
            # plus an inner out.length<8 guard.  Only touch functions that
            # actually delegate player resolution to the shared media crawler.
            # Keep both traversal and output explicitly bounded while aligning
            # them with a bounded 16-player / 32-aggregate-stream envelope.
            # The shared crawler remains independently bounded per player; the
            # wider aggregate cap preserves providers where a small number of
            # servers each expose many legitimate quality/source variants.
            if "_crawlDirectMedia" not in body:
                continue
            edits: list[tuple[int, int, str]] = []
            for loop_match in bounded_loop.finditer(body):
                header = str(loop_match.group("header") or "")
                guard = length_guard.search(header)
                if not guard:
                    continue
                index_name = str(guard.group("index") or "")
                if not index_name:
                    continue
                iterator_cap = re.compile(
                    rf"(?P<prefix>\b{re.escape(index_name)}\s*<\s*)(?P<cap>\d+)\b",
                    re.I,
                )
                iterator_matches = [
                    match
                    for match in iterator_cap.finditer(header)
                    if 4 <= int(match.group("cap")) < 16
                ]
                output_matches = [
                    match
                    for match in output_header_cap.finditer(header)
                    if 4 <= int(match.group("cap")) < 32
                ]
                next_header = header
                for match in reversed(output_matches):
                    next_header = (
                        next_header[:match.start("cap")]
                        + "32"
                        + next_header[match.end("cap"):]
                    )
                for match in reversed(iterator_matches):
                    next_header = (
                        next_header[:match.start("cap")]
                        + "16"
                        + next_header[match.end("cap"):]
                    )
                if next_header == header:
                    continue
                header_start = loop_match.start("header")
                header_end = loop_match.end("header")
                edits.append((header_start, header_end, next_header))
            if not edits:
                continue
            replacement_body = body
            for start, end, next_header in reversed(edits):
                replacement_body = replacement_body[:start] + next_header + replacement_body[end:]
            if replacement_body != body:
                candidates.append((scope, path, source, unit, replacement_body))

    if not candidates:
        return None

    # A runtime may contain both an upstream catalogue/search quota and a
    # terminal player/media fan-out quota. When current variant debt explicitly
    # involves player/server/source dimensions, the terminal crawler is the
    # causal surface: widening a search result cap cannot recover variants that
    # were already announced but not returned. Prefer one unique terminal
    # _crawlDirectMedia candidate before treating those independent caps as
    # ambiguous. Keep fail-closed behavior if several terminal candidates exist.
    dimensions = {
        str(value or "").strip().casefold()
        for value in coverage.get("dimensions") or []
        if str(value or "").strip()
    }
    if len(candidates) > 1 and dimensions & {"player", "server", "source"}:
        terminal_candidates = [
            candidate
            for candidate in candidates
            if "_crawlDirectMedia" in str(candidate[3].get("source") or "")
        ]
        if terminal_candidates:
            terminal_groups: dict[
                tuple[str, str],
                list[tuple[str, str, str, dict[str, Any], str]],
            ] = {}
            for candidate in terminal_candidates:
                key = (str(candidate[3].get("source") or ""), candidate[4])
                terminal_groups.setdefault(key, []).append(candidate)
            if len(terminal_groups) == 1:
                same = next(iter(terminal_groups.values()))
                candidates = [
                    next(
                        (candidate for candidate in same if candidate[0] == "provider_bloc"),
                        next(
                            (candidate for candidate in same if candidate[0] == "provider_patch"),
                            same[0],
                        ),
                    )
                ]

    groups: dict[tuple[str, str], list[tuple[str, str, str, dict[str, Any], str]]] = {}
    for candidate in candidates:
        key = (str(candidate[3].get("source") or ""), candidate[4])
        groups.setdefault(key, []).append(candidate)
    if len(groups) == 1:
        same = next(iter(groups.values()))
        candidates = [
            next(
                (candidate for candidate in same if candidate[0] == "provider_bloc"),
                next(
                    (candidate for candidate in same if candidate[0] == "provider_patch"),
                    same[0],
                ),
            )
        ]
    else:
        bloc_candidates = [candidate for candidate in candidates if candidate[0] == "provider_bloc"]
        if len(bloc_candidates) == 1:
            candidates = bloc_candidates

    if len(candidates) != 1:
        return None

    scope, path, source, unit, replacement_body = candidates[0]
    if scope == "provider_patch":
        mutation = _deterministic_exact_function_mutation(
            request,
            path=path,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
        )
    else:
        mutation = _deterministic_exact_bloc_function_mutation(
            request,
            source=source,
            unit=unit,
            replacement_body=replacement_body,
            family="bounded_variant_enumeration_before_cap",
        )

    if not _force_memory_blocks_mutation(request, mutation):
        return mutation

    print(
        "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
        f"provider={request.provider_id} scope={mutation.get('scope')} "
        "reason=executed-negative-memory mechanism=bounded_variant_enumeration_before_cap",
        flush=True,
    )
    next_mutation = _deterministic_source_slice_variant_mutation(
        request,
        mutation_policy,
    )
    if not isinstance(next_mutation, dict):
        print(
            "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
            f"provider={request.provider_id} mechanism=bounded_source_slice_by_observed_quality",
            flush=True,
        )
        return None
    if _force_memory_blocks_mutation(request, next_mutation):
        print(
            "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
            f"provider={request.provider_id} scope={next_mutation.get('scope')} "
            "reason=executed-negative-memory mechanism=bounded_source_slice_by_observed_quality",
            flush=True,
        )
        quality_mutation = _deterministic_quality_diversity_source_mutation(request, mutation_policy)
        if not isinstance(quality_mutation, dict):
            return None
        if _force_memory_blocks_mutation(request, quality_mutation):
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                f"provider={request.provider_id} scope={quality_mutation.get('scope')} "
                "reason=executed-negative-memory mechanism=quality_stratified_variant_enumeration",
                flush=True,
            )
            round_robin = _deterministic_cross_source_round_robin_mutation(
                request,
                mutation_policy,
            )
            if not isinstance(round_robin, dict):
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
                    f"provider={request.provider_id} "
                    "mechanism=cross_source_round_robin_before_global_cap",
                    flush=True,
                )
                return None
            if _force_memory_blocks_mutation(request, round_robin):
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                    f"provider={request.provider_id} scope={round_robin.get('scope')} "
                    "reason=executed-negative-memory "
                    "mechanism=cross_source_round_robin_before_global_cap",
                    flush=True,
                )
                quality_stop = _deterministic_quality_aware_global_stop_mutation(
                    request,
                    mutation_policy,
                )
                if not isinstance(quality_stop, dict):
                    print(
                        "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
                        f"provider={request.provider_id} mechanism=quality_aware_global_stop",
                        flush=True,
                    )
                    return None
                if _force_memory_blocks_mutation(request, quality_stop):
                    print(
                        "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                        f"provider={request.provider_id} scope={quality_stop.get('scope')} "
                        "reason=executed-negative-memory mechanism=quality_aware_global_stop",
                        flush=True,
                    )
                    frontier = _deterministic_bidirectional_source_frontier_mutation(
                        request,
                        mutation_policy,
                    )
                    if not isinstance(frontier, dict):
                        print(
                            "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
                            f"provider={request.provider_id} "
                            "mechanism=bidirectional_source_frontier_before_global_cap",
                            flush=True,
                        )
                        return None
                    if _force_memory_blocks_mutation(request, frontier):
                        print(
                            "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                            f"provider={request.provider_id} scope={frontier.get('scope')} "
                            "reason=executed-negative-memory "
                            "mechanism=bidirectional_source_frontier_before_global_cap",
                            flush=True,
                        )
                        return None
                    print(
                        "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT "
                        f"provider={request.provider_id} "
                        "mechanism=bidirectional_source_frontier_before_global_cap "
                        f"observed_qualities={len(_current_observed_quality_heights(request))}",
                        flush=True,
                    )
                    return frontier
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT "
                    f"provider={request.provider_id} mechanism=quality_aware_global_stop "
                    f"observed_qualities={len(_current_observed_quality_heights(request))}",
                    flush=True,
                )
                return quality_stop
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT "
                f"provider={request.provider_id} "
                "mechanism=cross_source_round_robin_before_global_cap "
                f"observed_qualities={len(_current_observed_quality_heights(request))}",
                flush=True,
            )
            return round_robin
        print(
            "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT "
            f"provider={request.provider_id} mechanism=quality_stratified_variant_enumeration "
            f"observed_qualities={len(_current_observed_quality_heights(request))}",
            flush=True,
        )
        return quality_mutation
    print(
        "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT "
        f"provider={request.provider_id} mechanism=bounded_source_slice_by_observed_quality "
        f"observed_qualities={len(_current_observed_quality_heights(request))}",
        flush=True,
    )
    return next_mutation


def _deterministic_structural_force_mutation(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Synthesize one exact class-token boundary repair from current evidence.

    This is deliberately narrow. It activates only when current targeted
    structural evidence proves an exact class token also has token-child
    siblings, and only when the focused editable surface contains exactly one
    complete function using the known escaped-class boundary form. Network
    facts, routes and provider-specific literals are never invented.
    """
    focus_keywords = _force_structural_focus_keywords(request)
    if not focus_keywords:
        return None
    allowed = [
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or request.allowed_mutations or []
        if str(scope) in {"provider_patch", "provider_bloc"}
    ]
    if not allowed:
        return None

    context = request.provider_context or {}
    mixed_nested_class_container = _mixed_nested_class_container_evidence(
        request,
        focus_keywords,
    )
    candidates: list[tuple[str, str, str, dict[str, Any]]] = []
    edit_kwargs = _force_window_kwargs_for_request(request)
    for scope in allowed:
        if scope == "provider_patch":
            sources = context.get("registered_patch_sources")
            if not isinstance(sources, dict):
                continue
            source_rows = [
                (str(path), str(source or ""))
                for path, source in sources.items()
                if str(path) and str(source or "")
            ]
        else:
            source = str(
                context.get("preferredRuntimeMutationSource")
                or context.get("runtimeMutationSource")
                or ""
            )
            source_rows = [("", source)] if source else []

        for path, source in source_rows:
            units = _force_edit_units(
                source,
                request.failure_class,
                focus_keywords=focus_keywords,
                **edit_kwargs,
            )
            for unit in units:
                if str(unit.get("kind") or "") != "function_unit":
                    continue
                unit_source = str(unit.get("source") or "")
                old_boundary = '\\\\b"+esc+"\\\\b'
                if unit_source.count(old_boundary) != 1:
                    continue
                match = re.match(
                    r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
                    r"\s*\([^)]*\)\s*\{(?P<body>.*)\}\s*$",
                    unit_source,
                )
                if not match:
                    continue
                candidates.append((scope, path, source, unit))

    if mixed_nested_class_container and len(candidates) != 1:
        structural_candidates = [
            candidate
            for candidate in candidates
            if (
                "starts=[]" in str(candidate[3].get("source") or "")
                and "starts[i+1].at" in str(candidate[3].get("source") or "")
            )
        ]
        if len(structural_candidates) == 1:
            candidates = structural_candidates
        elif structural_candidates:
            # The same authored runtime helper can be visible twice: once in
            # its durable registered provider_patch source and once in the
            # materialized provider_bloc bytes. This is not semantic
            # ambiguity. Prefer the durable registered patch authority; keep
            # provider_bloc only as a fallback when no patch-owned match exists.
            patch_candidates = [
                candidate
                for candidate in structural_candidates
                if candidate[0] == "provider_patch"
            ]
            if len(patch_candidates) == 1:
                candidates = patch_candidates
            else:
                # Collapse byte-identical duplicates before failing closed.
                deduped: list[tuple[str, str, str, dict[str, Any]]] = []
                seen_units: set[str] = set()
                for candidate in structural_candidates:
                    unit_source = str(candidate[3].get("source") or "")
                    if unit_source in seen_units:
                        continue
                    seen_units.add(unit_source)
                    deduped.append(candidate)
                if len(deduped) == 1:
                    candidates = deduped

    if len(candidates) != 1:
        return None

    scope, path, _source, unit = candidates[0]
    unit_source = str(unit.get("source") or "")
    match = re.match(
        r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
        r"\s*\([^)]*\)\s*\{(?P<body>.*)\}\s*$",
        unit_source,
    )
    if not match:
        return None
    body = str(match.group("body") or "")
    old_boundary = '\\\\b"+esc+"\\\\b'
    new_boundary = '\\\\b"+esc+"(?![-_])\\\\b'
    if body.count(old_boundary) != 1:
        return None

    mechanism = "exact_class_token_boundary"
    replacement_body = body.replace(old_boundary, new_boundary, 1)
    if mixed_nested_class_container:
        signature = re.match(
            r"(?s)^\s*(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*"
            r"\s*\((?P<params>[^)]*)\)\s*\{.*\}\s*$",
            unit_source,
        )
        params = [
            value.strip()
            for value in str(signature.group("params") if signature else "").split(",")
            if value.strip()
        ]
        if (
            len(params) == 2
            and all(re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", value) for value in params)
            and "starts=[]" in body
            and "starts[i+1].at" in body
        ):
            html_param, class_param = params
            replacement_body = (
                "var src=String(" + html_param + '||""),esc=String(' + class_param
                + r'||"").replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&"),'
                + r're=new RegExp("<(div|article|li|a)\\b[^>]*class=[\\x22\\x27][^\\x22\\x27]*\\b"+esc+"(?![-_])\\b[^\\x22\\x27]*[\\x22\\x27][^>]*>","gi"),out=[],m;'
                + r'while((m=re.exec(src))!==null){var name=String(m[1]||"").toLowerCase(),start=m.index,end=Math.min(src.length,re.lastIndex+12000),depth=1,closeRe=new RegExp("<\\/?"+name+"\\b[^>]*>","gi"),cm;closeRe.lastIndex=re.lastIndex;while(depth&&(cm=closeRe.exec(src))!==null){if(cm[0].slice(0,2)==="</")depth--;else if(cm[0].trim().slice(-2)!=="/>")depth++;if(!depth){end=closeRe.lastIndex;break}}out.push({html:src.slice(start,end),tag:m[0]});re.lastIndex=Math.max(re.lastIndex,end)}return out'
            )
            mechanism = "balanced_class_container"

    edit: dict[str, Any] = {
        "scope": scope,
        "unit_id": str(unit.get("id") or ""),
        "replace": replacement_body,
    }
    if scope == "provider_patch":
        edit["path"] = path
    else:
        edit["family"] = mechanism
    mutation = _compact_edit_to_mutation(request, edit)
    if not isinstance(mutation, dict):
        return None
    if _force_memory_blocks_mutation(request, mutation):
        print(
            "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
            f"provider={request.provider_id} scope={mutation.get('scope')} reason=executed-negative-memory",
            flush=True,
        )
        try:
            next_mutation = _deterministic_class_text_boundary_mutation(
                request,
                mutation_policy,
            )
        except ValueError as exc:
            detail = re.sub(r"\s+", " ", str(exc or "ValueError")).strip()[:280]
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_ERROR "
                f"provider={request.provider_id} mechanism=class_text_boundary "
                f"error=ValueError detail={detail}",
                flush=True,
            )
            raise
        class_text_blocked = False
        if isinstance(next_mutation, dict):
            if _force_memory_blocks_mutation(request, next_mutation):
                class_text_blocked = True
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                    f"provider={request.provider_id} scope={next_mutation.get('scope')} "
                    "reason=executed-negative-memory mechanism=class_text_boundary",
                    flush=True,
                )
            else:
                return next_mutation
        else:
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
                f"provider={request.provider_id} mechanism=class_text_boundary",
                flush=True,
            )

        try:
            token_mutation = _deterministic_class_attribute_tokens_mutation(
                request,
                mutation_policy,
            )
        except ValueError as exc:
            detail = re.sub(r"\s+", " ", str(exc or "ValueError")).strip()[:280]
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_ERROR "
                f"provider={request.provider_id} mechanism=exact_class_attribute_tokens "
                f"error=ValueError detail={detail}",
                flush=True,
            )
            raise
        if isinstance(token_mutation, dict):
            if _force_memory_blocks_mutation(request, token_mutation):
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                    f"provider={request.provider_id} scope={token_mutation.get('scope')} "
                    "reason=executed-negative-memory mechanism=exact_class_attribute_tokens",
                    flush=True,
                )
            else:
                return token_mutation
        else:
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
                f"provider={request.provider_id} mechanism=exact_class_attribute_tokens "
                f"after_class_text_blocked={str(class_text_blocked).lower()}",
                flush=True,
            )

        try:
            format_gate_mutation = _deterministic_optional_format_gate_mutation(
                request,
                mutation_policy,
            )
        except ValueError as exc:
            detail = re.sub(r"\s+", " ", str(exc or "ValueError")).strip()[:280]
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_ERROR "
                f"provider={request.provider_id} mechanism=optional_metadata_format_gate "
                f"error=ValueError detail={detail}",
                flush=True,
            )
            raise
        if isinstance(format_gate_mutation, dict):
            if _force_memory_blocks_mutation(request, format_gate_mutation):
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                    f"provider={request.provider_id} scope={format_gate_mutation.get('scope')} "
                    "reason=executed-negative-memory mechanism=optional_metadata_format_gate",
                    flush=True,
                )
            else:
                return format_gate_mutation
        else:
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
                f"provider={request.provider_id} mechanism=optional_metadata_format_gate",
                flush=True,
            )

        try:
            query_mutation = _deterministic_catalog_identity_query_variants_mutation(
                request,
                mutation_policy,
            )
        except ValueError as exc:
            detail = re.sub(r"\s+", " ", str(exc or "ValueError")).strip()[:280]
            print(
                "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_ERROR "
                f"provider={request.provider_id} mechanism=catalog_identity_query_variants "
                f"error=ValueError detail={detail}",
                flush=True,
            )
            raise
        if isinstance(query_mutation, dict):
            if _force_memory_blocks_mutation(request, query_mutation):
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_BLOCKED "
                    f"provider={request.provider_id} scope={query_mutation.get('scope')} "
                    "reason=executed-negative-memory mechanism=catalog_identity_query_variants",
                    flush=True,
                )
                return None
            return query_mutation
        print(
            "FIELD_BRAIN_FORCE_DETERMINISTIC_NEXT_MISSING "
            f"provider={request.provider_id} mechanism=catalog_identity_query_variants",
            flush=True,
        )
        return None
    return mutation


def _compact_wire_schema_for(
    request: RepairRequest,
    mutation_policy: dict[str, Any],
    *,
    focus_keywords: tuple[str, ...] = (),
) -> dict[str, Any]:
    allowed = [
        str(scope)
        for scope in mutation_policy.get("allowed_scopes") or []
        if str(scope) in {"provider_data", "provider_patch", "provider_bloc", "provider_js"}
    ]
    context = request.provider_context or {}
    selected_focus = tuple(focus_keywords) or _force_structural_focus_keywords(request)
    variants: list[dict[str, Any]] = []
    for scope in allowed:
        if scope == "provider_bloc":
            # Match build_force_prompt_payload and _compact_edit_to_mutation:
            # the preferred runtime template can differ from the fallback.
            source = str(
                context.get("preferredRuntimeMutationSource")
                or context.get("runtimeMutationSource")
                or ""
            )
            units = _force_edit_units(
                source,
                request.failure_class,
                focus_keywords=selected_focus,
                **_force_window_kwargs_for_request(request),
            )
            unit_ids = [str(row.get("id")) for row in selectable_force_units(request, units)
                        if str(row.get("id") or "")]
            if not unit_ids:
                continue
            variants.append({
                "type": "object",
                "additionalProperties": False,
                "required": ["scope", "family", "unit_id", "replace"],
                "properties": {
                    "scope": {"type": "string", "enum": ["provider_bloc"]},
                    "family": {"type": "string", "minLength": 3, "maxLength": 49, "pattern": "^[a-z][a-z0-9_]{2,48}$"},
                    "unit_id": {"type": "string", "enum": unit_ids},
                    "replace": {"type": "string", "maxLength": 1200},
                },
            })
            continue
        if scope in {"provider_patch", "provider_js"}:
            if scope == "provider_patch":
                sources = context.get("registered_patch_sources")
                paths = [str(path) for path in (sources or {}).keys()] if isinstance(sources, dict) else []
                path_schema: dict[str, Any] = {
                    "type": "string",
                    "enum": paths[:1],
                } if paths else {"type": "string", "maxLength": 240}
            else:
                path_schema = {
                    "type": "string",
                    "enum": [f"engine_v2/providers/{request.provider_id}.mjs"],
                }
            if scope == "provider_patch":
                source = str(next(iter((context.get("registered_patch_sources") or {}).values()), ""))
            else:
                source = str(context.get("authored_module") or "")
            units = _force_edit_units(
                source,
                request.failure_class,
                focus_keywords=selected_focus,
                **_force_window_kwargs_for_request(request),
            )
            unit_ids = [str(row.get("id")) for row in selectable_force_units(request, units)
                        if str(row.get("id") or "")]
            if not unit_ids:
                continue
            variants.append({
                "type": "object",
                "additionalProperties": False,
                "required": ["scope", "path", "unit_id", "replace"],
                "properties": {
                    "scope": {"type": "string", "enum": [scope]},
                    "path": path_schema,
                    "unit_id": {"type": "string", "enum": unit_ids},
                    "replace": {"type": "string", "maxLength": 1800},
                },
            })
            continue
        variants.append({
            "type": "object",
            "additionalProperties": False,
            "required": ["scope", "operation", "path"],
            "properties": {
                "scope": {"type": "string", "enum": ["provider_data"]},
                "operation": {"type": "string", "enum": ["set", "delete", "append"]},
                "path": {"type": "string", "maxLength": 240},
                "value": {},
            },
        })
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["edit", "abstain_reason"],
        "properties": {
            "edit": {"anyOf": [*variants, {"type": "null"}]},
            "abstain_reason": {"type": "string", "maxLength": 180},
        },
    }


def _force_mutation_mechanism(mutation: dict[str, Any] | None) -> str:
    if not isinstance(mutation, dict):
        return ""
    family = str(mutation.get("family") or "").strip().casefold().replace("_", "-")
    if family:
        return family
    diff = str(mutation.get("diff") or "")
    if "closeRe=" in diff:
        return "balanced-class-container"
    if "function classText" in diff and "(?![-_])" in diff:
        return "exact-class-text-token-boundary"
    if "(?![-_])" in diff:
        return "exact-class-token-boundary"
    if "/series/i.test(" in diff and "/movies?/i.test(" in diff and "&&!" in diff:
        return "optional-metadata-format-gate"
    if "queries.length&&qi<6" in diff and "original_title||raw.title" in diff:
        return "catalog-identity-query-variants"
    if "out.length" in diff and "break" in diff:
        return "bounded-variant-enumeration-before-cap"
    return ""


class BrainPlanner:
    def __init__(
        self,
        backend: ModelBackend,
        store: ExperienceStore | None = None,
        documents: DocumentStore | None = None,
    ):
        self.backend = backend
        self.store = store or ExperienceStore([])
        self.documents = documents or DocumentStore([])

    def plan_deterministic_force(
        self,
        request: RepairRequest,
        *,
        expected_mechanism: str = "",
    ) -> RepairProposal | None:
        experiences = self.store.search(request.to_dict(), limit=6)
        causal_prior = build_causal_prior(request, experiences)
        mutation_policy = dict(build_mutation_policy(request, causal_prior))
        mutation = _deterministic_variant_coverage_mutation(request, mutation_policy)
        if not isinstance(mutation, dict):
            mutation = _deterministic_structural_force_mutation(request, mutation_policy)
        if not isinstance(mutation, dict):
            return None
        mechanism = _force_mutation_mechanism(mutation)
        expected = str(expected_mechanism or "").strip().casefold().replace("_", "-")
        if expected and mechanism != expected:
            return None
        print(
            "FIELD_BRAIN_FORCE_FAMILY_REPLAY "
            f"provider={request.provider_id} mechanism={mechanism or 'unknown'} "
            f"scope={mutation.get('scope')}",
            flush=True,
        )
        return RepairProposal(
            provider_id=request.provider_id,
            diagnosis="validated repair-family mechanism recompiled on exact current provider bytes",
            strategy=mechanism or str(causal_prior.get("strategy_prior") or "provider_local_repair"),
            confidence=max(0.0, min(1.0, float(causal_prior.get("confidence") or 0.0))),
            target_layer=str(causal_prior.get("target_layer") or "provider"),
            evidence=["sandbox-validated repair-family mechanism; current bytes recompiled independently"],
            mutations=[mutation],
            experiment={},
            tests=[],
            abstain=False,
            abstain_reason="",
        )

    def _prepare(
        self,
        request: RepairRequest,
        *,
        compact_force: bool = False,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any], dict[str, Any], str]:
        query = request.to_dict()
        experiences = self.store.search(query, limit=6)
        documents = self.documents.search(query, limit=4)
        if compact_force:
            # A provider-specific FORCE mutation must not receive an unrelated
            # old private chat, even if a sparse DocumentStore would rank it
            # among the general top four. Advisor retrieval is unchanged.
            provider_token = str(request.provider_id or "").strip().casefold()
            documents = [
                row for row in documents
                if row.get("private_memory") is not True
                or (
                    row.get("proof_authority") is False
                    and bool(re.search(
                        r"(?<![a-z0-9])" + re.escape(provider_token)
                        + r"(?![a-z0-9])",
                        str(row.get("heading") or "") + "\n"
                        + str(row.get("text") or ""),
                        flags=re.I,
                    ))
                )
            ]
            # Ordinary top-4 lexical hits can be crowded by MEMORY.md, census
            # and technical docs. Reserve one *provider-specific* old-chat
            # RAG hit if the ephemeral private corpus is present. Never treat
            # chat text as current execution evidence or proof authority.
            private_hits = self.documents.search(
                query, limit=1, private_only=True
            )
            if private_hits and not any(
                row.get("document_id") == private_hits[0].get("document_id")
                for row in documents
            ):
                documents.append(private_hits[0])
        causal_prior = build_causal_prior(request, experiences)
        mutation_policy = dict(build_mutation_policy(request, causal_prior))
        strategy = str(causal_prior.get("strategy_prior") or "")
        layer = str(causal_prior.get("target_layer") or "unknown")
        mutation_policy["required_tests"] = recommended_tests(
            strategy,
            target_layer=layer,
            mutation_policy=mutation_policy,
        )
        # Compact FORCE has its own purpose-built, source-window-bound prompt.
        # Building the generic advisor prompt here first is both unnecessary
        # (it gets thrown away in _generate) and dangerous: its 7600-character
        # cap rejects large current-provider structures before FORCE can run.
        # Retain RAG, prior and mutation policy; skip only the unused prompt.
        if compact_force:
            # Keep the six causally relevant history rows *and* the most
            # recent exact-executed negative mechanism for this provider.
            # A zero-gain replay must not be crowded out by a larger corpus
            # of successful historical strategies or different providers.
            # These are bounded, non-authoritative hints only.
            selected = {str(row.get("experience_id") or "") for row in experiences}
            for row in self.store.same_provider_structured_priors(
                request.provider_id, limit=1
            ):
                identity = str(row.get("experience_id") or "")
                if not identity or identity not in selected:
                    experiences.append(row)
                    selected.add(identity)
            for row in self.store.same_provider_executed_negatives(
                request.provider_id, limit=2
            ):
                identity = str(row.get("experience_id") or "")
                if not identity or identity not in selected:
                    experiences.append(row)
                    selected.add(identity)
            return experiences, documents, causal_prior, mutation_policy, ""
        user = json.dumps(
            build_prompt_payload(
                request,
                experiences,
                documents,
                causal_prior,
                mutation_policy,
            ),
            ensure_ascii=True,
            allow_nan=False,
        )
        return experiences, documents, causal_prior, mutation_policy, user

    def _generate(
        self,
        request: RepairRequest,
        *,
        constrained: bool,
        compact_force: bool = False,
        allow_deterministic_force: bool = True,
    ) -> tuple[RepairProposal, dict[str, Any], dict[str, Any]]:
        experiences, documents, causal_prior, mutation_policy, user = self._prepare(
            request, compact_force=compact_force,
        )
        source_contract_challenge = bool(
            request.advisor_only and _source_contract_prompt_witness(request)
        )
        generated_prior_strategy = str(causal_prior.get("strategy_prior") or "")
        generated_prior_strategy_exhausted = bool(
            request.advisor_only
            and generated_prior_strategy
            and strategy_profile_exhausted(request, generated_prior_strategy)
        )
        if compact_force:
            try:
                # The production default retains deterministic-first FORCE.
                # A read-only model challenger can explicitly suppress this
                # short circuit and exercise the same constrained model path.
                deterministic_mutation = (
                    _deterministic_variant_coverage_mutation(request, mutation_policy)
                    if allow_deterministic_force else None
                )
                if deterministic_mutation is None and allow_deterministic_force:
                    deterministic_mutation = _deterministic_structural_force_mutation(
                        request,
                        mutation_policy,
                    )
            except ValueError as deterministic_exc:
                detail = re.sub(r"\\s+", " ", str(deterministic_exc or "ValueError")).strip()[:280]
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC_ERROR "
                    f"provider={request.provider_id} error=ValueError detail={detail}",
                    flush=True,
                )
                deterministic_mutation = None
            if deterministic_mutation is not None:
                print(
                    "FIELD_BRAIN_FORCE_DETERMINISTIC "
                    f"provider={request.provider_id} "
                    f"mechanism={deterministic_mutation.get('family') or ('balanced_class_container' if 'closeRe=' in str(deterministic_mutation.get('diff') or '') else ('exact_class_text_token_boundary' if 'function classText' in str(deterministic_mutation.get('diff') or '') else 'exact_class_token_boundary'))} "
                    f"scope={deterministic_mutation.get('scope')}",
                    flush=True,
                )
                deterministic_family = str(deterministic_mutation.get("family") or "").strip()
                coverage_candidate = deterministic_family == "bounded_variant_enumeration_before_cap"
                proposal = RepairProposal(
                    provider_id=request.provider_id,
                    diagnosis=(
                        "premature global output quota truncates bounded stream variant enumeration"
                        if coverage_candidate
                        else "structural class-token prefix collision"
                    ),
                    strategy=str(causal_prior.get("strategy_prior") or "provider_local_repair"),
                    confidence=max(0.0, min(1.0, float(causal_prior.get("confidence") or 0.0))),
                    target_layer=str(causal_prior.get("target_layer") or "provider"),
                    evidence=[
                        (
                            "current runtime has high variant-coverage debt and an independent bounded source loop"
                            if coverage_candidate
                            else "current structural evidence proves class-token prefix collision"
                        )
                    ],
                    mutations=[deterministic_mutation],
                    experiment={},
                    tests=[],
                    abstain=False,
                    abstain_reason="",
                )
                return proposal, causal_prior, mutation_policy
            force_payload = build_force_prompt_payload(
                request, causal_prior, mutation_policy, documents,
                experiences=experiences,
            )
            force_focus_keywords = tuple(
                str(value)
                for value in (force_payload.get("structural_focus") or [])
                if str(value).strip()
            )
            edit_surface = (
                force_payload.get("new_bloc_target")
                if "provider_bloc" in request.allowed_mutations
                else force_payload.get("mutation_target")
            ) or {}
            print(
                "FIELD_BRAIN_FORCE_CONTEXT "
                f"provider={request.provider_id} "
                f"editable_units={len(edit_surface.get('editable_units') or [])} "
                f"reused_strategies={len(force_payload.get('retrieved_strategy_memory') or [])} "
                f"field_evidence={len(force_payload.get('provider_field_evidence') or [])} "
                f"documents_retrieved={len(documents)} "
                f"public_md_hints={sum(h.get('source_kind') == 'public_markdown' for h in (force_payload.get('retrieved_document_hints') or []))} "
                f"private_chat_hints={sum(h.get('source_kind') == 'private_chat' for h in (force_payload.get('retrieved_document_hints') or []))} "
                f"structured_provider_hints={len(force_payload.get('retrieved_structured_provider_memory') or [])} "
                f"executed_negative_hints={len(force_payload.get('retrieved_executed_negative_memory') or [])} "
                f"memory_proof_authority=false "
                f"policy_abstain={str(bool(mutation_policy.get('force_abstain'))).lower()}",
                flush=True,
            )
            unit_receipts = []
            for unit in (edit_surface.get("editable_units") or [])[:4]:
                if not isinstance(unit, dict):
                    continue
                digest = hashlib.sha256(
                    str(unit.get("source") or "").encode("utf-8")
                ).hexdigest()[:12]
                unit_receipts.append(
                    ":".join([
                        str(unit.get("id") or "")[:24],
                        str(unit.get("kind") or "")[:24],
                        str(unit.get("reason") or "")[:48],
                        digest,
                    ])
                )
            memory_focus = [
                str(value)[:32]
                for value in (force_payload.get("structural_focus") or [])
                if str(value).startswith("memory:")
            ][:8]
            print(
                "FIELD_BRAIN_FORCE_UNIT_SELECTION "
                f"provider={request.provider_id} "
                f"memory_focus={','.join(memory_focus) or 'none'} "
                f"units={';'.join(unit_receipts) or 'none'} "
                "source_content_logged=false",
                flush=True,
            )
            user = json.dumps(
                force_payload, ensure_ascii=True, allow_nan=False,
            )
            # Keep the grammar small, but make it scope-specific. The scoped
            # Force cascade normally exposes exactly one mutation family, so
            # llama.cpp can enforce the fields that family actually needs
            # without paying for the complete production proposal schema.
            schema = _compact_wire_schema_for(
                request, mutation_policy, focus_keywords=force_focus_keywords
            )
        else:
            if request.advisor_only:
                prior_strategy = str(causal_prior.get("strategy_prior") or "")
                prior_strategy_exhausted = generated_prior_strategy_exhausted
                schema = advisor_schema_for(
                    request.provider_id,
                    causal_prior,
                    source_contract_challenge=source_contract_challenge,
                    strategy_exhausted=prior_strategy_exhausted,
                    strategy_alternatives=(
                        available_advisor_strategies(request)
                        if prior_strategy_exhausted else None
                    ),
                )
            else:
                schema = (
                    proposal_schema_for(
                        request.provider_id,
                        causal_prior,
                        mutation_policy,
                        request.provider_context,
                    )
                    if constrained
                    else REPAIR_PROPOSAL_SCHEMA
                )
        system_prompt = (
            COMPACT_FORCE_SYSTEM_PROMPT
            if compact_force
            else (
                ADVISOR_SOURCE_CONTRACT_SYSTEM_PROMPT
                if source_contract_challenge
                else ADVISOR_SYSTEM_PROMPT if request.advisor_only
                else SYSTEM_PROMPT
            )
        )
        if request.advisor_only and not compact_force:
            print(
                "FIELD_BRAIN_ADVISOR_MODEL "
                f"provider={request.provider_id} user_chars={len(user)} "
                f"system_chars={len(system_prompt)} total_chars={len(user) + len(system_prompt)} "
                f"experiences={len(experiences)} documents={len(documents)} "
                f"max_tokens={getattr(self.backend, 'max_tokens', 'unknown')} "
                "outcome=starting raw_content_logged=false",
                flush=True,
            )
        started = time.monotonic()
        try:
            raw = self.backend.complete(
                system=system_prompt,
                user=user,
                response_schema=schema,
            )
        except Exception as exc:
            if compact_force:
                print(
                    "FIELD_BRAIN_FORCE_MODEL "
                    f"provider={request.provider_id} scopes={','.join(request.allowed_mutations)} chars={len(user)} "
                    f"system_chars={len(COMPACT_FORCE_SYSTEM_PROMPT)} total_chars={len(user) + len(COMPACT_FORCE_SYSTEM_PROMPT)} "
                    f"seconds={time.monotonic() - started:.2f} outcome=error "
                    f"error={type(exc).__name__} "
                    f"max_tokens={getattr(self.backend, 'max_tokens', 'unknown')}"
                )
            elif request.advisor_only:
                print(
                    "FIELD_BRAIN_ADVISOR_MODEL "
                    f"provider={request.provider_id} user_chars={len(user)} "
                    f"system_chars={len(system_prompt)} total_chars={len(user) + len(system_prompt)} "
                    f"seconds={time.monotonic() - started:.2f} outcome=error "
                    f"error={type(exc).__name__} "
                    f"max_tokens={getattr(self.backend, 'max_tokens', 'unknown')} "
                    "raw_content_logged=false",
                    flush=True,
                )
            raise
        if compact_force:
            print(
                "FIELD_BRAIN_FORCE_MODEL "
                f"provider={request.provider_id} scopes={','.join(request.allowed_mutations)} chars={len(user)} "
                f"system_chars={len(COMPACT_FORCE_SYSTEM_PROMPT)} total_chars={len(user) + len(COMPACT_FORCE_SYSTEM_PROMPT)} "
                f"seconds={time.monotonic() - started:.2f} outcome=success "
                f"max_tokens={getattr(self.backend, 'max_tokens', 'unknown')}"
            )
        elif request.advisor_only:
            print(
                "FIELD_BRAIN_ADVISOR_MODEL "
                f"provider={request.provider_id} user_chars={len(user)} "
                f"system_chars={len(system_prompt)} total_chars={len(user) + len(system_prompt)} "
                f"seconds={time.monotonic() - started:.2f} outcome=success "
                f"max_tokens={getattr(self.backend, 'max_tokens', 'unknown')} "
                "raw_content_logged=false",
                flush=True,
            )
        parsed = _extract_json(raw)
        if compact_force:
            raw_edit = parsed.get("edit") if isinstance(parsed.get("edit"), dict) else None
            try:
                mutation = _compact_edit_to_mutation(
                    request, raw_edit, focus_keywords=force_focus_keywords
                )
            except ValueError as exc:
                tagged = tagged_force_deletion(
                    request, raw_edit, exc, focus_keywords=force_focus_keywords
                )
                if tagged is exc:
                    raise
                raise tagged from exc
            mutations = [mutation] if isinstance(mutation, dict) else []
            abstain = not mutations
            proposal = RepairProposal(
                provider_id=request.provider_id,
                diagnosis="bounded Force mutation synthesis",
                strategy=str(causal_prior.get("strategy_prior") or "provider_local_repair"),
                confidence=max(0.0, min(1.0, float(causal_prior.get("confidence") or 0.0))),
                target_layer=str(causal_prior.get("target_layer") or "unknown"),
                evidence=[],
                mutations=mutations,
                experiment={},
                tests=[],
                abstain=abstain,
                abstain_reason=str(parsed.get("abstain_reason") or ("no executable mutation" if abstain else "")),
            )
            return proposal, causal_prior, mutation_policy
        if request.advisor_only:
            proposal = RepairProposal(
                provider_id=str(parsed.get("provider_id") or request.provider_id),
                diagnosis="advisor-only strategy/experiment guidance",
                strategy=str(parsed.get("strategy") or ""),
                confidence=max(0.0, min(1.0, float(parsed.get("confidence") or 0.0))),
                target_layer=str(parsed.get("target_layer") or "unknown"),
                evidence=[],
                mutations=[],
                experiment=(
                    dict(parsed.get("experiment") or {})
                    if isinstance(parsed.get("experiment"), dict)
                    else {}
                ),
                tests=[],
                abstain=bool(parsed.get("abstain", False)),
                abstain_reason=str(parsed.get("abstain_reason") or ""),
            )
            print(
                "FIELD_BRAIN_ADVISOR_COMPACT "
                f"provider={request.provider_id} chars={len(raw)} "
                f"max_tokens={getattr(self.backend, 'max_tokens', 'unknown')}",
                flush=True,
            )
            return proposal, causal_prior, mutation_policy
        return RepairProposal.from_dict(parsed), causal_prior, mutation_policy

    def propose_raw(self, request: RepairRequest) -> RepairProposal:
        """Model-only proposal for benchmarks; skips production normalization."""
        proposal, _, _ = self._generate(request, constrained=False)
        return proposal

    def plan(
        self,
        request: RepairRequest,
        *,
        compact_force: bool = False,
        allow_deterministic_force: bool = True,
    ) -> RepairProposal:
        proposal, causal_prior, mutation_policy = self._generate(
            request,
            constrained=True,
            compact_force=compact_force,
            allow_deterministic_force=allow_deterministic_force,
        )

        if proposal.provider_id and proposal.provider_id != request.provider_id:
            raise ValueError("model changed provider_id")
        proposal.provider_id = request.provider_id

        prior_confidence = float(causal_prior.get("confidence") or 0.0)
        prior_layer = str(causal_prior.get("target_layer") or "unknown")
        prior_strategy = str(causal_prior.get("strategy_prior") or "")
        source_contract_challenge = bool(
            request.advisor_only and _source_contract_prompt_witness(request)
        )
        prior_strategy_exhausted = bool(
            request.advisor_only
            and prior_strategy
            and strategy_profile_exhausted(request, prior_strategy)
        )
        if source_contract_challenge:
            print(
                "FIELD_BRAIN_ADVISOR_PRIOR_CHALLENGE "
                f"provider={request.provider_id} source_attested=true "
                "authority=false mutation=false", flush=True,
            )

        if (
            prior_confidence >= 0.90
            and not source_contract_challenge
            and prior_layer != "unknown"
            and proposal.target_layer != prior_layer
        ):
            raise ValueError(
                f"model causal layer {proposal.target_layer} conflicts with high-confidence prior {prior_layer}"
            )
        if (
            prior_confidence >= 0.90
            and not source_contract_challenge
            and prior_strategy
            and not prior_strategy_exhausted
            and proposal.strategy != prior_strategy
        ):
            raise ValueError(
                f"model strategy {proposal.strategy} conflicts with high-confidence prior {prior_strategy}"
            )

        # In real Learning runs the model can repeat a previously executed
        # and rejected experiment despite receiving the negative memory in its
        # prompt. A late publisher rejection wastes the entire bounded slot.
        # Enforce novelty at the actual advisor decision boundary. Keep the
        # causal layer fixed; a causally exhausted executor may rotate strategy,
        # but no rotation ever becomes proof or mutation authority.
        if request.advisor_only and proposal.target_layer == "provider" and not proposal.abstain:
            exhausted_profiles = exhausted_advisor_profiles(request)
            selected_profile = profile_for_strategy(proposal.strategy)
            if prior_strategy_exhausted and (
                not selected_profile or selected_profile in exhausted_profiles
            ):
                proposal.abstain = True
                proposal.abstain_reason = (
                    "advisor repeated or failed to replace a causally exhausted executor"
                )
                # Retain the rejected experiment only as diagnostic memory. The
                # abstention prevents execution/publication; preserving the
                # payload lets later reasoning see what the model tried.
                print(
                    "FIELD_BRAIN_ADVISOR_EXHAUSTED_EXECUTOR "
                    f"provider={request.provider_id} replacement=false "
                    "abstain=true mutation=false publication=false",
                    flush=True,
                )
            blocked = failed_advisor_fingerprints(request)
            if proposal.abstain:
                blocked = set()
            if blocked:
                try:
                    fingerprint = experiment_fingerprint(proposal.experiment)
                except (KeyError, TypeError, ValueError) as exc:
                    if not source_contract_challenge:
                        raise ValueError("advisor experiment lacks a complete bounded schema") from exc
                    # The model may identify a NEW source-contract failure
                    # without knowing how to express a runnable legacy recipe.
                    # Retain the hypothesis as diagnostic-only instead of
                    # dropping it as a plan error. Never fabricate a complete
                    # experiment or grant provider/publication authority.
                    proposal.abstain = True
                    proposal.abstain_reason = (
                        "native-attested source-contract hypothesis has no "
                        "bounded executable experiment; requires new family "
                        "Bloc, compilation and official client proof"
                    )
                    proposal.experiment = {}
                    fingerprint = ""
                    safe_strategy = (
                        proposal.strategy
                        if re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", proposal.strategy)
                        else "sanitized"
                    )
                    print(
                        "FIELD_BRAIN_ADVISOR_SOURCE_HYPOTHESIS_ONLY "
                        f"provider={request.provider_id} strategy={safe_strategy} "
                        "experiment_complete=false mutation=false publication=false",
                        flush=True,
                    )
                if fingerprint and fingerprint in blocked:
                    replacement = next_advisor_experiment(request, proposal.strategy)
                    if replacement:
                        selected = experiment_fingerprint(replacement)
                        if selected in blocked:
                            raise RuntimeError("advisor experiment selector replayed executed negative memory")
                        proposal.experiment = replacement
                        print(
                            "FIELD_BRAIN_ADVISOR_NEGATIVE_ROTATION "
                            f"provider={request.provider_id} blocked=true "
                            "alternative=bounded_untried publication_proof=false",
                            flush=True,
                        )
                    else:
                        proposal.abstain = True
                        proposal.abstain_reason = (
                            "bounded advisor experiments exhausted; require new current causal evidence"
                        )
                        proposal.experiment = {}
                        print(
                            "FIELD_BRAIN_ADVISOR_NEGATIVE_ROTATION "
                            f"provider={request.provider_id} blocked=true "
                            "alternative=none abstain=true publication_proof=false",
                            flush=True,
                        )

        allowed_scopes = set(mutation_policy.get("allowed_scopes") or [])
        if proposal.mutations and not mutation_policy.get("allow_mutations"):
            raise ValueError("model proposed mutation while evidence policy forbids mutation")
        if any(str(m.get("scope") or "") not in request.allowed_mutations for m in proposal.mutations):
            raise ValueError("model proposed mutation outside request scope")
        if allowed_scopes and any(
            str(m.get("scope") or "") not in allowed_scopes
            for m in proposal.mutations
        ):
            raise ValueError("model proposed mutation outside evidence-backed scope")

        if proposal.target_layer != "provider" and proposal.mutations:
            raise ValueError("non-provider diagnosis cannot mutate provider code/data")

        if proposal.target_layer == "provider":
            validate_mutations(
                request.provider_id,
                proposal.mutations,
                allowed_patch_paths=set(
                    str(value)
                    for value in (request.provider_context or {}).get("registered_patch_scripts") or []
                    if str(value).strip()
                ),
            )
            block_reason = _force_memory_block_reason(request, proposal.mutations)
            if block_reason == "portfolio_reserved":
                raise ValueError("model repeated a candidate reserved earlier in portfolio")
            if block_reason == "executed_negative_memory":
                raise ValueError("model repeated a candidate blocked by executed negative memory")

        # The model's advisor-only experiment may diagnose Core/client or
        # UNKNOWN instead of a provider. The prior has already enforced layer
        # consistency and the mutation validator has already rejected edits
        # from non-provider layers. Normalize this *non-executable* diagnosis
        # to an explicit abstention BEFORE the force-abstain policy check:
        # otherwise real 67movies Qwen output raises "model must abstain",
        # gets recorded as upstream_model_error and incorrectly schedules a
        # fallback as if no model had run. Never reclassify provider-layer
        # forbidden mutations or provider-layer policy violations.
        if proposal.target_layer != "provider" and not proposal.abstain:
            proposal.abstain = True
            proposal.abstain_reason = proposal.abstain_reason or (
                f"causal layer is {proposal.target_layer}; provider mutation withheld"
            )
            if request.advisor_only:
                print(
                    "FIELD_BRAIN_ADVISOR_NON_PROVIDER_ABSTENTION "
                    f"provider={request.provider_id} "
                    f"layer={proposal.target_layer} "
                    "model_executed=true mutation=false publication=false",
                    flush=True,
                )

        if mutation_policy.get("force_abstain") and not proposal.abstain:
            raise ValueError("model must abstain under current evidence policy")

        if mutation_policy.get("force_abstain") and not proposal.abstain_reason:
            proposal.abstain_reason = str(mutation_policy.get("reason") or "insufficient evidence")

        required_tests = [str(x) for x in mutation_policy.get("required_tests") or []]
        proposal.tests = list(dict.fromkeys(required_tests + proposal.tests))[:12]

        return proposal

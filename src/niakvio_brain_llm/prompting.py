from __future__ import annotations

import os
import re

from typing import Any

from .contracts import RepairRequest
from .strict_counts import trusted_count
from .advisor_experiments import exhausted_advisor_profiles
from .niakvio_adapter import (
    _PLAYER_TARGET_STRUCTURE_CLASSES,
    _PLAYER_TARGET_STRUCTURE_COUNT_LIMITS,
    _PLAYER_TARGET_REQUEST_SHAPE_COUNT_LIMITS,
    _PLAYER_TARGET_STRUCTURE_FLAGS,
)
from .provider_context import _sanitize_reference_source
from .private_chat_memory import redact_sensitive
from .source_units import javascript_function_end, javascript_if_block_span
from .current_evidence import current_causal_signatures
from .live_evidence import NETWORK_ERROR_CODES, network_evidence, verification_feedback, non_improving_functions, fixture_evidence, executed_helper_context, short_media_source_focus, public_domain_references, domain_reference_focus

def _clip(value: Any, limit: int) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "...<clipped>"

def _compact(value: Any, *, depth: int = 0, string_limit: int = 500) -> Any:
    if depth >= 4:
        return _clip(value, min(string_limit, 350))
    if isinstance(value, dict):
        return {
            str(key)[:80]: _compact(
                item,
                depth=depth + 1,
                string_limit=string_limit,
            )
            for key, item in list(value.items())[:20]
        }
    if isinstance(value, list):
        return [
            _compact(item, depth=depth + 1, string_limit=string_limit)
            for item in value[:10]
        ]
    if isinstance(value, str):
        return _clip(value, string_limit)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _clip(value, string_limit)

def _current_residential_provider_replay(observations: Any) -> dict[str, Any]:
    """Retain exact-bundle full runtime network differential under CPU clipping.

    The adapter already bound residential replay to the currently published
    provider JS SHA256. Never forward raw URLs, hostnames, cookies or bodies.
    A successful browser GET or zero provider request grants no playback proof.
    """
    rows = observations if isinstance(observations, list) else []
    def code(value: Any, limit: int = 80) -> str:
        val = str(value or "").strip().casefold()[:limit]
        return val if all(ch.isalnum() or ch in "-_" for ch in val) else ""
    def num(value: Any) -> int:
        return min(9999, max(0, value)) if type(value) is int else 0
    def codes(values: Any) -> list[str]:
        return [
            token for raw in (values[:2] if isinstance(values, list) else [])
            if (token := code(raw))
        ]
    for observation in rows:
        if not isinstance(observation, dict) or observation.get("source") != "waf-client-differential-current":
            continue
        value = observation.get("value")
        if not isinstance(value, dict) or value.get("residentialReplayCurrentBundle") is not True:
            continue
        raw_replay = value.get("residentialReplay")
        if not isinstance(raw_replay, list):
            continue
        replay = [
            {
                "lane": code(raw.get("lane"), 32),
                "status": code(raw.get("status")),
                "debugStage": code(raw.get("debugStage"), 100),
                "sampleDebugStages": [
                    token for v in (raw.get("sampleDebugStages") or [])[:3]
                    if (token := code(v, 100))
                ],
                "raw": num(raw.get("raw")),
                "playable": num(raw.get("playable")),
                "verified": num(raw.get("verified")),
                "identitySafe": raw.get("identitySafe") is True,
            }
            for raw in raw_replay[:3]
            if isinstance(raw, dict)
        ]
        if not replay:
            continue
        return {
            "source": "matched-current-js-residential-full-provider-runtime",
            "transport": {
                "githubBrowserOutcomes": codes(value.get("browserOutcomes")),
                "residentialBrowserOutcomes": codes(value.get("residentialOutcomes")),
                "nativeTvTransportStillUnproven": value.get("nativeTvTransportStillUnproven") is True,
            },
            "providerRuntime": replay,
            "playbackProofAuthority": False,
            "mutateOnlyAfterCurrentCausalDiagnosis": True,
        }
    return {}


def _compact_force_observation(row: dict[str, Any]) -> dict[str, Any]:
    source = str(row.get("source") or "").strip()
    if source != "targeted-regression-current":
        return _compact(row, string_limit=260)
    value = row.get("value") if isinstance(row.get("value"), dict) else {}
    network_summary: list[str] = []
    network_shapes: list[dict[str, Any]] = []
    seen_shapes: set[tuple[Any, ...]] = set()

    def shape_count(shape: dict[str, Any], key: str) -> int:
        try:
            return max(0, int(shape.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    network = value.get("network") if isinstance(value.get("network"), dict) else {}
    for lane, rows in list(network.items())[:6]:
        if not isinstance(rows, list):
            continue
        for item in rows[:4]:
            if not isinstance(item, dict):
                continue
            shape = item.get("shape") if isinstance(item.get("shape"), dict) else {}
            network_summary.append(
                ":".join([
                    str(lane)[:32],
                    str(item.get("host") or "")[:80],
                    str(item.get("status") or "")[:8],
                    str(shape.get("kind") or "")[:16],
                ])
            )
            if shape:
                markers = tuple(str(x)[:32] for x in (shape.get("markers") or [])[:6])
                signal = (
                    str(lane)[:32],
                    str(shape.get("kind") or "")[:16],
                    markers,
                    shape_count(shape, "forms"),
                    shape_count(shape, "iframes"),
                    shape_count(shape, "sources"),
                    shape_count(shape, "videos"),
                )
                if signal not in seen_shapes:
                    seen_shapes.add(signal)
                    network_shapes.append({
                        "lane": signal[0],
                        "kind": signal[1],
                        "markers": list(markers),
                        "forms": signal[3],
                        "iframes": signal[4],
                        "sources": signal[5],
                        "videos": signal[6],
                    })
    return {
        "source": source,
        "value": {
            "debugStages": _compact(value.get("debugStages") or {}, string_limit=120),
            "statuses": _compact(value.get("statuses") or {}, string_limit=120),
            "verifiedLanes": [str(x)[:32] for x in (value.get("verifiedLanes") or [])[:6]],
            "playableLanes": [str(x)[:32] for x in (value.get("playableLanes") or [])[:6]],
            # Keep causal response-shape signals before verbose title/class
            # hints so later JSON clipping cannot erase a player/media frontier.
            "networkShapes": network_shapes[:6],
            "networkSummary": network_summary[:12],
            "sampleTitles": _compact(value.get("sampleTitles") or {}, string_limit=100),
            "structureHints": [str(x)[:240] for x in (value.get("structureHints") or [])[:6]],
        },
    }


def _compact_same_provider_execution_prior(
    value: Any,
    *,
    max_recipes: int = 3,
) -> dict[str, Any]:
    """Keep executable topology structured when FORCE is under prompt pressure."""
    if not isinstance(value, dict):
        return {}
    raw_recipes = [
        row for row in (value.get("recipes") or [])
        if isinstance(row, dict)
    ]
    if not raw_recipes:
        return {}

    def priority(item: tuple[int, dict[str, Any]]) -> tuple[int, int, int]:
        index, row = item
        route = str(row.get("route") or "")
        route_parameterized = "{" in route and "}" in route
        body_parameterized = bool(row.get("bodyTemplate"))
        mechanism_rank = 0 if route_parameterized else (1 if body_parameterized else 2)
        role = str(row.get("role") or "").strip().casefold()
        role_rank = {
            "player": 0,
            "source": 1,
            "api": 2,
            "episode": 3,
            "detail": 4,
            "search": 5,
        }.get(role, 6)
        return (mechanism_rank, role_rank, index)

    ranked = sorted(enumerate(raw_recipes), key=priority)
    selected: list[dict[str, Any]] = []
    seen_types: set[str] = set()

    # First preserve media-type diversity, then fill with the next strongest
    # mechanism. This prevents a movie-heavy history from hiding TV/anime
    # request topology under the CPU soft limit.
    for _, row in ranked:
        media_type = str(row.get("semanticType") or "").strip().casefold()
        if media_type and media_type in seen_types:
            continue
        selected.append(_compact(row, string_limit=150))
        if media_type:
            seen_types.add(media_type)
        if len(selected) >= max(1, int(max_recipes)):
            break
    if len(selected) < max(1, int(max_recipes)):
        for _, row in ranked:
            compacted = _compact(row, string_limit=150)
            if compacted in selected:
                continue
            selected.append(compacted)
            if len(selected) >= max(1, int(max_recipes)):
                break

    return {
        "role": "same-provider-historical-execution-prior",
        "strategy": _clip(value.get("strategy"), 80),
        "recipes": selected,
        "proofAuthority": False,
        "executionAuthority": False,
        "publicationAuthority": False,
        "mustRevalidateCurrentNetwork": True,
    }


def compact_request(
    request: RepairRequest,
    *,
    high_confidence: bool,
    mutation_allowed: bool,
) -> dict[str, Any]:
    data = request.to_dict()
    context = dict(data.get("provider_context") or {})

    if "published_bundle" in context and isinstance(context["published_bundle"], dict):
        published = dict(context["published_bundle"])
        blocks = published.get("providerBlocks")
        if isinstance(blocks, list):
            published["providerBlocks"] = [
                {
                    "id": str(row.get("id") or "")[:180],
                    "source": _clip(str(row.get("source") or ""), 3400 if mutation_allowed else 2200),
                }
                for row in blocks[:2]
                if isinstance(row, dict)
            ]
        context["published_bundle"] = published
    if "registered_patch_sources" in context and isinstance(context["registered_patch_sources"], dict):
        sources = list(context["registered_patch_sources"].items())
        source_limit = 2200 if mutation_allowed else 1800
        max_sources = 2 if mutation_allowed else 1
        context["registered_patch_sources"] = {
            str(path)[:180]: _clip(source, source_limit)
            for path, source in sources[:max_sources]
        }
    if "authored_module" in context:
        # Force mutation planning should spend context on the registered provider
        # Bloc first. Keep only a small authored-module fallback for providers
        # whose registered Bloc does not expose the needed contract.
        source_limit = 1200 if mutation_allowed else (2200 if not high_confidence else 1200)
        context["authored_module"] = _clip(context["authored_module"], source_limit)
    if "override" in context:
        context["override"] = _clip(
            context["override"],
            900 if mutation_allowed else 700,
        )
    if "hub" in context:
        context["hub"] = _clip(context["hub"], 450 if mutation_allowed else 700)

    # The checkout context is richer than what the advisor model may need.
    # Keep an explicit bounded view; exact source remains available to compact
    # Force and deterministic validation outside this advisor payload.
    bounded_context: dict[str, Any] = {
        "source_repo": _clip(context.get("source_repo"), 80),
        "read_only": bool(context.get("read_only", True)),
        "provider_id": _clip(context.get("provider_id"), 120),
    }
    scripts = context.get("registered_patch_scripts")
    if isinstance(scripts, list):
        bounded_context["registered_patch_scripts"] = [
            _clip(value, 180) for value in scripts[:4]
        ]
    published = context.get("published_bundle")
    if isinstance(published, dict):
        compact_published = {
            "filename": _clip(published.get("filename"), 180),
            "version": _clip(published.get("version"), 80),
            "supportedTypes": list(published.get("supportedTypes") or [])[:6],
            "formats": list(published.get("formats") or [])[:6],
        }
        blocks = published.get("providerBlocks")
        if isinstance(blocks, list):
            compact_published["providerBlocks"] = [
                {
                    "id": _clip(row.get("id"), 160),
                    "source": _clip(row.get("source"), 1100 if mutation_allowed else 320),
                }
                for row in blocks[:1]
                if isinstance(row, dict)
            ]
        bounded_context["published_bundle"] = compact_published
    sources = context.get("registered_patch_sources")
    if isinstance(sources, dict):
        source_limit = 1400 if mutation_allowed else 280
        bounded_context["registered_patch_sources"] = {
            _clip(path, 180): _clip(value, source_limit)
            for path, value in list(sources.items())[:1]
        }
    if context.get("authored_module"):
        bounded_context["authored_module"] = _clip(
            context.get("authored_module"), 900 if mutation_allowed else 260
        )
    if context.get("override"):
        bounded_context["override"] = _clip(context.get("override"), 600)
    if context.get("hub"):
        bounded_context["hub"] = _clip(context.get("hub"), 420)
    route_contract = context.get("route_contract")
    if isinstance(route_contract, dict) and route_contract:
        bounded_context["route_contract"] = _compact(route_contract, string_limit=260)
    same_provider_prior = context.get("same_provider_execution_prior")
    if isinstance(same_provider_prior, dict) and same_provider_prior:
        bounded_context["same_provider_execution_prior"] = _compact(
            same_provider_prior,
            string_limit=220,
        )
    current_structure = context.get("current_structure_evidence")
    if isinstance(current_structure, dict) and current_structure:
        bounded_context["current_structure_evidence"] = _compact(
            current_structure,
            string_limit=260,
        )
    runtime_template_prior = context.get("runtime_template_prior")
    if isinstance(runtime_template_prior, dict) and runtime_template_prior:
        bounded_context["runtime_template_prior"] = _compact(runtime_template_prior, string_limit=260)
    episode_risks = context.get("runtime_episode_safety_diagnostics")
    if isinstance(episode_risks, dict) and episode_risks:
        # Bounded current-source structural facts outrank generic historical
        # advice, without claiming an offline oracle is production playback.
        bounded_context["runtime_episode_safety_diagnostics"] = {
            "source": _clip(episode_risks.get("source"), 150),
            "sha256": _clip(episode_risks.get("sha256"), 64),
            "riskKind": _clip(episode_risks.get("riskKind"), 90),
            "signals": [str(x)[:70] for x in episode_risks.get("signals", [])[:6]],
            "safeRepairPattern": _clip(episode_risks.get("safeRepairPattern"), 300),
            "diagnosticOnly": True,
            "proofAuthority": False,
            "repairOwner": "shared-core-or-Brain-pipeline-not-provider-local",
        }
    runtime_variant_coverage = context.get("runtime_variant_coverage")
    if isinstance(runtime_variant_coverage, dict) and runtime_variant_coverage:
        bounded_context["runtime_variant_coverage"] = _compact(
            runtime_variant_coverage,
            string_limit=220,
        )
    history = context.get("advisor_experiment_history")
    if isinstance(history, list):
        bounded_context["advisor_experiment_history"] = [
            _compact(row, string_limit=220)
            for row in history[-6:]
            if isinstance(row, dict)
        ]
    context = bounded_context

    data["provider_context"] = context
    observation_limit = 500 if high_confidence else 650
    observation_count = 5 if high_confidence else 7
    data["observations"] = [
        _compact(item, string_limit=observation_limit)
        for item in data.get("observations", [])[:observation_count]
    ]
    data["census_prior"] = _compact(
        data.get("census_prior") or {},
        string_limit=450 if high_confidence else 600,
    )
    return data

def compact_experience(
    row: dict[str, Any],
    *,
    text_limit: int,
) -> dict[str, Any]:
    keep = (
        "experience_id",
        "providers",
        "failure_class",
        "symptom_families",
        "signals",
        "strategy",
        "avoid",
        "lesson",
        "_retrieval_score",
        "_structural_score",
    )
    return {
        key: _compact(row.get(key), string_limit=text_limit)
        for key in keep
        if key in row
    }

def compact_document(
    row: dict[str, Any],
    *,
    text_limit: int,
) -> dict[str, Any]:
    return {
        "source": _clip(row.get("source"), 80),
        "private_memory": bool(row.get("private_memory")),
        "proof_authority": bool(row.get("proof_authority")),
        "path": _clip(row.get("path"), 160),
        "heading": _clip(row.get("heading"), 180),
        "role": _clip(row.get("role"), 80),
        "authority": row.get("authority"),
        "text": _clip(row.get("text"), text_limit),
        "_document_score": row.get("_document_score"),
    }

def _source_contract_prompt_witness(request: RepairRequest) -> dict[str, Any]:
    """Reserve one native-attested CI source shape through all prompt shrinking.

    It is *diagnostic only*, not a verified catalogue, player or mutation.
    A forged standalone independent row cannot enter the LLM prompt.
    """
    raw_observations = getattr(request, "observations", None)
    observations = raw_observations if isinstance(raw_observations, list) else []
    native = []
    for obs in observations[:16]:
        if not isinstance(obs, dict) or obs.get("source") != "official-android-tv-emulator":
            continue
        value = obs.get("value")
        if not isinstance(value, dict):
            continue
        if (value.get("client") != "tv"
                or value.get("historicalOnly") is not True
                or value.get("appSelected") is not True
                or value.get("readerEvidenceComplete") is not True
                or value.get("nativeExtractionZeroObserved") is not True
                or any(value.get(flag) is not False for flag in (
                    "proofAuthority", "publicationAuthority",
                    "nativePlaybackAuthority", "providerMutationAuthority"
                ))):
            continue
        native.append(value)

    for obs in observations[:16]:
        if not isinstance(obs, dict) or obs.get("source") != "independent-catalogue-source-probe":
            continue
        value = obs.get("value")
        if not isinstance(value, dict):
            continue
        digest = str(value.get("currentProviderArtifactSha256") or "")
        native_run = str(value.get("nativeParentRunId") or "")
        native_sha = str(value.get("nativeParentSourceSha") or "")
        fixture = str(value.get("fixture") or "")
        scope = str(value.get("manifestScope") or "")
        slug = str(value.get("catalogueSlugUnverified") or "")
        probe_run = str(value.get("probeRunId") or "")
        if (value.get("source") != "independent-ci-source-shape"
                or value.get("independentNetworkNotOfficialClient") is not True
                or value.get("historicalOnly") is not True
                or value.get("catalogueIdentityVerified") is not False
                or value.get("episodeIdentityVerified") is not False
                or value.get("sourceContractVerifiedOnOfficialTv") is not False
                or any(value.get(flag) is not False for flag in (
                    "proofAuthority", "publicationAuthority",
                    "nativePlaybackAuthority", "providerMutationAuthority"
                ))
                or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or not re.fullmatch(r"[0-9a-f]{40}", native_sha)
                or not re.fullmatch(r"[0-9]{8,20}", native_run)
                or not re.fullmatch(r"[0-9]{8,20}", probe_run)
                or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,125}", slug)):
            continue
        if not any(
            v.get("sourceRunId") == native_run
            and v.get("sourceNiakvioSha") == native_sha
            and v.get("providerArtifactSha256") == digest
            and v.get("fixture") == fixture
            and v.get("manifestScope") == scope
            and any(x in {"script_html_2xx", "script_http_missing"}
                    for x in v.get("nativeSourceScriptShapePatterns") or [])
            for v in native
        ):
            continue
        for row in (value.get("sourceObservations") or [])[:3]:
            if not isinstance(row, dict):
                continue
            host = str(row.get("originHost") or "")
            if (not re.fullmatch(
                r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host
            ) or row.get("seasonSourceShape") != "catalogue_inline_token_episode"
                    or type(row.get("seasonPageStatus")) is not int
                    or row["seasonPageStatus"] != 200
                    or row.get("inlineTokenSeasonObserved") is not True):
                continue
            witness = {
                "source": "independent-ci-source-contract-read-only",
                "officialParentRunId": native_run,
                "independentProbeRunId": probe_run,
                "catalogueSlugUnverified": slug,
                "observedOriginHostUnverified": host,
                "seasonHtmlShape": "catalogue_inline_token_episode",
                "legacyJsStatus": (
                    row.get("legacyScriptStatus")
                    if type(row.get("legacyScriptStatus")) is int
                    and 100 <= row.get("legacyScriptStatus") <= 599
                    else 0
                ),
                "sourceContractVerifiedOnOfficialTv": False,
                "catalogueIdentityVerified": False,
                "episodeIdentityVerified": False,
                "proofAuthority": False,
                "publicationAuthority": False,
                "nativePlaybackAuthority": False,
                "providerMutationAuthority": False,
            }
            resolver_status = row.get("tokenResolverStatus")
            resolver_contract = str(row.get("tokenResolverContract") or "")
            if (
                type(resolver_status) is int and 0 <= resolver_status <= 599
                and resolver_contract == "same-origin-api-lien-j-l-v1"
                and type(row.get("tokenResolverJsonObjectObserved")) is bool
                and type(row.get("tokenResolverUrlFieldObserved")) is bool
                and type(row.get("tokenResolverHttpsUrlObserved")) is bool
            ):
                witness.update({
                    "tokenResolverStatus": resolver_status,
                    "tokenResolverContract": resolver_contract,
                    "tokenResolverJsonObjectObserved": row["tokenResolverJsonObjectObserved"],
                    "tokenResolverUrlFieldObserved": row["tokenResolverUrlFieldObserved"],
                    "tokenResolverHttpsUrlObserved": row["tokenResolverHttpsUrlObserved"],
                })
            target_status = row.get("resolvedTargetStatus")
            target_shape = str(row.get("resolvedTargetShape") or "")
            structure_class = str(row.get("resolvedTargetPlayerStructureClass") or "")
            structure_counts = {
                key: row.get(key)
                for key in _PLAYER_TARGET_STRUCTURE_COUNT_LIMITS
            }
            request_shape_counts = {
                key: row.get(key)
                for key in _PLAYER_TARGET_REQUEST_SHAPE_COUNT_LIMITS
                if key in row
            }
            structure_flags = {
                key: row.get(key)
                for key in _PLAYER_TARGET_STRUCTURE_FLAGS
            }
            structure_valid = (
                structure_class in _PLAYER_TARGET_STRUCTURE_CLASSES
                and all(
                    type(value) is int and 0 <= value <= _PLAYER_TARGET_STRUCTURE_COUNT_LIMITS[key]
                    for key, value in structure_counts.items()
                )
                and all(
                    type(value) is int and 0 <= value <= _PLAYER_TARGET_REQUEST_SHAPE_COUNT_LIMITS[key]
                    for key, value in request_shape_counts.items()
                )
                and all(type(value) is bool for value in structure_flags.values())
            )
            if (
                type(target_status) is int and 0 <= target_status <= 599
                and target_shape in {
                    "hls_manifest", "dash_manifest", "media_binary",
                    "html_player", "html_page", "json", "javascript",
                    "text", "empty", "redirect", "http_error",
                    "transport_error", "oversized",
                }
                and all(type(row.get(key)) is bool for key in (
                    "resolvedTargetDirectMediaObserved",
                    "resolvedTargetPlayerEmbedObserved",
                    "resolvedTargetSameOrigin",
                    "resolvedTargetRedirectObserved",
                ))
                and structure_valid
            ):
                witness.update({
                    "resolvedTargetStatus": target_status,
                    "resolvedTargetShape": target_shape,
                    "resolvedTargetDirectMediaObserved": row["resolvedTargetDirectMediaObserved"],
                    "resolvedTargetPlayerEmbedObserved": row["resolvedTargetPlayerEmbedObserved"],
                    "resolvedTargetSameOrigin": row["resolvedTargetSameOrigin"],
                    "resolvedTargetRedirectObserved": row["resolvedTargetRedirectObserved"],
                    "resolvedTargetPlayerStructureClass": structure_class,
                    **structure_counts,
                    **request_shape_counts,
                    **structure_flags,
                })
            return witness
    return {}



def _portfolio_source_prompt_witness(request: RepairRequest) -> dict[str, Any]:
    """Survive CPU prompt compaction with a bounded non-authoritative enum.

    A source HTTP response in GitHub is not TV reachability or movie identity.
    Nothing from the original resolver URLs or arbitrary model text passes.
    """
    for obs in (getattr(request, "observations", None) or [])[:60]:
        if not isinstance(obs, dict) or obs.get("source") != "independent-portfolio-source-probe":
            continue
        r = obs.get("value")
        if not (isinstance(r, dict)
                and r.get("source") == "independent-github-source-diagnostic-only"
                and r.get("historicalOnly") is True
                and r.get("officialClientVerified") is False
                and r.get("state") in {
                    "validated", "site_validated", "retained_last_known_good",
                    "hub_unresolved", "direct_unresolved", "pending_confirmation", "inconclusive",
                }
                and r.get("sourceKind") in {
                    "hub", "telegram_public", "redirect", "source_redirect",
                    "search_confirmed", "curated_direct", "unknown",
                }
                and type(r.get("candidateCount")) is int
                and 0 <= r["candidateCount"] <= 64
                and all(r.get(k) is False for k in (
                    "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
                    "providerMutationAuthority",
                ))):
            continue
        return {
            "state": r["state"], "sourceKind": r["sourceKind"],
            "candidateCount": r["candidateCount"],
            "historicalOnly": True, "officialClientVerified": False,
            "sourceAction": (
                "independently_verify_player_extraction_and_native_media"
                if r["state"] in {"validated", "site_validated"}
                else "reconcile_domain_authority_or_network_environment"
            ),
            "mutationAuthority": False, "nativePlaybackAuthority": False,
        }
    return {}


def build_prompt_payload(
    request: RepairRequest,
    experiences: list[dict[str, Any]],
    documents: list[dict[str, Any]] | None = None,
    causal_prior: dict[str, Any] | None = None,
    mutation_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prior = causal_prior or {}
    policy = mutation_policy or {}
    # Verification tests are deterministic Brain policy. Do not spend LLM
    # context on re-sending a protocol the model is not allowed to weaken.
    model_policy = {
        key: value
        for key, value in policy.items()
        if key != "required_tests"
    }
    high_confidence = float(prior.get("confidence") or 0.0) >= 0.90
    advisor_only = bool(getattr(request, "advisor_only", False))
    if not advisor_only:
        advisor_only = bool(request.to_dict().get("advisor_only"))
    # Advisor-only runs synthesize strategy/experiment guidance. They never own
    # provider bytes, so carrying mutation-sized source blobs wastes context and
    # can prevent the model from seeing the case at all. Keep deterministic
    # mutation authority outside this payload and tell the model explicitly to
    # return no mutations.
    mutation_allowed = bool(policy.get("allow_mutations")) and not advisor_only
    if advisor_only:
        model_policy["allow_mutations"] = False
        model_policy["allowed_scopes"] = []
        model_policy["advisor_only"] = True

    if advisor_only:
        # Fleet-scale targeted guidance runs on CPU. Current causal evidence and
        # one nearest execution prior are enough to choose the next abstract
        # experiment; generic documents are useful for research but add prefill
        # latency without mutation authority. Keep one prior so RAG still
        # participates, then fall back to the essential-current-evidence shape
        # below when the serialized request remains too large.
        experience_limit = 1
        document_limit = 0
        experience_text_limit = 280
        document_text_limit = 0
    elif mutation_allowed:
        # Force is a code/data synthesis phase, not a research pass. Current
        # provider bytes + current failure evidence + one nearest experience are
        # enough; broad docs/private history only increase prefill latency and
        # were causing every 4-slot CPU request to time out.
        experience_limit = 1
        document_limit = 0
        experience_text_limit = 320
        document_text_limit = 0
    else:
        experience_limit = 2 if high_confidence else 4
        document_limit = 1 if high_confidence else 2
        experience_text_limit = 420 if high_confidence else 600
        document_text_limit = 650 if high_confidence else 900

    source_contract_witness = _source_contract_prompt_witness(request)
    portfolio_source_witness = _portfolio_source_prompt_witness(request)
    payload = {
        **({"source_contract_witness": source_contract_witness} if source_contract_witness else {}),
        **({"portfolio_source_witness": portfolio_source_witness} if portfolio_source_witness else {}),
        "request": compact_request(
            request,
            high_confidence=high_confidence,
            mutation_allowed=mutation_allowed,
        ),
        "causal_prior": _compact(prior, string_limit=500),
        "mutation_policy": _compact(model_policy, string_limit=500),
        "verification_owned_by_brain": True,
        "retrieved_experiences": [
            compact_experience(row, text_limit=experience_text_limit)
            for row in experiences[:experience_limit]
        ],
        "retrieved_documents": [
            compact_document(row, text_limit=document_text_limit)
            for row in (documents or [])[:document_limit]
        ],
        "context_budget": {
            "mode": (
                "advisor-only"
                if advisor_only
                else ("focused" if high_confidence else "exploratory")
            ),
            "experience_limit": experience_limit,
            "document_limit": document_limit,
        },
    }
    if advisor_only:
        exhausted = sorted(exhausted_advisor_profiles(request))
        if exhausted:
            provider_context = payload["request"].setdefault("provider_context", {})
            provider_context["exhausted_advisor_profiles"] = exhausted

    # Leave room inside a 4096-token llama.cpp context for the system prompt,
    # schema grammar and completion. Optional retrieval prose is dropped before
    # current provider evidence if the bounded payload is still oversized.
    import json
    def encoded_size() -> int:
        return len(json.dumps(payload, ensure_ascii=True, separators=(",", ":")))

    if encoded_size() > 7600:
        payload["retrieved_documents"] = []
        payload["context_budget"]["document_limit"] = 0
    if encoded_size() > 7600:
        payload["retrieved_experiences"] = payload["retrieved_experiences"][:1]
        payload["context_budget"]["experience_limit"] = min(
            1, int(payload["context_budget"]["experience_limit"])
        )
    if encoded_size() > 7600:
        ctx = payload["request"].get("provider_context") or {}
        if isinstance(ctx, dict):
            ctx.pop("registered_patch_sources", None)
            ctx.pop("authored_module", None)
            published = ctx.get("published_bundle")
            if isinstance(published, dict):
                published.pop("providerBlocks", None)
    if encoded_size() > 7600:
        request_payload = payload["request"]
        request_payload["observations"] = [
            _compact(row, string_limit=180)
            for row in (request_payload.get("observations") or [])[:2]
        ]
        request_payload["census_prior"] = _compact(
            request_payload.get("census_prior") or {}, string_limit=180
        )
        ctx = request_payload.get("provider_context") or {}
        if isinstance(ctx, dict):
            request_payload["provider_context"] = {
                key: value
                for key, value in ctx.items()
                if key in {
                    "source_repo", "read_only", "provider_id",
                    "registered_patch_scripts", "route_contract",
                    "same_provider_execution_prior",
                    "current_structure_evidence", "runtime_variant_coverage",
                    "runtime_template_prior", "advisor_experiment_history",
                    "exhausted_advisor_profiles",
                }
            }
            history = request_payload["provider_context"].get("advisor_experiment_history")
            if isinstance(history, list):
                request_payload["provider_context"]["advisor_experiment_history"] = history[-2:]
        payload["causal_prior"] = _compact(payload["causal_prior"], string_limit=220)
        payload["mutation_policy"] = _compact(payload["mutation_policy"], string_limit=220)
    advisor_cpu_target_chars = 5200
    if encoded_size() > advisor_cpu_target_chars and advisor_only:
        # Guidance-only requests may still exceed the fleet CPU target when the
        # current census/structure evidence is itself rich. Do not discard the
        # provider case or silently fall back to generic deterministic repair.
        # Rebuild the payload from essential *current* evidence only, preserving
        # dynamic fanout/variant coverage, current structure and route authority
        # ahead of any historical/retrieval prose.
        request_payload = payload["request"]
        current_context = request_payload.get("provider_context") or {}
        essential_context: dict[str, Any] = {
            "source_repo": _clip(current_context.get("source_repo"), 80),
            "read_only": bool(current_context.get("read_only", True)),
            "provider_id": _clip(current_context.get("provider_id"), 120),
        }
        for key, limit in (
            ("runtime_variant_coverage", 140),
            ("current_structure_evidence", 140),
            ("route_contract", 140),
            ("same_provider_execution_prior", 130),
            ("runtime_template_prior", 120),
        ):
            value = current_context.get(key)
            if isinstance(value, dict) and value:
                essential_context[key] = _compact(value, string_limit=limit)
        history = current_context.get("advisor_experiment_history")
        if isinstance(history, list) and history:
            essential_context["advisor_experiment_history"] = [
                _compact(history[-1], string_limit=100)
            ]
        exhausted = current_context.get("exhausted_advisor_profiles")
        if isinstance(exhausted, list) and exhausted:
            essential_context["exhausted_advisor_profiles"] = [
                _clip(value, 80) for value in exhausted[:8]
            ]

        priority = {
            "current-provider-structure": 0,
            "census-sharded-current": 1,
            "runtime-variant-coverage-current": 2,
            "targeted-regression-current": 3,
            "census_current": 4,
        }
        observations = list(request_payload.get("observations") or [])
        observations.sort(
            key=lambda row: priority.get(
                str(row.get("source") or row.get("stage") or ""), 99
            ) if isinstance(row, dict) else 99
        )
        essential_request = {
            key: request_payload.get(key)
            for key in (
                "provider_id",
                "failure_class",
                "status",
                "supported_types",
                "advisor_only",
            )
            if key in request_payload
        }
        essential_request["observations"] = [
            _compact(row, string_limit=120)
            for row in observations[:3]
        ]
        essential_request["census_prior"] = _compact(
            request_payload.get("census_prior") or {},
            string_limit=100,
        )
        essential_request["provider_context"] = essential_context

        prior_payload = payload.get("causal_prior") or {}
        payload["causal_prior"] = {
            key: _compact(prior_payload.get(key), string_limit=120)
            for key in ("target_layer", "confidence", "strategy_prior", "failure_signature")
            if key in prior_payload
        }
        payload["mutation_policy"] = {
            "allow_mutations": False,
            "allowed_scopes": [],
            "advisor_only": True,
        }
        payload["retrieved_experiences"] = []
        payload["retrieved_documents"] = []
        payload["request"] = essential_request
        payload["context_budget"]["experience_limit"] = 0
        payload["context_budget"]["document_limit"] = 0
        payload["context_budget"]["essential_current_evidence"] = True

    if encoded_size() > advisor_cpu_target_chars and advisor_only:
        # Last deterministic reduction: retain the two strongest current
        # observations and the three causal provider-context contracts, but
        # cap both width and depth. Real provider evidence can contain nested
        # fanout/group maps; scalar clipping alone is insufficient because a
        # 8x8x8 object can still exceed the wire budget.
        def tiny(value: Any, depth: int = 0) -> Any:
            if isinstance(value, dict):
                if depth >= 2:
                    return {"keys": [str(key)[:60] for key in list(value)[:4]]}
                return {
                    str(key)[:60]: tiny(child, depth + 1)
                    for key, child in list(value.items())[:4]
                }
            if isinstance(value, list):
                if depth >= 2:
                    return {"item_count": len(value)}
                return [tiny(child, depth + 1) for child in value[:4]]
            if isinstance(value, str):
                return _clip(value, 80)
            return value

        request_payload = payload["request"]
        ctx = request_payload.get("provider_context") or {}
        request_payload["observations"] = [
            tiny(row)
            for row in (request_payload.get("observations") or [])[:2]
        ]
        request_payload["census_prior"] = {}
        request_payload["provider_context"] = {
            key: (
                tiny(value)
                if isinstance(value, (dict, list))
                else _clip(value, 80)
            )
            for key, value in ctx.items()
            if key in {
                "provider_id",
                "read_only",
                "runtime_variant_coverage",
                "current_structure_evidence",
                "route_contract",
                "same_provider_execution_prior",
                "exhausted_advisor_profiles",
            }
        }
        payload["causal_prior"] = tiny(payload.get("causal_prior") or {})
        payload["context_budget"]["essential_current_evidence_tight"] = True

    if encoded_size() > 7600:
        # This is a programming-contract failure, not a model/runtime failure.
        # Refuse to create an oversized request rather than let llama.cpp reject it.
        raise ValueError("advisor prompt payload exceeded bounded context budget")
    payload["context_budget"]["serialized_user_chars"] = encoded_size()
    payload["context_budget"]["target_serialized_user_chars"] = (
        advisor_cpu_target_chars if advisor_only else 7600
    )
    payload["context_budget"]["max_serialized_user_chars"] = 7600
    return payload


def _graphql_causal_source_functions(request: RepairRequest, source: str) -> tuple[str, ...]:
    """Prefer current lookup producers when GraphQL returns an error in HTTP 200.

    An upstream error does not establish provider fault. These are *candidate*
    localities for Brain synthesis, never authorization to bypass validation.
    Function names must exist as declarations in the exact current source.
    """
    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    live = context.get("live_runtime_evidence") or {}
    if not isinstance(live, dict) or not isinstance(source, str) or not source:
        return ()
    observed = network_evidence(live.get("network_evidence"))
    relevant = []
    for row in observed:
        if row.get("stage") not in {"search", "content_lookup", "detail", "episode"}:
            continue
        shape = row.get("response_structure") or {}
        if shape.get("kind") != "json":
            continue
        graphql = shape.get("graphql") or {}
        if not isinstance(graphql, dict):
            continue
        if not (int(graphql.get("errorCount") or 0) > 0 or graphql.get("dataState") == "null"):
            continue
        relevant.append(row)
    if not relevant:
        return ()

    blocked = set(non_improving_functions(source, live))
    candidates = []
    for row in relevant[:8]:
        candidates.extend(row.get("functions") or [])
    candidates.extend((live.get("active_functions") or [])[:6])
    seen = set()
    scored = []
    for order, value in enumerate(candidates):
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_$][\w$]{0,63}", value):
            continue
        if value in seen or value in blocked or re.search(
            r"identity|validat|verify|duration|streamscore|mediasignature|probe", value, re.I
        ):
            continue
        seen.add(value)
        if not re.search(
            r"\b(?:async\s+)?function\s+"+re.escape(value)+r"\s*\(", source
        ):
            continue
        # For a GraphQL response with null data, upstream search/query
        # producers are the right locality to inspect before terminal parsers.
        rank = (0 if re.search(r"search|query|graphql|lookup", value, re.I)
                else 1 if re.search(r"find|api|request", value, re.I)
                else 2)
        scored.append((rank, order, value))
    return tuple(row[2] for row in sorted(scored)[:3])


def _force_structural_focus_keywords(request: RepairRequest) -> tuple[str, ...]:
    """Derive bounded source-focus tokens from current structural evidence."""
    class_tokens: list[str] = []
    focus: list[str] = []
    live = (request.provider_context or {}).get("live_runtime_evidence") or {}
    context = request.provider_context or {}
    source = context.get('preferredRuntimeMutationSource') or context.get('runtimeMutationSource') or ''
    focus.extend('avoid_function:' + name for name in non_improving_functions(source, live))
    # A classified GraphQL failure at lookup is stronger edit-locality evidence
    # than a generic downstream "chain terminal" tag. Preserve the other
    # focus keywords as bounded fallback if no current declared helper matches.
    focus.extend("function:" + name for name in _graphql_causal_source_functions(request, source))
    selection = short_media_source_focus(source, live)
    if selection:
        focus.append('terminal_preview_source')
        focus.extend('avoid_function:' + name for name in selection['terminal_functions'])
        focus.extend('function:' + name for name in selection['selector_functions'])
    if not selection:
        focus.extend("function:" + name for name in live.get("active_functions", [])[:6]
                     if isinstance(name, str) and re.fullmatch(r"[A-Za-z_$][\w$]{0,63}", name))
    variant_failure = str(request.failure_class or "").strip().casefold().replace("-", "_") == "variant_coverage_gap"

    def record_token(raw: object) -> None:
        token = str(raw or "").strip().casefold()
        if (
            2 <= len(token) <= 48
            and token[0].isalpha()
            and all(ch.isalnum() or ch in "_-" for ch in token)
            and token not in class_tokens
        ):
            class_tokens.append(token)

    for row in request.observations or []:
        if not isinstance(row, dict) or str(row.get("source") or "") not in {"targeted-regression-current", "census-sharded-current"}:
            continue
        value = row.get("value") if isinstance(row.get("value"), dict) else {}
        for hint in (value.get("structureHints") or [])[:8]:
            text = str(hint or "")
            match = re.search(r"(?:^|[;:])classes=([^;]+)", text)
            if match:
                for raw in match.group(1).split(","):
                    record_token(raw)
            if "classFacts=" in text:
                facts_text = text.split("classFacts=", 1)[1]
                for fragment in facts_text.split("[")[1:]:
                    raw_fact = fragment.split("]", 1)[0]
                    record_token(raw_fact.split(";", 1)[0])

        fanout = value.get("fanout") if isinstance(value.get("fanout"), dict) else {}
        for lane_row in list(fanout.values())[:6]:
            if not isinstance(lane_row, dict):
                continue
            announced = max(0, int(lane_row.get("announcedVariantCandidates") or 0))
            returned = max(0, int(lane_row.get("streamsReturned") or 0))
            state = str(lane_row.get("state") or "").strip().casefold()
            if announced < 2:
                continue
            # No terminal output is a traversal/extraction failure first. Do
            # not replace that causal focus with generic output-limit tokens.
            if returned <= 0 and not variant_failure:
                continue
            if state in {"announced-not-explored", "explored-not-resolved", "returned-subset", "quality-gap"} or returned < announced:
                focus.extend((
                    "out.length", "maxstreams", "targetstreams", "break", "return out", "slice(",
                    "player", "server", "mirror", "embed", "source", "variant",
                ))
                if lane_row.get("announcedQualityHeights"):
                    focus.extend(("quality", "2160", "1080", "720", "480"))

    collisions = [
        token for token in class_tokens
        if any(
            other != token
            and (other.startswith(token + "-") or other.startswith(token + "_"))
            for other in class_tokens
        )
    ]
    if collisions:
        focus.extend(("classblocks", "classtext", "selector", "class=", *collisions[:2]))

    context = request.provider_context if isinstance(request.provider_context, dict) else {}
    coverage = context.get("runtime_variant_coverage")
    # Static limit detection is a hypothesis, not current variant-loss proof.
    # In a terminal gap, out.length may belong to a byte decoder and can hide
    # the real extractor from the entire two-unit template prompt.
    if variant_failure and isinstance(coverage, dict) and coverage.get("riskKind") == "variant-coverage-truncation":
        focus.extend(("out.length", "maxstreams", "targetstreams", "break", "return out", "slice("))
        dimensions = {str(value).strip().casefold() for value in coverage.get("dimensions") or []}
        if "quality" in dimensions:
            focus.extend(("quality", "2160", "1080", "720", "480"))
        if "language" in dimensions:
            focus.extend(("language", "audio", "dub", "sub"))
        if "server" in dimensions:
            focus.extend(("server", "mirror"))
        if "player" in dimensions:
            focus.extend(("player", "embed"))
        if "source" in dimensions:
            focus.extend(("source", "variant", "release"))
    return tuple(dict.fromkeys(value for value in focus if value))


_FORCE_SOURCE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "provider_transport_gap": (
        "fetch(", "headers", "user-agent", "referer", "cookie", "origin", "request", "timeout",
    ),
    "route_proven_gap": (
        "resolve", "detail", "player", "embed", "episode", "watch", "search", "route", "fetch(",
    ),
    "chain_terminal_gap": (
        "confirm", "internal", "resolve", "m3u8", "iframe", "terminal", "crawl", "source",
    ),
    "media_extraction_gap": (
        "extract", "player", "iframe", "embed", "source", "media", "unpack",
        "m3u8", "mp4", "playlist", "resolve",
    ),
    "variant_coverage_gap": (
        "out.length", "maxstreams", "targetstreams", "slice(", "break",
        "player", "server", "mirror", "embed", "source", "variant", "quality",
    ),
}

def _force_source_windows(
    value: Any,
    failure_class: str,
    *,
    max_chars: int = 4000,
    max_windows: int = 4,
    focus_keywords: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Return exact current-byte slices around family-relevant runtime code.

    Windows never contain synthetic clipping markers. Each window carries a
    deterministic focus offset for the causal keyword that selected it. The
    model only has to choose a window and exact local bytes; deterministic Brain
    code may disambiguate repeated local snippets against this focus and the
    complete unabridged source.
    """
    text = str(value or "")
    if not text.strip():
        return []

    lowered = text.casefold()
    base_keywords = _FORCE_SOURCE_KEYWORDS.get(
        str(failure_class or "").strip().casefold(),
        ("resolve", "fetch(", "search", "player", "embed", "source"),
    )
    keywords = tuple(dict.fromkeys([
        *(str(x).casefold() for x in focus_keywords if str(x).strip()),
        *base_keywords,
    ]))
    minimum_code_offset = min(1000, max(0, len(text) // 8))
    expanded_keywords = []
    for keyword in keywords:
        expanded_keywords.append(keyword)
        if keyword.startswith('function:'):
            name = keyword.split(':', 1)[1]
            match = re.search(r'\b(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(', text, re.I)
            end = javascript_function_end(text, match.start()) if match else -1
            if match and end is not None and end - match.start() > 1800:
                expanded_keywords.append(keyword + '#tail')
    keywords = tuple(expanded_keywords)

    def keyword_positions(keyword):
        if keyword.startswith('avoid_function:'):
            return []
        if keyword.startswith('function:'):
            name = keyword.split(':', 1)[1].split('#', 1)[0]
            positions = []
            for match in re.finditer(r'\b(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(', text, re.I):
                end = javascript_function_end(text, match.start())
                if end is not None and end >= match.start():
                    size = end - match.start()
                    offset = (size * (2 if keyword.endswith('#tail') else 1) // 3) if size > 1800 else size // 2
                    positions.append(match.start() + offset)
            return positions[:12]
        positions = []
        cursor = 0
        while len(positions) < 12:
            position = lowered.find(keyword.casefold(), cursor)
            if position < 0:
                break
            positions.append(position)
            cursor = position + max(1, len(keyword))
        return positions

    def _focus_position() -> tuple[int, str]:
        for keyword in keywords:
            positions = keyword_positions(keyword)
            if not positions:
                continue
            chosen = next(
                (candidate for candidate in positions if candidate >= minimum_code_offset),
                positions[-1],
            )
            return chosen, keyword
        return min(len(text) // 2, max(0, len(text) - 1)), "fallback_center"

    if len(text) <= max_chars:
        focus, reason = _focus_position()
        return [{
            "id": "w1",
            "offset": 0,
            "end_offset": len(text),
            "reason": reason if reason != "fallback_center" else "full_source",
            "focus_offset": focus,
            "source": text,
        }]

    intervals: list[tuple[int, int, str, int]] = []
    for keyword in keywords:
        positions = keyword_positions(keyword)
        if not positions:
            continue
        position = next(
            (candidate for candidate in positions if candidate >= minimum_code_offset),
            positions[-1],
        )
        start = max(0, position - 380)
        end = min(len(text), position + len(keyword) + 620)
        if any(
            start < existing_end and end > existing_start
            for existing_start, existing_end, _, _ in intervals
        ):
            continue
        intervals.append((start, end, keyword, position))
        if len(intervals) >= max_windows:
            break

    if not intervals:
        head = min(2000, max_chars // 2)
        tail = min(2000, max_chars - head)
        intervals = [
            (0, head, "fallback_head", min(head // 2, max(0, head - 1))),
            (
                max(0, len(text) - tail),
                len(text),
                "fallback_tail",
                max(0, len(text) - max(1, tail // 2)),
            ),
        ]

    windows: list[dict[str, Any]] = []
    used = 0
    for start, end, reason, focus in intervals:
        remaining = max_chars - used
        if remaining <= 0:
            break
        end = min(end, start + remaining)
        source = text[start:end]
        if not source:
            continue
        local_focus = max(0, min(len(source) - 1, focus - start))
        windows.append({
            "id": f"w{len(windows) + 1}",
            "offset": start,
            "end_offset": end,
            "reason": reason,
            "focus_offset": local_focus,
            "source": source,
        })
        used += len(source)
    return windows


def repeated_live_binding_rejection(observations: list[dict[str, Any]], reason: str, unit_sha256: str) -> bool:
    """Rotate only after an identical live-binding error recurs on exact bytes.

    The first rejection can be fixed within that function. The second
    repetition indicates failed correction and justifies switching to another
    current-source unit. No lifetime retry budget is imposed.
    """
    if (reason != "removed_live_binding"
            or not re.fullmatch(r"[0-9a-f]{64}", unit_sha256)):
        return False
    return any(
        isinstance(row, dict)
        and row.get("stage") == "force_validation_feedback"
        and row.get("reason") == reason
        and row.get("rejected_unit_sha256") == unit_sha256
        for row in observations
    )


def _rejected_force_unit_hashes_by_scope(
    request: RepairRequest,
) -> tuple[set[str], set[str]]:
    """Split exact-source rejection memory into hard retry vs portfolio hints.

    A same-correction no-op/deletion must rotate away from the exact unit.
    Across later portfolio hypotheses, however, the rejected *edit* is the
    negative fact -- not proof that the source unit can never host a different
    causal repair. Portfolio hashes therefore rank the unit behind fresh
    alternatives and may be reopened only when every fresh unit is exhausted.
    """
    hard: set[str] = set()
    portfolio: set[str] = set()
    for row in request.observations or []:
        if not isinstance(row, dict) or row.get("stage") != "force_validation_feedback":
            continue
        if (row.get("reason") not in {"causally_empty_deletion", "no_op"}
                and not (row.get("reason") == "removed_live_binding"
                         and row.get("rotate_unit") is True)):
            continue
        value = str(row.get("rejected_unit_sha256") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            continue
        if str(row.get("source") or "").strip().casefold() == "brain-force-portfolio-rejected-unit":
            portfolio.add(value)
        else:
            hard.add(value)
    return hard, portfolio


def rejected_force_unit_hashes(request: RepairRequest) -> set[str]:
    """All exact-source fingerprints retained as bounded negative memory."""
    hard, portfolio = _rejected_force_unit_hashes_by_scope(request)
    return hard | portfolio


def selectable_force_units(request: RepairRequest, units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prefer fresh exact units; reopen portfolio-only units as a last resort.

    Immediate validation retries remain strict: their rejected unit never
    returns in that correction chain. A later portfolio hypothesis first sees
    every other causal unit. If none remains, it may revisit a portfolio-only
    unit, while mutation fingerprints/mechanism memory still require a
    materially different edit.
    """
    import hashlib
    hard, portfolio = _rejected_force_unit_hashes_by_scope(request)
    if not hard and not portfolio:
        return units

    viable = [
        unit for unit in units
        if hashlib.sha256(str(unit.get("source") or "").encode("utf-8")).hexdigest()
        not in hard
    ]
    if not portfolio:
        return viable
    fresh = [
        unit for unit in viable
        if hashlib.sha256(str(unit.get("source") or "").encode("utf-8")).hexdigest()
        not in portfolio
    ]
    return fresh if fresh else viable


def _force_window_kwargs_for_request(request: RepairRequest) -> dict[str, int]:
    feedback = any(
        isinstance(row, dict)
        and str(row.get("stage") or "") == "force_validation_feedback"
        for row in (request.observations or [])
    )
    context = request.provider_context or {}
    failure = str(request.failure_class or "").strip().casefold()
    # The first route-proven synthesis stays on the strict dispatcher/parser
    # pair. Once two different exact units have been rejected, continuing to
    # offer only that pair cannot produce a new causal edit. Expand the same
    # source-backed call graph rather than retrying a known no-op indefinitely.
    rejected_route_hashes = {
        str(row.get("rejected_unit_sha256") or "").strip().casefold()
        for row in (request.observations or [])
        if isinstance(row, dict)
        and row.get("stage") == "force_validation_feedback"
        and row.get("reason") in {"no_op", "causally_empty_deletion"}
        and re.fullmatch(r"[0-9a-f]{64}",
                         str(row.get("rejected_unit_sha256") or "").strip().casefold())
    }
    expanded_route_graph = failure == "route_proven_gap" and len(rejected_route_hashes) >= 2
    template_prior = context.get("runtime_template_prior")
    if (
        isinstance(template_prior, dict)
        and template_prior.get("reuseBeforeNovelBloc")
        and context.get("preferredRuntimeMutationSource")
    ):
        selection = short_media_source_focus(context['preferredRuntimeMutationSource'],
                                             context.get('live_runtime_evidence') or {})
        if selection.get('seed_admission_functions'):
            # Do not refill the admission surface with downstream validators.
            return {'max_chars': 2000, 'max_windows': 2,
                    'max_units': len(selection['seed_admission_functions'])}
        if expanded_route_graph:
            return {"max_chars": 1600, "max_windows": 2, "max_units": 4}
        if str(request.failure_class or '').casefold() == 'variant_coverage_gap' and non_improving_functions(
            context.get('preferredRuntimeMutationSource'), context.get('live_runtime_evidence') or {}
        ):
            return {'max_chars': 2000, 'max_windows': 2, 'max_units': 4}
        # Same exact unit budget for prompt, constrained-wire enum and
        # post-generation converter. Otherwise valid model unit IDs drift.
        if str(request.failure_class or "").strip().casefold() in {"chain_terminal_gap", "media_extraction_gap"}:
            return {
                "max_chars": 1600 if feedback else 2000,
                "max_windows": 2,
                "max_units": 3 if feedback else 4,
            }
        return {
            "max_chars": 900 if feedback else 1100,
            "max_windows": 1,
            "max_units": 2,
        }
    if expanded_route_graph:
        return {"max_chars": 1600, "max_windows": 2, "max_units": 4}
    # Route-proven gaps are dominated by one route/search dispatcher plus
    # its strongest selector/parser callee. Keep exactly that causal pair on
    # both initial and validation attempts. Chain/media gaps retain the wider
    # graph because their terminal parser is frequently two calls downstream.
    if failure == "route_proven_gap":
        return {"max_chars": 1100 if feedback else 1250, "max_windows": 1, "max_units": 2}
    return (
        {"max_chars": 1600, "max_windows": 2, "max_units": 3}
        if feedback
        else {"max_chars": 2000, "max_windows": 2, "max_units": 4}
    )


def _force_edit_units(
    value: Any,
    failure_class: str,
    *,
    max_chars: int = 2600,
    max_windows: int = 3,
    max_units: int = 9,
    focus_keywords: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Return exact, bounded, structurally safe edit units with causal diversity."""
    text = str(value or "")
    windows = _force_source_windows(
        text,
        failure_class,
        max_chars=max_chars,
        max_windows=max_windows,
        focus_keywords=focus_keywords,
    )
    ranked = []
    seen = set()
    family_key = str(failure_class or "").strip().casefold()
    memory_keywords = tuple(
        str(keyword).split(":", 1)[1].strip().casefold()
        for keyword in focus_keywords
        if str(keyword).startswith("memory:")
        and str(keyword).split(":", 1)[1].strip()
    )
    family_keywords = tuple(dict.fromkeys([
        *(
            str(keyword or "").strip().casefold()
            for keyword in focus_keywords
            if str(keyword or "").strip()
            and not str(keyword).startswith("memory:")
        ),
        *memory_keywords,
        *(
            str(keyword or "").strip().casefold()
            for keyword in _FORCE_SOURCE_KEYWORDS.get(family_key, ())
            if str(keyword or "").strip()
        ),
    ]))

    def safe(
        fragment: str,
        absolute: int,
        *,
        max_len: int = 320,
        allow_function: bool = False,
    ) -> bool:
        stripped = fragment.strip()
        if len(stripped) < 6 or len(stripped) > max_len:
            return False
        if not allow_function and stripped.startswith(("function ", "async function ", "class ", "else", "catch", "finally")):
            return False
        if not allow_function and "function " in stripped:
            return False
        if allow_function:
            # Literal braces inside regexes/strings are not structural braces.
            if javascript_function_end(fragment, 0) != len(fragment):
                return False
        elif stripped.count("{") != stripped.count("}"):
            return False
        if absolute > 0 and text[absolute - 1:absolute].isalnum() and text[absolute:absolute + 1].isalnum():
            return False
        end = absolute + len(fragment)
        if end < len(text) and text[end - 1:end].isalnum() and text[end:end + 1].isalnum():
            return False
        return True

    for window_index, window in enumerate(windows):
        source = str(window.get("source") or "")
        if not source:
            continue
        base = int(window.get("offset") or 0)
        focus = int(window.get("focus_offset") or 0)
        quote = ""
        escaped = False
        paren_depth = bracket_depth = 0
        statement_start = 0
        candidates = []
        for index, char in enumerate(source):
            if quote:
                if escaped:
                    escaped = False
                    continue
                if char == "\\":
                    escaped = True
                    continue
                if char == quote:
                    quote = ""
                continue
            if char in {'"', "'", "`"}:
                quote = char
                continue
            if char == "(":
                paren_depth += 1
                continue
            if char == ")":
                paren_depth = max(0, paren_depth - 1)
                continue
            if char == "[":
                bracket_depth += 1
                continue
            if char == "]":
                bracket_depth = max(0, bracket_depth - 1)
                continue
            if paren_depth or bracket_depth:
                continue
            if char in "{}\n":
                statement_start = index + 1
                continue
            if char != ";":
                continue
            left, right = statement_start, index + 1
            while left < right and source[left].isspace():
                left += 1
            while right > left and source[right - 1].isspace():
                right -= 1
            if right > left:
                candidates.append((left, right))
            statement_start = index + 1

        candidates.sort()

        # Causally named functions are available as exact bounded units when a
        # repair cannot be expressed by one or a few adjacent statements. The
        # model still selects a stable unit id; Brain owns current bytes.
        function_units: list[tuple[int, int, str]] = []
        function_pattern = re.compile(
            r"\b(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\([^)]*\)\s*\{"
        )
        for match in function_pattern.finditer(source):
            name = str(match.group(1) or "").casefold()
            # Do not hide generic provider functions from FORCE. Provider-owned
            # functions such as getStreams/extract/resolve are often the safest
            # place to invent a new bounded Bloc even when their names do not
            # contain the failure taxonomy keywords. Keyword matches still rank
            # higher below; generic complete functions remain a fallback.
            brace = source.find("{", match.start(), match.end() + 1)
            if brace < 0:
                continue
            end = javascript_function_end(source, match.start())
            if end < 0:
                continue
            fragment = source[match.start():end]
            if 24 <= len(fragment.strip()) <= 1800:
                function_units.append((match.start(), end, "function_unit"))

        expanded: list[tuple[int, int, str]] = [(left, right, "statement") for left, right in candidates]
        # Add bounded adjacent statement sequences. Gaps must be whitespace only,
        # so a sequence never crosses a brace or another structural delimiter.
        for start_index, (left, right) in enumerate(candidates):
            end = right
            for width in range(2, 5):
                next_index = start_index + width - 1
                if next_index >= len(candidates):
                    break
                next_left, next_right = candidates[next_index]
                if source[end:next_left].strip():
                    break
                end = next_right
                fragment = source[left:end]
                if len(fragment.strip()) > 700:
                    break
                expanded.append((left, end, "statement_sequence"))

        expanded.extend(function_units[:3])

        for left, right, kind in expanded:
            fragment = source[left:right]
            absolute = base + left
            key = (absolute, absolute + len(fragment))
            max_len = 1800 if kind == "function_unit" else 700 if kind == "statement_sequence" else 320
            if key in seen or not safe(
                fragment,
                absolute,
                max_len=max_len,
                allow_function=kind == "function_unit",
            ):
                continue
            seen.add(key)
            center = left + max(1, len(fragment)) // 2
            contains_focus = left <= focus < right
            distance = 0 if contains_focus else abs(center - focus)
            kind_rank = 0 if kind == "function_unit" else 1 if kind == "statement_sequence" else 2
            ranked.append(((0 if contains_focus else 1, kind_rank, distance, window_index, absolute), {
                "window_id": str(window.get("id") or ""),
                "offset": absolute,
                "end_offset": absolute + len(fragment),
                "reason": str(window.get("reason") or ""),
                "kind": kind,
                "source": fragment,
            }))

    # Compact windows can land inside a useful function and hide its declaration
    # or closing brace. Scan the complete exact provider-owned source for bounded
    # causal functions too. This expands choice, not authority: the selected bytes
    # are still exact current bytes and the deterministic sandbox remains proof.
    function_pattern = re.compile(
        r"\b(?:async\s+)?function\s+[A-Za-z_$][A-Za-z0-9_$]*\s*\([^)]*\)\s*\{"
    )
    absolute_focuses = [
        int(window.get("offset") or 0) + int(window.get("focus_offset") or 0)
        for window in windows
    ]
    for match in function_pattern.finditer(text):
        brace = text.find("{", match.start(), match.end() + 1)
        if brace < 0:
            continue
        end = javascript_function_end(text, match.start())
        if end < 0:
            continue
        fragment = text[match.start():end]
        lowered_fragment = fragment.casefold()
        if not (24 <= len(fragment.strip()) <= 1800):
            continue
        key = (match.start(), end)
        if key in seen or not safe(fragment, match.start(), max_len=1800, allow_function=True):
            continue
        seen.add(key)
        center = match.start() + max(1, len(fragment)) // 2
        nearest_index = (
            min(range(len(windows)), key=lambda index: abs(center - absolute_focuses[index]))
            if windows else 0
        )
        nearest = windows[nearest_index] if windows else {}
        focus = absolute_focuses[nearest_index] if absolute_focuses else center
        contains_focus = match.start() <= focus < end
        distance = 0 if contains_focus else abs(center - focus)
        causal_hits = sum(1 for keyword in family_keywords if keyword in lowered_fragment)
        ranked.append((
            (0 if contains_focus else 1, 0, -causal_hits, distance, nearest_index, match.start()),
            {
                "window_id": str(nearest.get("id") or "w1"),
                "offset": match.start(),
                "end_offset": end,
                "reason": "causal_function_body" if causal_hits else "generic_function_fallback",
                "kind": "function_unit",
                "source": fragment,
            },
        ))

    # Large provider helpers hide complete causal control blocks even when no
    # full function fits the 1,800-char FORCE ceiling. Expose complete, braced
    # if branches as exact current-byte units, never arbitrary cut-up snippets.
    # This is generic Brain edit-surface discovery, not a provider override.
    if family_key in {"chain_terminal_gap", "media_extraction_gap", "route_proven_gap"}:
        active_function_names = {
            str(token).split(":", 1)[1].casefold()
            for token in focus_keywords
            if str(token).startswith("function:")
        }
        control_tokens = ("media", "source", "player", "iframe", "form",
                          "stream", "m3u8", "mp4", "link", "embed", "url")
        named_functions = re.compile(
            r"\b(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\([^)]*\)\s*\{"
        )
        for func in named_functions.finditer(text):
            function_end = javascript_function_end(text, func.start())
            if function_end <= func.start() or function_end - func.start() <= 1800:
                continue
            function_name = str(func.group(1) or "").casefold()
            active_match = function_name in active_function_names
            # If an exact executed function is known, do not spend the limited
            # CPU editing budget on unrelated oversized functions.
            if active_function_names and not active_match:
                continue
            block_candidates = []
            for control in re.finditer(r"(?<![\w$])if\s*\(", text[func.end():function_end]):
                start = func.end() + control.start()
                parsed = javascript_if_block_span(text, start)
                if not parsed:
                    continue
                _, end = parsed
                if end > function_end:
                    continue
                fragment = text[start:end]
                if not (24 <= len(fragment) <= 1400):
                    continue
                if not safe(fragment, start, max_len=1400, allow_function=True):
                    continue
                lowered = fragment.casefold()
                hits = sum(1 for token in control_tokens if token in lowered)
                if not hits:
                    continue
                focus_hits = sum(1 for token in family_keywords if token in lowered)
                block_candidates.append((hits + focus_hits, start, end, fragment))
            for strength, start, end, fragment in sorted(
                block_candidates, key=lambda item: (-item[0], item[1])
            )[:2]:
                key = (start, end)
                if key in seen:
                    continue
                seen.add(key)
                nearest_index = (
                    min(range(len(windows)), key=lambda idx: abs(
                        start - (int(windows[idx].get("offset") or 0)
                                 + int(windows[idx].get("focus_offset") or 0))
                    )) if windows else 0
                )
                nearest = windows[nearest_index] if windows else {}
                ranked.append((
                    (0 if active_match or strength >= 2 else 1,
                     -1, -strength, nearest_index, start),
                    {
                        "window_id": str(nearest.get("id") or "w1"),
                        "offset": start,
                        "end_offset": end,
                        "reason": "exact_large_function_control_block",
                        "kind": "block_unit",
                        "source": fragment,
                    },
                ))

    ranked.sort(key=lambda item: item[0])

    # Reserve the two strongest whole functions, then follow a bounded two-level
    # exact local call graph before spending remaining slots on micro-units.
    # Structural provider runtimes are commonly split as
    # resolve -> search/find/current -> player/link/parser/terminal helper.
    # One-hop traversal can expose the dispatcher while still hiding the parser
    # or terminal helper that actually owns the failing response shape.
    selected = []
    selected_keys = set()
    function_rows = []
    function_by_name: dict[str, dict[str, Any]] = {}
    function_rank: dict[tuple[int, int], int] = {}
    for _, row in ranked:
        if row.get("kind") != "function_unit":
            continue
        key = (int(row.get("offset") or 0), int(row.get("end_offset") or 0))
        if key in function_rank:
            continue
        function_rank[key] = len(function_rows)
        function_rows.append(row)
        match = re.match(
            r"\s*(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
            str(row.get("source") or ""),
        )
        if match and match.group(1) not in function_by_name:
            function_by_name[match.group(1)] = row

    # When current evidence identifies a concrete structural selector/parser
    # collision, keep the editable surface on the named structural helpers.
    # Otherwise the generic route ranking may still offer resolve/detail and a
    # small model can paste parser logic into the dispatcher. This narrows choice,
    # not authority: exact bytes and downstream sandbox proof remain unchanged.
    structural_focus_name_tokens = [
        re.sub(r"[^a-z0-9_$]+", "", str(token or "").casefold())
        for token in focus_keywords
        if not str(token).startswith(("function:", "avoid_function:", "memory:"))
        if re.sub(r"[^a-z0-9_$]+", "", str(token or "").casefold())
        not in {"selector", "class"}
    ][:4]
    if structural_focus_name_tokens:
        focused_rows = []
        for row in function_rows:
            match = re.match(
                r"\s*(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
                str(row.get("source") or ""),
            )
            if not match:
                continue
            normalized_name = re.sub(r"[^a-z0-9_$]+", "", match.group(1).casefold())
            if any(token in normalized_name for token in structural_focus_name_tokens):
                focused_rows.append(row)
        if focused_rows:
            function_rows = focused_rows
            function_by_name = {}
            function_rank = {}
            for row in function_rows:
                key = (int(row.get("offset") or 0), int(row.get("end_offset") or 0))
                function_rank[key] = len(function_rank)
                match = re.match(
                    r"\s*(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
                    str(row.get("source") or ""),
                )
                if match and match.group(1) not in function_by_name:
                    function_by_name[match.group(1)] = row

    structural_gap = family_key in {"route_proven_gap", "chain_terminal_gap", "media_extraction_gap"}
    active_names = [str(token).split(":", 1)[1].casefold() for token in focus_keywords
                    if str(token).startswith("function:")]
    if active_names:
        # Current network call stacks select the executed branch. Keep the full
        # callee map so a parser without its own fetch remains editable too.
        function_rows.sort(key=lambda row: next((
            index for index, name in enumerate(active_names)
            if re.match(r"\s*(?:async\s+)?function\s+" + re.escape(name) + r"\s*\(",
                        str(row.get("source") or ""), re.I)
        ), len(active_names)))
        if 'terminal_preview_source' in focus_keywords:
            # Rejected selectors remain in the call map as read-only context,
            # but must not seed the next traversal or spend its root budget.
            avoided_names = {str(token).split(':', 1)[1].casefold() for token in focus_keywords
                             if str(token).startswith('avoid_function:')}
            def named(row, names):
                return any(re.match(r'\s*(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(',
                                    str(row.get('source') or ''), re.I) for name in names)
            function_rows = [row for row in function_rows if not named(row, avoided_names)]
            selector_rows = [row for row in function_rows if named(row, active_names)]
            # Follow the remaining selectors' own parsers, rather than refilling
            # their slots with transport utilities from already rejected roots.
            for row in selector_rows[:min(3, max_units)]:
                key = (int(row.get('offset') or 0), int(row.get('end_offset') or 0))
                if key not in selected_keys:
                    selected.append(row)
                    selected_keys.add(key)
        # A measured terminal helper can exceed the complete-function ceiling.
        # Reserve a bounded exact statement in that helper instead of silently
        # replacing it with an editable but unrelated dispatcher.
        for name in active_names:
            if len(selected) >= max_units:
                break
            reserved = False
            reserved_spans = []
            for match in re.finditer(r'\b(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(', text, re.I):
                end = javascript_function_end(text, match.start())
                if end is None or end - match.start() <= 1800:
                    continue
                for _, row in ranked:
                    if len(selected) >= max_units:
                        break
                    key = (int(row.get('offset') or 0), int(row.get('end_offset') or 0))
                    if (key not in selected_keys and match.start() < key[0] and key[1] < end and row.get('kind') != 'function_unit'
                            and not any(key[0] < right and key[1] > left for left, right in reserved_spans)):
                        selected.append(row)
                        selected_keys.add(key)
                        reserved_spans.append(key)
                        reserved = True
                        if len(reserved_spans) >= min(2, max_units):
                            break
                if reserved:
                    break
            if reserved:
                break
    # On structural gaps, reserve one strongest causal root and spend the remaining
    # budget following its local call graph. Reserving an unrelated generic helper
    # as slot two can hide the parser/terminal helper two calls downstream.
    initial_function_slots = 1 if structural_gap and max_units >= 2 else min(2, max_units)
    for row in function_rows[:initial_function_slots]:
        if len(selected) >= max_units:
            break
        key = (int(row.get("offset") or 0), int(row.get("end_offset") or 0))
        if key in selected_keys:
            continue
        selected.append(row)
        selected_keys.add(key)

    ordered_neighbors = []
    if len(selected) < max_units and function_by_name:
        role_tokens = {
            re.sub(r"[^a-z0-9_$]+", "", keyword.casefold())
            for keyword in family_keywords
            if re.sub(r"[^a-z0-9_$]+", "", keyword.casefold())
        }
        role_tokens.update({"find", "link", "server", "tab"})
        if family_key in {"chain_terminal_gap", "media_extraction_gap"}:
            role_tokens.update({"playable", "extract"})
        neighbors: dict[tuple[int, int], tuple[tuple[int, ...], dict[str, Any]]] = {}
        frontier = [(index, row, 0) for index, row in enumerate(list(selected))]
        seen_frontier: set[tuple[int, int, int]] = set()
        while frontier:
            root_index, root, depth = frontier.pop(0)
            root_key = (
                int(root.get("offset") or 0),
                int(root.get("end_offset") or 0),
                depth,
            )
            if root_key in seen_frontier or depth >= 2:
                continue
            seen_frontier.add(root_key)
            root_source = str(root.get("source") or "")
            referenced_names: list[tuple[int, str]] = [
                (match.start(), match.group(1))
                for match in re.finditer(
                    r"\b([A-Za-z_$][A-Za-z0-9_$]*)\s*\(",
                    root_source,
                )
            ]
            # Parser/terminal helpers are often passed as callbacks rather than
            # invoked directly: promise.then(parseSources), rows.map(normalize),
            # etc. Treat those named function references as causal edges too.
            referenced_names.extend(
                (match.start(), match.group(1))
                for match in re.finditer(
                    r"\.(?:then|catch|finally|map|flatMap|filter|find|some|every|forEach|reduce)"
                    r"\s*\(\s*([A-Za-z_$][A-Za-z0-9_$]*)\b",
                    root_source,
                )
            )
            seen_names: set[tuple[int, str]] = set()
            for call_index, (call_offset, name) in enumerate(
                sorted(referenced_names, key=lambda item: (item[0], item[1]))
            ):
                name_key = (call_offset, name)
                if name_key in seen_names:
                    continue
                seen_names.add(name_key)
                callee = function_by_name.get(name)
                if callee is None:
                    continue
                key = (
                    int(callee.get("offset") or 0),
                    int(callee.get("end_offset") or 0),
                )
                lowered_name = name.casefold()
                lowered_source = str(callee.get("source") or "").casefold()
                name_hits = sum(1 for token in role_tokens if token in lowered_name)
                body_hits = sum(
                    1 for keyword in family_keywords
                    if keyword in lowered_source
                )
                score = (
                    depth + 1,
                    -name_hits,
                    -body_hits,
                    root_index,
                    call_index,
                    function_rank.get(key, 9999),
                )
                if key not in selected_keys:
                    current = neighbors.get(key)
                    if current is None or score < current[0]:
                        row_copy = dict(callee)
                        row_copy["reason"] = (
                            "causal_call_neighbor"
                            if depth == 0
                            else "causal_call_neighbor_depth2"
                        )
                        neighbors[key] = (score, row_copy)
                frontier.append((root_index, callee, depth + 1))
        ordered_neighbors = [
            row for _, row in sorted(neighbors.values(), key=lambda item: item[0])
        ]
        # Structural provider failures often hide the real parser/terminal step
        # behind a dispatcher and one intermediate request helper. With the
        # normal four-unit budget, depth-1 callees alone can consume every
        # remaining slot even though a useful depth-2 function was discovered.
        # Reserve one slot for the strongest second-hop causal neighbor when
        # possible; exact-byte and sandbox authority are unchanged.
        if failure_class in {"route_proven_gap", "chain_terminal_gap"} and max_units >= 4:
            for row in ordered_neighbors:
                if row.get("reason") != "causal_call_neighbor_depth2":
                    continue
                if not any(keyword in str(row.get("source") or "").casefold() for keyword in family_keywords):
                    continue
                key = (int(row.get("offset") or 0), int(row.get("end_offset") or 0))
                if key in selected_keys:
                    continue
                selected.append(row)
                selected_keys.add(key)
                break
        for row in ordered_neighbors:
            if len(selected) >= max_units:
                break
            key = (int(row.get("offset") or 0), int(row.get("end_offset") or 0))
            if key in selected_keys:
                continue
            selected.append(row)
            selected_keys.add(key)
            if len(selected) >= max_units:
                break

    for _, row in ranked:
        if len(selected) >= max_units:
            break
        key = (int(row.get("offset") or 0), int(row.get("end_offset") or 0))
        if key in selected_keys:
            continue
        selected.append(row)
        selected_keys.add(key)

    # Keep the executed root for call-graph traversal, then rotate the offered
    # edit surface away from functions whose last proved mutation gained nothing.
    avoided = [str(token).split(':', 1)[1] for token in focus_keywords
               if str(token).startswith('avoid_function:')]
    spans = []
    for name in avoided:
        for match in re.finditer(r'\b(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(', text):
            end = javascript_function_end(text, match.start())
            if end is not None and end >= 0:
                spans.append((match.start(), end))
    selected = [row for row in selected if not any(
        start <= int(row.get('offset') or 0) and int(row.get('end_offset') or 0) <= end
        for start, end in spans
    )]
    selected_keys = {(int(row.get('offset') or 0), int(row.get('end_offset') or 0)) for row in selected}
    for row in ([*ordered_neighbors, *function_rows] if spans else []):
        if len(selected) >= max_units:
            break
        key = (int(row.get('offset') or 0), int(row.get('end_offset') or 0))
        if key in selected_keys or any(start <= key[0] and key[1] <= end for start, end in spans):
            continue
        selected.append(row)
        selected_keys.add(key)

    per_window = {}
    units = []
    for row in selected:
        wid = str(row.get("window_id") or "")
        per_window[wid] = per_window.get(wid, 0) + 1
        item = dict(row)
        item["id"] = f"{wid}u{per_window[wid]}"
        units.append(item)
    return units


def _bounded_force_experience_hints(
    rows: list[dict[str, Any]] | None, failure_class: str
) -> list[dict[str, Any]]:
    """Pass reusable mechanisms, never historical routes, identifiers or proof authority."""
    expected = str(failure_class or "").strip().casefold().replace("-", "_")
    hints = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        failure = str(row.get("failure_class") or "").strip().casefold().replace("-", "_")
        if not expected or failure != expected or str(row.get("result") or "").casefold() != "validated":
            continue
        def safe(value: Any, limit: int) -> str:
            value = str(value or "").strip().casefold()
            return value[:limit] if re.fullmatch(r"[a-z0-9_-]{2,80}", value) else ""
        strategy = safe(row.get("strategy"), 64)
        if not strategy:
            continue
        signals = [
            safe(raw, 40) for raw in (row.get("signals") or [])[:8]
            if isinstance(raw, str)
        ]
        avoid = [
            safe(raw, 40) for raw in (row.get("avoid") or [])[:6]
            if isinstance(raw, str)
        ]
        hints.append({
            "failure_class": expected,
            "strategy_hint": strategy,
            "transferable_signals": [x for x in signals if x][:3],
            "avoid": [x for x in avoid if x][:2],
            "role": "historical_strategy_hint_only",
            "proof_authority": False,
            "requires_current_network_and_playback_proof": True,
        })
        if len(hints) >= 2:
            break
    return hints



def _bounded_force_structured_provider_hints(
    rows: list[dict[str, Any]] | None, provider_id: str
) -> list[dict[str, Any]]:
    """Expose only sanitized same-provider construction shape to FORCE."""
    expected = str(provider_id or "").strip().casefold()
    hints = []
    for row in reversed(rows or []):
        if not isinstance(row, dict) or row.get("source") != "provider-structured-knowledge":
            continue
        if expected not in [
            str(value).strip().casefold() for value in (row.get("providers") or [])[:16]
        ]:
            continue
        if (
            row.get("result") != "provider_recipe_prior"
            or row.get("prior_only") is not True
            or row.get("proof_authority") is not False
        ):
            continue
        recipe = row.get("provider_recipe")
        if not isinstance(recipe, dict):
            continue

        def tokens(name: str, limit: int) -> list[str]:
            out = []
            for raw in recipe.get(name) or []:
                value = str(raw or "").strip().casefold()
                if re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,100}", value):
                    out.append(value)
                if len(out) >= limit:
                    break
            return out

        strategy = str(recipe.get("strategy") or "").strip().casefold()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_]{1,79}", strategy):
            strategy = "provider_owned_runtime"
        hints.append({
            "strategy": strategy,
            "lego_families": tokens("lego_families", 4),
            "mechanisms": tokens("mechanisms", 12),
            "route_families": tokens("route_families", 6),
            "recipe_roles": tokens("recipe_roles", 6),
            "recipe_methods": tokens("recipe_methods", 4),
            "recipe_responses": tokens("recipe_responses", 4),
            "media_types": tokens("media_types", 4),
            "has_api_recipe": recipe.get("has_api_recipe") is True,
            "has_provider_value_plan": recipe.get("has_provider_value_plan") is True,
            "has_search_request_plan": recipe.get("has_search_request_plan") is True,
            "scope": "same_provider_only",
            "role": "historical_structured_provider_construction",
            "proof_authority": False,
            "historical_source_sha_not_current_proof": True,
            "requires_current_exact_source_network_and_playback": True,
        })
        break
    return hints



_FORCE_MEMORY_MECHANISM_FOCUS = {
    "sitemap_slug_discovery": ("sitemap", "slug"),
    "inline_script_parse": ("script", "html"),
    "base64_decode": ("decode", "atob"),
    "packed_script_unpack": ("unpack", "decode"),
    "form_post": ("form", "post"),
    "hls_playlist_validation": ("hls", "m3u8"),
    "direct_media_files": ("media", "mp4"),
    "tmdb_identity": ("tmdb", "identity"),
    "season_episode_identity": ("season", "episode"),
    "embed_player_traversal": ("embed", "player"),
    "json_response_parse": ("json", "parse"),
    "alias_title_matching": ("title", "alias"),
    "request_header_replay": ("referer", "header"),
    "terminal_media_crawl": ("crawl", "media"),
}

# Provider construction memory describes every mechanism ever owned by a
# provider. Those mechanisms are not equally causal for today's failure.
# Current live functions/call stacks still outrank this mapping and exact
# current bytes remain the only mutation authority.
_FORCE_MEMORY_MECHANISMS_BY_FAILURE = {
    "route_proven_gap": (
        "sitemap_slug_discovery",
        "inline_script_parse",
        "embed_player_traversal",
        "json_response_parse",
        "request_header_replay",
    ),
    "chain_terminal_gap": (
        "terminal_media_crawl",
        "embed_player_traversal",
        "packed_script_unpack",
        "base64_decode",
        "form_post",
        "hls_playlist_validation",
        "direct_media_files",
        "json_response_parse",
        "request_header_replay",
    ),
    "media_extraction_gap": (
        "terminal_media_crawl",
        "embed_player_traversal",
        "packed_script_unpack",
        "base64_decode",
        "form_post",
        "hls_playlist_validation",
        "direct_media_files",
        "json_response_parse",
        "request_header_replay",
    ),
    "provider_transport_gap": (
        "request_header_replay",
        "form_post",
        "json_response_parse",
    ),
    "variant_coverage_gap": (
        "hls_playlist_validation",
        "direct_media_files",
        "embed_player_traversal",
        "terminal_media_crawl",
    ),
    "playback_identity_gap": (
        "tmdb_identity",
        "season_episode_identity",
        "alias_title_matching",
    ),
    "identity_mismatch": (
        "tmdb_identity",
        "season_episode_identity",
        "alias_title_matching",
    ),
}


def _force_structured_memory_focus_keywords(
    hints: list[dict[str, Any]] | None,
    failure_class: str = "",
) -> tuple[str, ...]:
    """Turn same-provider mechanisms into failure-scoped ranking hints.

    Live Sekai replay 44373031124 proved that blindly taking the alphabetically
    first provider mechanisms fed title/alias hints into a route gap and kept
    the model around the wrong sibling helper. Known failure families therefore
    expose only causally compatible mechanism tags. Unknown families retain the
    historical broad behavior. All outputs remain non-authoritative memory:
    tie-breakers; they never become current source, network or playback proof.
    """
    failure = str(failure_class or "").strip().casefold().replace("-", "_")
    preferred = _FORCE_MEMORY_MECHANISMS_BY_FAILURE.get(failure)
    out: list[str] = []
    for hint in hints or []:
        if not isinstance(hint, dict) or hint.get("proof_authority") is not False:
            continue
        available = {
            str(value or "").strip().casefold()
            for value in (hint.get("mechanisms") or [])
            if str(value or "").strip()
        }
        mechanisms = preferred if preferred is not None else tuple(sorted(available))
        for mechanism in mechanisms:
            if mechanism not in available:
                continue
            for token in _FORCE_MEMORY_MECHANISM_FOCUS.get(mechanism, ()):
                value = "memory:" + token
                if value not in out:
                    out.append(value)
                if len(out) >= 8:
                    return tuple(out)
    return tuple(out)


def _bounded_force_hosted_negative_hints(
    rows: list[dict[str, Any]] | None, provider_id: str
) -> list[dict[str, Any]]:
    """Retrieve only executed, source-pinned same-provider failed mechanisms."""
    expected = str(provider_id or "").strip().casefold()
    hints = []
    for row in reversed(rows or []):
        if not isinstance(row, dict) or row.get("source") not in {
            "hosted-executed-negative", "official-tv-executed-negative"
        }:
            continue
        providers = row.get("providers") or []
        if expected not in providers or row.get("result") != "rejected_executed_no_improvement":
            continue
        if row.get("proof_authority") is not False or row.get("prior_only") is not True:
            continue
        if row.get("source") == "official-tv-executed-negative":
            candidate = str(row.get("candidate_js_sha256") or "").strip().casefold()
            source_sha = str(row.get("source_niakvio_sha") or "").strip().casefold()
            client_sha = str(row.get("official_client_sha") or "").strip().casefold()
            if not re.fullmatch(r"[a-f0-9]{64}", candidate) or not all(
                re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (source_sha, client_sha)
            ):
                continue
            hints.append({
                "mechanism": "native_blocking_bridge_defeats_js_promise_hedge",
                "candidate_sha256_prefix": candidate[:16],
                "outcome": "executed_zero_streams_no_decoded_gain",
                "scope": "client_transport_and_common_providerbase",
                "historical_sha_not_current_proof": True,
                "proof_authority": False,
                "provider_mutation_authority": False,
                "do_not_repeat_js_only_hedge_without_nonblocking_host_bridge": True,
            })
            if len(hints) == 2:
                break
            continue
        fingerprint = str(row.get("mutation_fingerprint") or "").strip().casefold()
        mechanism = str(row.get("strategy") or "").strip().casefold()
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            continue
        if not re.fullmatch(r"[a-z0-9_-]{2,80}", mechanism):
            continue
        hints.append({
            "mechanism": mechanism[:64],
            "mutation_fingerprint": fingerprint[:16],
            "outcome": "executed_no_decoded_gain",
            "scope": "same_provider_only",
            "historical_sha_not_current_proof": True,
            "proof_authority": False,
            "never_repeat_identical_edit_without_new_evidence": True,
        })
        if len(hints) == 2:
            break
    return hints


def _bounded_force_document_hints(
    rows: list[dict[str, Any]] | None, provider_id: str, failure_class: str
) -> list[dict[str, Any]]:
    """Convey already-indexed Markdown/chat RAG to FORCE without proof authority.

    Keep the original public/private document stores and ranking. This layer
    projects at most one sanitized line per source type into the CPU-sized
    generation prompt. It never carries transcript paths, hostnames or source
    code, and never substitutes for current network + exact-byte evidence.
    """
    provider = str(provider_id or "").strip().casefold()
    failure = str(failure_class or "").strip().casefold().replace("_", " ")
    if not provider:
        return []
    private, public = [], []
    allowed_public = {
        "brain_repair_architecture", "provider_family_architecture",
        "durable_recovery_memory", "historical_provider_state",
        "core_regression", "brain_docs", "technical_docs",
        "change_history", "field_evidence", "durable_constraints",
    }
    allowed_private = {
        "private_chat_signal", "private_chat_user",
        "private_chat_assistant",
    }
    for row in rows or []:
        if not isinstance(row, dict) or row.get("proof_authority") is True:
            continue
        is_private = row.get("private_memory") is True
        role = str(row.get("role") or "")
        if role not in (allowed_private if is_private else allowed_public):
            continue
        if is_private and row.get("proof_authority") is not False:
            continue
        title = str(row.get("heading") or "")
        body = str(row.get("text") or "")
        haystack = (title + "\n" + body)
        lower = haystack.casefold()
        provider_match = re.search(
            r"(?<![a-z0-9])" + re.escape(provider) + r"(?![a-z0-9])",
            lower,
        )
        failure_match = (lower.find(failure) if failure else -1)
        # Private snippets must mention this exact provider. Public documents
        # may instead contain a directly matching generic causal failure.
        if is_private and provider_match is None:
            continue
        if not is_private and provider_match is None and failure_match < 0:
            continue
        pos = (provider_match.start() if provider_match else failure_match)
        raw_excerpt = haystack[max(0, pos - 42):pos + 205]
        clean = _sanitize_reference_source(
            redact_sensitive(raw_excerpt), provider_id, limit=245
        )
        if len(clean.strip()) < 16:
            continue
        record = {
            "source_kind": "private_chat" if is_private else "public_markdown",
            "role": role,
            "excerpt": clean,
            "historical_context_only": True,
            "proof_authority": False,
            "may_not_override_current_evidence": True,
            "never_copy_historical_routes_or_identity": True,
        }
        (private if is_private else public).append(record)
    result = []
    if private:
        result.append(private[0])
    if public:
        result.append(public[0])
    return result[:2]


def compact_force_portfolio_reservations(
    reservations: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Retain four bounded same-run hypotheses without confusing them with executions.

    The verifier knows *all* reserved mutation fingerprints. Compact prompts
    must preserve their causal labels as well, even under a 5.6K character
    budget. Never retain source bytes or give these hypotheses proof authority.
    """
    return [
        {
            "mutationFingerprintPrefix": str(row.get("mutationFingerprint") or "")[:16],
            "reservedMechanisms": [
                {
                    key: _clip(mechanism[key], 72)
                    for key in ("scope", "operation", "family", "path")
                    if key in mechanism
                }
                for mechanism in (row.get("reservedMechanisms") or [])[:1]
                if isinstance(mechanism, dict)
            ],
            "reservation_not_execution": True,
        }
        for row in (reservations or [])[-4:]
        if isinstance(row, dict)
    ]


def build_force_prompt_payload(
    request: RepairRequest,
    causal_prior: dict[str, Any] | None = None,
    mutation_policy: dict[str, Any] | None = None,
    documents: list[dict[str, Any]] | None = None,
    *,
    experiences: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Minimal provider-local context for CPU-bound Force synthesis.

    Keep the prompt bounded around current causal state and exact editable
    bytes. One high-authority field-evidence excerpt for this same provider may
    be included on the initial attempt as an implementation hint. It never
    becomes current proof and must be revalidated by NiakVIO.
    """
    prior = causal_prior or {}
    policy = mutation_policy or {}
    if not isinstance(request.provider_context, dict):
        request.provider_context = {}
    context = request.provider_context

    allowed_scopes = list(policy.get("allowed_scopes") or request.allowed_mutations or [])
    domain_focus = domain_reference_focus(context.get('live_runtime_evidence'))
    validation_feedback = next(
        (
            row
            for row in (request.observations or [])
            if isinstance(row, dict)
            and str(row.get("stage") or "") == "force_validation_feedback"
        ),
        None,
    )
    validation_feedback_reason = (
        str(validation_feedback.get("reason") or "").strip().casefold()
        if isinstance(validation_feedback, dict) else ""
    )
    function_identity_retry = validation_feedback_reason == "function_identity_changed"
    force_window_kwargs = _force_window_kwargs_for_request(request)
    runtime_template_prior = (
        context.get("runtime_template_prior")
        if isinstance(context.get("runtime_template_prior"), dict)
        else {}
    )
    exact_runtime_template = bool(
        runtime_template_prior.get("reuseBeforeNovelBloc")
        and context.get("preferredRuntimeMutationSource")
    )
    structured_provider_hints = _bounded_force_structured_provider_hints(
        experiences, request.provider_id
    )
    memory_focus_keywords = _force_structured_memory_focus_keywords(
        structured_provider_hints, request.failure_class
    )
    # This exact tuple is later passed explicitly to the constrained wire
    # schema and exact-byte converter. Never recompute memory-aware unit IDs
    # from a different focus set after the model has selected one.
    structural_focus_keywords = tuple(dict.fromkeys((
        *_force_structural_focus_keywords(request),
        *memory_focus_keywords,
    )))
    # Editable units are derived from the full bounded causal windows, but the
    # model does not need those same bytes duplicated verbatim as context.
    # Keep a smaller context view to reduce CPU prompt ingestion at fleet scale.
    route_gap = str(request.failure_class or "").strip().casefold() == "route_proven_gap"
    context_window_kwargs = (
        {"max_chars": 500, "max_windows": 1}
        if route_gap
        else (
            {"max_chars": 550, "max_windows": 1}
            if exact_runtime_template
            else (
                {"max_chars": 650, "max_windows": 1}
                if validation_feedback is not None
                else {"max_chars": 1000, "max_windows": 2}
            )
        )
    )
    registered = context.get("registered_patch_sources")
    target: dict[str, Any] = {}
    if domain_focus and 'provider_data' in allowed_scopes and isinstance(context.get('override'), dict):
        target = {
            'scope': 'provider_data',
            'path': 'provider-overrides.json > provider_patches[provider_id]',
            'source': _compact({key: value for key, value in context['override'].items() if key in {
                'official_site', 'official_hub', 'domain_substitutions',
                'runtime_domain_replacements', 'manifest_overrides'}}, string_limit=600),
        }
    elif "provider_patch" in allowed_scopes and isinstance(registered, dict) and registered:
        path, source = next(iter(registered.items()))
        target = {
            "scope": "provider_patch",
            "path": str(path)[:240],
            "source_windows": _force_source_windows(source, request.failure_class, focus_keywords=structural_focus_keywords, **context_window_kwargs),
            "editable_units": _force_edit_units(source, request.failure_class, focus_keywords=structural_focus_keywords, **force_window_kwargs),
        }
    elif "provider_js" in allowed_scopes and context.get("authored_module"):
        target = {
            "scope": "provider_js",
            "path": f"engine_v2/providers/{request.provider_id}.mjs",
            "source_windows": _force_source_windows(context.get("authored_module"), request.failure_class, focus_keywords=structural_focus_keywords, **context_window_kwargs),
            "editable_units": _force_edit_units(context.get("authored_module"), request.failure_class, focus_keywords=structural_focus_keywords, **force_window_kwargs),
        }
    elif "provider_data" in allowed_scopes and context.get("override"):
        target = {
            "scope": "provider_data",
            "path": "provider-overrides.json > provider_patches[provider_id]",
            "source": _clip(context.get("override"), 1200),
        }

    new_bloc_target: dict[str, Any] = {}
    runtime_source = (
        context.get("preferredRuntimeMutationSource")
        or context.get("runtimeMutationSource")
    )
    if runtime_source and "provider_bloc" in allowed_scopes:
        new_bloc_target = {
            "scope": "provider_bloc",
            "filename": _clip(context.get("runtimeMutationFilename"), 180),
            "source_windows": _force_source_windows(runtime_source, request.failure_class, focus_keywords=structural_focus_keywords, **context_window_kwargs),
            "editable_units": _force_edit_units(runtime_source, request.failure_class, focus_keywords=structural_focus_keywords, **force_window_kwargs),
        }

    # A rejected deletion must not be offered again, even when retry window
    # size/order changes ephemeral unit IDs. The same filter is applied to
    # constrained grammar and converter below.
    for target_data in (target, new_bloc_target):
        if isinstance(target_data, dict) and isinstance(target_data.get("editable_units"), list):
            target_data["editable_units"] = selectable_force_units(
                request, target_data["editable_units"]
            )

    if validation_feedback is not None:
        observation_source = [validation_feedback]
    else:
        # FORCE needs the current structural facts before generic census prose.
        # A stale runtime can never observe a provider's new origin/route, and a
        # nominally FULL provider can still hide announced/explored/returned
        # completeness loss. Preserve both channels explicitly under the same
        # bounded prompt budget.
        priority = (
            "current-provider-structure",
            "census-sharded-current",
            "runtime-variant-coverage-current",
            "targeted-regression-current",
            "census_current",
        )
        current = [
            row for row in (request.observations or [])
            if isinstance(row, dict)
        ]
        observation_source = []
        seen_ids: set[int] = set()
        for source in priority:
            for row in current:
                if str(row.get("source") or "") != source or id(row) in seen_ids:
                    continue
                observation_source.append(row)
                seen_ids.add(id(row))
                break
            if len(observation_source) >= 4:
                break
        if not observation_source:
            observation_source = current[:2]
    observations = [
        _compact_force_observation(row)
        for row in observation_source
        if isinstance(row, dict)
    ]
    references = []
    reference_source = (
        []
        if validation_feedback is not None
        else (context.get("validated_reference_patterns") or [])[:1]
    )
    for raw in reference_source:
        if not isinstance(raw, dict):
            continue
        references.append({
            "provider": _clip(raw.get("provider"), 80),
            "status": "FULL OK",
            "source_kind": _clip(raw.get("source_kind"), 180),
            "technical_features": [str(x)[:40] for x in (raw.get("technical_features") or [])[:8]],
            "snippet": _clip(raw.get("snippet"), 500),
            "proof_authority": False,
            "copy_policy": "pattern_reference_only",
            "novelty_allowed": True,
        })
    field_evidence = []
    if validation_feedback is None:
        provider_token = str(request.provider_id or "").strip().casefold()
        for raw in documents or []:
            if not isinstance(raw, dict):
                continue
            if str(raw.get("role") or "").strip().casefold() != "field_evidence":
                continue
            try:
                authority = int(raw.get("authority") or 0)
            except (TypeError, ValueError):
                authority = 0
            text = str(raw.get("text") or "")
            heading = str(raw.get("heading") or "")
            haystack = (heading + "\n" + text).casefold()
            if authority < 90 or not provider_token or provider_token not in haystack:
                continue
            field_evidence.append({
                "path": _clip(raw.get("path"), 180),
                "heading": _clip(heading, 180),
                "authority": authority,
                "text": _clip(text, 750),
                "same_provider_only": True,
                "proof_authority": False,
                "must_revalidate_current_network": True,
            })
            break

    force_failures = [
        {
            "lastReason": _clip(row.get("lastReason"), 180),
            "lastOutcome": _clip(row.get("lastOutcome"), 60),
            "consecutiveFailures": trusted_count(row.get("consecutiveFailures")),
            "executionObserved": row.get("executionObserved") is True,
            **{
                key: row[key]
                for key in ("lastBaselineCoverage", "lastCandidateCoverage", "lastCoverageDelta")
                if isinstance(row.get(key), dict)
            },
            "rejectedMechanisms": [
                {
                    "scope": _clip(item.get("scope"), 40),
                    "operation": _clip(item.get("operation"), 40),
                    **({"family": _clip(item.get("family"), 80)} if item.get("family") else {}),
                    **({"path": _clip(item.get("path"), 160)} if item.get("path") else {}),
                }
                for item in (row.get("lastMutationSummary") or [])[:4]
                if isinstance(item, dict)
            ],
        }
        for row in (context.get("advisor_experiment_history") or [])
        if isinstance(row, dict)
        and str(row.get("memoryRole") or "") == "force_sandbox_execution"
        and row.get("executionObserved") is not False
    ]
    force_failures = list(reversed(force_failures[-3:]))
    portfolio_reservations = []
    for observation in request.observations or []:
        if not isinstance(observation, dict) or str(observation.get("source") or "") != "brain-force-portfolio-reservation":
            continue
        for row in observation.get("value") or []:
            if not isinstance(row, dict):
                continue
            portfolio_reservations.append({
                "mutationFingerprint": _clip(row.get("mutationFingerprint"), 80),
                "reservedMechanisms": [
                    {
                        "scope": _clip(item.get("scope"), 40),
                        "operation": _clip(item.get("operation"), 40),
                        **({"family": _clip(item.get("family"), 80)} if item.get("family") else {}),
                        **({"path": _clip(item.get("path"), 160)} if item.get("path") else {}),
                    }
                    for item in (row.get("lastMutationSummary") or [])[:4]
                    if isinstance(item, dict)
                ],
            })
    portfolio_reservations = portfolio_reservations[:4]
    census = {}
    payload = {
        "provider_id": request.provider_id,
        "failure_class": request.failure_class,
        "status": request.status,
        "supported_types": list(request.supported_types or [])[:4],
        "causal_prior": {
            "target_layer": prior.get("target_layer"),
            "confidence": prior.get("confidence"),
            "strategy_prior": prior.get("strategy_prior"),
        },
        "mutation_policy": {
            "allow_mutations": bool(policy.get("allow_mutations")),
            "allowed_scopes": allowed_scopes,
            "force_abstain": bool(policy.get("force_abstain")),
            "reason": _clip(policy.get("reason"), 260),
        },
        "structural_focus": list(structural_focus_keywords)[:12],
        "runtime_variant_coverage": (
            _compact(context.get("runtime_variant_coverage"), string_limit=240)
            if isinstance(context.get("runtime_variant_coverage"), dict)
            else {}
        ),
        "current_observations": observations,
        **({
            "current_residential_provider_replay": current_replay
        } if (current_replay := _current_residential_provider_replay(request.observations)) else {}),
        **({
            "function_identity_retry_policy": (
                "Selected function identity is immutable. For function_unit, replace must contain "
                "ONLY statements inside the selected braces; never emit function or async function, "
                "never rename parameters, and never copy a sibling helper wrapper. Historical "
                "Markdown/private-chat/structured implementation hints are suppressed for this correction."
            )
        } if function_identity_retry else {}),
        "current_route_contract": (
            _compact(context.get("route_contract"), string_limit=260)
            if isinstance(context.get("route_contract"), dict)
            else {}
        ),
        "same_provider_execution_prior": (
            _compact(context.get("same_provider_execution_prior"), string_limit=260)
            if isinstance(context.get("same_provider_execution_prior"), dict)
            else {}
        ),
        "same_provider_execution_prior_policy": {
            "historical_hint_not_current_proof": True,
            "same_provider_only": True,
            "fixture_literals_removed": True,
            "must_revalidate_current_network_and_playback": True,
        },
        "current_provider_structure": (
            _compact(context.get("current_structure_evidence"), string_limit=320)
            if isinstance(context.get("current_structure_evidence"), dict)
            else {}
        ),
        "runtime_template_prior": (
            _compact(context.get("runtime_template_prior"), string_limit=260)
            if isinstance(context.get("runtime_template_prior"), dict)
            else {}
        ),
        "runtime_template_policy": {
            "reuse_shared_or_current_template_before_novel_bloc": True,
            "exact_materialized_runtime_bloc_first": bool(exact_runtime_template),
            "provider_bloc_is_last_resort": not bool(exact_runtime_template),
            "extract_repeated_protocol_into_family_renderer": True,
        },
        "prior_force_sandbox_failures": force_failures,
        **({
            "retrieved_strategy_memory": hints
        } if (hints := _bounded_force_experience_hints(
            experiences, request.failure_class
        )) else {}),
        **({
            "retrieved_structured_provider_memory": structured_provider_hints
        } if structured_provider_hints and not function_identity_retry else {}),
        **({
            "retrieved_executed_negative_memory": negative_hints
        } if (negative_hints := _bounded_force_hosted_negative_hints(
            experiences, request.provider_id
        )) else {}),
        "previous_executed_edits": _compact(
            (context.get("live_runtime_evidence") or {}).get("previous_executed_edits") or [],
            string_limit=1200,
        ),
        "current_network_evidence": network_evidence((context.get("live_runtime_evidence") or {}).get("network_evidence")),
        "current_fixture_evidence": fixture_evidence((context.get("live_runtime_evidence") or {}).get("fixture_evidence")),
        **({
            "current_causal_signatures": causal_signatures,
        } if (causal_signatures := current_causal_signatures(
            context.get("live_runtime_evidence")
        ))["signals"] else {}),
        "terminal_evidence_policy": (
            "A sampled media signature proves bytes reached the terminal probe, not playback or identity. "
            "If that fixture still returns no streams, inspect post-extraction validation, duration and "
            "request/stream metadata instead of assuming HTML extraction failed. Read/cancel errors are "
            "inconclusive. A very short MP4 compared with the expected fixture duration is a failed source: "
            "seek a different player correlated to the same episode, or abstain when none is evidenced. "
            "Never disable, bypass or weaken media or identity validation to retain a stream."
        ),
        "executed_helper_context": executed_helper_context(str(runtime_source or ''), context.get('live_runtime_evidence') or {}),
        "previous_verification": verification_feedback((context.get("live_runtime_evidence") or {}).get("previous_verification")),
        "force_portfolio_reservations": portfolio_reservations,
        "census_prior": census,
        "validated_reference_patterns": references,
        "provider_field_evidence": field_evidence,
        **({
            "retrieved_document_hints": document_hints
        } if (not function_identity_retry and (document_hints := _bounded_force_document_hints(
            documents, request.provider_id, request.failure_class
        ))) else {}),
        "field_evidence_policy": {
            "same_provider_only": True,
            "historical_hint_not_current_proof": True,
            "must_revalidate_current_network": True,
            "max_excerpts": 1,
        },
        "reference_policy": {
            "role": "optional_implementation_inspiration",
            "may_adapt_combine_or_ignore": True,
            "novel_provider_local_mechanisms_allowed": True,
            "never_copy_routes_hosts_urls_or_provider_specific_literals": True,
            "reference_is_not_proof": True,
        },
        "mutation_target": target,
        "new_bloc_target": new_bloc_target,
        "output_contract": {
            "max_edits": 1,
            "provider_local_only": True,
            "file_edit_format": "unit_id_replace" if target.get("scope") in {"provider_patch", "provider_js"} else "provider_data_mutation",
            "generated_bloc_format": "family_unit_id_replace" if new_bloc_target else None,
            "unit_id_selects_exact_current_bytes": bool(target.get("scope") in {"provider_patch", "provider_js"} or new_bloc_target),
            "model_never_copies_find_bytes": True,
            "brain_resolves_window_occurrence_by_causal_focus": True,
            "brain_resolves_global_anchor_uniqueness": True,
            "source_windows_are_exact_current_bytes": True,
            "validation_retry_context": "focused" if validation_feedback is not None else "compact_initial",
            "function_unit_replace_mode": "body_only_no_function_declaration",
        },
    }

    references = public_domain_references((context.get('live_runtime_evidence') or {}).get('public_domain_references'))
    if references:
        payload['public_domain_references'] = references
        payload['domain_candidate_policy'] = (
            'A referenced origin is an unverified domain candidate, never a repaired provider or playback proof. '
            'A 404-only failed fixture can justify a minimal provider_data domain hypothesis. '
            'Preserve protocol, duration and identity validation; external execution must prove the gain.'
        )

    if any('observed_media_probe' in row for row in payload['current_network_evidence'] +
           payload['previous_verification'].get('candidate_network', [])):
        payload['observed_media_probe_policy'] = (
            "observed_media_probe is one controlled diagnostic GET of a source declared in the parent HTML; "
            "it is never a returned or validated stream and never proves playback or episode identity. "
            "Correlate source_ref and template_ref only inside the parent event's address_scope. "
            "A complete five-second MP4 prefix remains short-source evidence for a 1440-second fixture. "
            "A 1440-second MP4 prefix is a concrete duration difference from a five-second template, "
            "so inspect source freshness and request metadata while preserving duration and identity checks. "
            "It does not establish that the declared source is valid or unused. HTTP error facts describe "
            "the control response; timeout, error, budget exhaustion and incomplete read/cancel are inconclusive. "
            "Use current_fixture_evidence and previous_verification stream counts for returned/playable outcomes."
        )

    selection_focus = short_media_source_focus(str(runtime_source or ''), context.get('live_runtime_evidence') or {})
    if selection_focus:
        payload['source_selection_focus'] = selection_focus

    # CPU-only 7B generation repeatedly exhausted its 180s request budget on
    # 9-14k-character prompts, although FORCE only needs one exact current unit.
    # Prefer real failure evidence to duplicated presentation/context. Do NOT
    # trim editable_units: prompt, constrained schema and converter must agree.
    import json

    def prompt_chars() -> int:
        return len(json.dumps(payload, ensure_ascii=True, separators=(",", ":")))

    soft_limit = 5600
    if prompt_chars() > soft_limit:
        # Immutable policy is already enforced by the system prompt and Brain.
        for key in ("field_evidence_policy", "reference_policy",
                    "runtime_template_policy"):
            payload.pop(key, None)
        # A long FORCE prompt must still state its bounded mutation format and
        # distinguish an initial proposal from a validation retry.  Dropping the
        # entire output contract makes the prompt and its verifier disagree.
        contract = payload.get("output_contract")
        if isinstance(contract, dict):
            payload["output_contract"] = {
                key: contract[key]
                for key in ("max_edits", "file_edit_format",
                            "generated_bloc_format",
                            "unit_id_selects_exact_current_bytes",
                            "source_windows_are_exact_current_bytes",
                            "validation_retry_context",
                            "function_unit_replace_mode")
                if key in contract
            }
    if prompt_chars() > soft_limit:
        # editable_units contain exact source fragments; never send them twice.
        for key in ("mutation_target", "new_bloc_target"):
            target_data = payload.get(key)
            if isinstance(target_data, dict) and target_data.get("editable_units"):
                target_data.pop("source_windows", None)
    if prompt_chars() > soft_limit:
        # Preserve one *pattern-only* example for a bounded local CPU model.
        # This is never live evidence, route authority, or permission to copy
        # foreign provider constants. Keep the default fleet behavior unchanged.
        candidates = payload.get("validated_reference_patterns") or []
        eligible = next((
            row for row in candidates
            if isinstance(row, dict)
            and row.get("status") == "FULL OK"
            and row.get("proof_authority") is False
            and row.get("copy_policy") == "pattern_reference_only"
            and isinstance(row.get("snippet"), str) and row["snippet"].strip()
        ), None)
        if (os.environ.get("NIAKVIO_FORCE_CPU_PEER_PATTERN") == "1"
                and eligible is not None):
            payload["validated_reference_patterns"] = [{
                "technical_features": [
                    _clip(value, 30) for value in
                    (eligible.get("technical_features") or [])[:4]
                ],
                "snippet": _sanitize_reference_source(
                    eligible["snippet"], str(eligible.get("provider") or ""),
                    limit=420,
                ),
                "proof_authority": False,
                "copy_policy": "pattern_reference_only",
                "must_revalidate_current_provider": True,
                "never_copy_foreign_routes_or_hosts": True,
            }]
        else:
            payload["validated_reference_patterns"] = []
        payload["provider_field_evidence"] = [
            {**row, "text": _clip(row.get("text"), 240)}
            for row in payload.get("provider_field_evidence") or []
        ][:1]
        payload["current_observations"] = payload["current_observations"][:2]
    if prompt_chars() > soft_limit:
        payload["prior_force_sandbox_failures"] = payload["prior_force_sandbox_failures"][:1]
        payload["force_portfolio_reservations"] = compact_force_portfolio_reservations(
            payload["force_portfolio_reservations"]
        )
        for field in ("runtime_variant_coverage", "current_route_contract",
                      "current_provider_structure", "runtime_template_prior"):
            value = payload.get(field)
            if value:
                payload[field] = {"summary": _clip(json.dumps(value, ensure_ascii=True), 450)}
        prior_value = payload.get("same_provider_execution_prior")
        if prior_value:
            payload["same_provider_execution_prior"] = _compact_same_provider_execution_prior(
                prior_value,
                max_recipes=3,
            )
    if prompt_chars() > soft_limit:
        # Targeted regression details can contain arbitrarily deep response
        # shapes. Keep the failure/source/stage, but bound nested fanout.
        payload["current_observations"] = [
            {
                "source": _clip(row.get("source"), 80),
                "stage": _clip(row.get("stage"), 80),
                "reason": _clip(row.get("reason"), 140),
                "instruction": _clip(row.get("instruction"), 260),
                "value": _clip(json.dumps(row.get("value") or {}, ensure_ascii=True), 520),
            }
            for row in payload["current_observations"][:2]
        ]
    # Opt-in CPU FORCE mode: preserve exact mutation unit IDs and safety policy
    # while bounding duplicated observation/helper context. This is presentation
    # compression only; current-byte validation and media proof remain external.
    if os.environ.get("NIAKVIO_FORCE_CPU_TIGHT_PROMPT") == "1" and prompt_chars() > 9600:
        editable = any(
            isinstance(payload.get(key), dict) and payload[key].get("editable_units")
            for key in ("mutation_target", "new_bloc_target")
        )
        if editable:
            # The exact editable unit already carries the executable source.
            # A second 8 KB helper copy costs CPU tokens without mutation authority.
            payload["executed_helper_context"] = []

        def short_network(rows: Any, *, count: int = 4) -> list[dict[str, Any]]:
            if not isinstance(rows, list):
                return []
            ranks = {"media": 0, "source": 1, "player": 2,
                     "episode": 3, "detail": 4, "search": 5}
            def causal_graphql_failure(row: dict[str, Any]) -> bool:
                shape = row.get("response_structure")
                if not isinstance(shape, dict) or shape.get("kind") != "json":
                    return False
                graphql = shape.get("graphql")
                return isinstance(graphql, dict) and (
                    int(graphql.get("errorCount") or 0) > 0
                    or graphql.get("dataState") == "null"
                    or bool(graphql.get("nullRoots"))
                )

            # Under a tight CPU budget, one verified GraphQL failure is more
            # causal than another identical HTML 200 from the same stage.
            # Preserve stage diversity; do not treat this as playback proof.
            ordered = sorted(
                enumerate(row for row in rows if isinstance(row, dict)),
                key=lambda pair: (
                    # Prioritize an actual failed foreign-reader transport
                    # after a GraphQL schema failure but before generic HTML
                    # successes. Sekai 44327993359 otherwise lost ENOTFOUND
                    # during the first-three-event CPU prompt reduction.
                    0 if causal_graphql_failure(pair[1]) else
                    1 if pair[1].get("error_code") in NETWORK_ERROR_CODES
                         and pair[1].get("stage") in {"player", "source", "media"}
                    else 2,
                    ranks.get(str(pair[1].get("stage") or ""), 6), pair[0]),
            )
            chosen = []
            seen_stages = set()
            for _, row in ordered:
                stage = str(row.get("stage") or "")
                if stage in seen_stages:
                    continue
                chosen.append(row)
                seen_stages.add(stage)
                if len(chosen) == count:
                    break
            if len(chosen) < count:
                for _, row in ordered:
                    if len(chosen) == count:
                        break
                    if row not in chosen:
                        chosen.append(row)

            safe_fields = (
                # Keep causally decisive provider vs foreign-player boundaries,
                # allowlisted DNS/transport errors and measured reader fanout.
                # All values already passed live_evidence.network_evidence.
                "fixture", "stage", "host", "status", "error_code",
                "announced_players", "functions",
                "address_scope", "request_ref", "response_ref", "referer_ref",
                "media_observation", "http_observation", "observed_media_probe",
                "reader_user_agent_probe", "address_refs_truncated",
                "address_trace_truncated",
            )
            out = []
            for row in chosen:
                compact = {key: row[key] for key in safe_fields if key in row}
                shape = row.get("response_structure")
                if isinstance(shape, dict):
                    summary = {
                        key: shape[key] for key in ("kind", "tags", "truncated")
                        if key in shape
                    }
                    if shape.get("kind") == "json":
                        # These fields were already validated by
                        # live_evidence.response_structure; preserve bounded
                        # schema/error diagnostics, never arbitrary values.
                        summary["fields"] = [
                            {"path": item["path"], "type": item["type"]}
                            for item in (shape.get("fields") or [])[:8]
                            if isinstance(item, dict) and "path" in item
                            and "type" in item
                        ]
                        graphql = shape.get("graphql")
                        if isinstance(graphql, dict):
                            summary["graphql"] = {
                                k: graphql[k] for k in (
                                    "errorCount", "codes", "kinds",
                                    "dataState", "nullRoots")
                                if k in graphql
                            }
                    markup = shape.get("player_markup")
                    if isinstance(markup, dict):
                        summary["player_markup"] = {
                            "rows": [
                                {key: item[key]
                                 for key in ("tag", "count", "value_kinds",
                                             "distinct_values", "address_refs")
                                 if key in item}
                                for item in (markup.get("rows") or [])[:2]
                                if isinstance(item, dict)
                            ],
                            "truncated": bool(markup.get("truncated")),
                        }
                    compact["response_structure"] = _compact(summary, string_limit=140)
                out.append(compact)
            return out

        if prompt_chars() > 9600:
            payload["current_network_evidence"] = short_network(
                payload.get("current_network_evidence"))
            feedback = payload.get("previous_verification")
            if isinstance(feedback, dict) and feedback.get("candidate_network"):
                feedback["candidate_network"] = short_network(
                    feedback.get("candidate_network"), count=2)

        if prompt_chars() > 9600:
            # Retain one response per causal stage, plus exact edit IDs.
            payload["current_network_evidence"] = (
                payload.get("current_network_evidence") or [])[:3]
            payload["current_observations"] = (
                payload.get("current_observations") or [])[:1]
            payload["provider_field_evidence"] = []
            feedback = payload.get("previous_verification")
            if isinstance(feedback, dict):
                feedback["candidate_network"] = (
                    feedback.get("candidate_network") or [])[:1]

        if prompt_chars() > 9600 and payload.get("retrieved_document_hints"):
            payload["retrieved_document_hints"] = [
                {**hint, "excerpt": _clip(hint.get("excerpt"), 110)}
                for hint in payload["retrieved_document_hints"][:1]
            ]
        if prompt_chars() > 12000:
            # Historical Markdown/chat hints are advisory and can be dropped
            # under severe CPU budget pressure, never exact editable source.
            payload.pop("retrieved_document_hints", None)
        if prompt_chars() > 12000:
            # Peer patterns are optional hints; they must never starve the
            # immutable exact-source unit of its strict CPU prompt budget.
            payload["validated_reference_patterns"] = []
        if prompt_chars() > 12000:
            # A failed FORCE proposal may return bounded validation feedback
            # while retaining a large current network trace and historical
            # strategies. Those are optional *presentation* fields. Prefer
            # one exact current edit unit and the causal execution facts.
            # Never clip, rewrite or remove the exact editable unit list.
            for hint in ("same_provider_execution_prior",
                         "same_provider_execution_prior_policy",
                         "retrieved_strategy_memory", "previous_executed_edits",
                         "runtime_variant_coverage", "current_route_contract",
                         "current_provider_structure", "runtime_template_prior",
                         "source_selection_focus"):
                payload.pop(hint, None)
            payload["current_network_evidence"] = short_network(
                payload.get("current_network_evidence"), count=2
            )
            feedback = payload.get("previous_verification")
            if isinstance(feedback, dict) and feedback.get("candidate_network"):
                feedback["candidate_network"] = short_network(
                    feedback["candidate_network"], count=1
                )
            keys = ("fixture", "category", "tmdbId", "season", "episode",
                    "duration", "status", "streamsReturned",
                    "streamsPlayable", "identityContradictions")
            payload["current_fixture_evidence"] = [
                {key: _compact(row[key], string_limit=100)
                 for key in keys if key in row}
                for row in (payload.get("current_fixture_evidence") or [])[:2]
                if isinstance(row, dict)
            ]
        if prompt_chars() > 12000:
            # No safe way to fit the remaining exact unit into this CPU slot.
            # Explicit abstention is preferable to a truncated anchor.
            raise ValueError("CPU Force prompt exceeds bounded exact-source budget")
    return payload


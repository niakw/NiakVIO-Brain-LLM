from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .contracts import RepairRequest
from .strict_counts import trusted_count
from .provider_context import build_provider_context, build_validated_reference_patterns

def _load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default

def _canon(value: object) -> str:
    return " ".join(str(value or "").strip().casefold().replace("_", " ").split())

def _provider_current_structure_evidence(payload: Any, provider_id: str) -> dict[str, Any]:
    """Project current provider structure into bounded, observation-only Brain evidence."""
    providers = payload.get("providers") if isinstance(payload, dict) else None
    if not isinstance(providers, dict):
        return {}
    wanted = _canon(provider_id)
    raw = next(
        (
            value for key, value in providers.items()
            if _canon(key) == wanted and isinstance(value, dict)
        ),
        {},
    )
    if not raw:
        return {}

    origin_host = str(raw.get("originHost") or "").strip().casefold()[:160]
    if origin_host and not all(ch.isalnum() or ch in ".-" for ch in origin_host):
        origin_host = ""

    routes: list[dict[str, Any]] = []
    for value in (raw.get("routes") or [])[:12]:
        if not isinstance(value, dict):
            continue
        path = str(value.get("path") or "").strip()
        if not path.startswith("/") or len(path) > 260:
            continue
        method = str(value.get("method") or "").strip().upper()[:12]
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "UNKNOWN", ""}:
            method = "UNKNOWN"
        role = str(value.get("role") or "").strip()[:80]
        row_out: dict[str, Any] = {"path": path}
        if method:
            row_out["method"] = method
        if role:
            row_out["role"] = role
        routes.append(row_out)

    request_keys = [
        str(value)[:48]
        for value in (raw.get("requestKeys") or [])[:24]
        if str(value)
        and str(value)[0].isalpha()
        and all(ch.isalnum() or ch in "_-" for ch in str(value))
    ]

    fanout_raw = raw.get("fanout") if isinstance(raw.get("fanout"), dict) else {}

    def bounded_int(value: Any, limit: int) -> int:
        try:
            return max(0, min(int(value or 0), limit))
        except (TypeError, ValueError):
            return 0

    group_counts = [
        bounded_int(value, 128)
        for value in (fanout_raw.get("groupVariantCounts") or [])[:16]
        if bounded_int(value, 128) > 0
    ]
    language_labels = [
        str(value)[:24].upper()
        for value in (fanout_raw.get("languageLabels") or [])[:16]
        if str(value).strip()
        and all(ch.isalnum() or ch in "_-" for ch in str(value))
    ]
    quality_height_values: set[int] = set()
    for value in (fanout_raw.get("qualityHeights") or [])[:16]:
        try:
            height = int(value)
        except (TypeError, ValueError):
            continue
        if 144 <= height <= 4320:
            quality_height_values.add(height)
    quality_heights = sorted(quality_height_values)
    fanout = {
        "groupCount": bounded_int(fanout_raw.get("groupCount"), 32),
        "groupVariantCounts": group_counts,
        "indexedVariantCount": bounded_int(fanout_raw.get("indexedVariantCount"), 512),
        "qualityHeights": quality_heights,
        "languageLabels": language_labels,
    }

    return {
        "role": "current-provider-structure-observation",
        "proofAuthority": False,
        "executionAuthority": False,
        "sourceKind": str(raw.get("sourceKind") or "manual-current-observation")[:80],
        "observedAt": str(raw.get("observedAt") or "")[:32],
        **({"originHost": origin_host} if origin_host else {}),
        "routes": routes,
        "requestKeys": request_keys,
        "fanout": fanout,
    }


def _safe_response_shape(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    kind = str(value.get("kind") or "")[:24]
    if kind not in {"json", "html", "javascript"}:
        return {}
    out: dict[str, Any] = {"kind": kind}
    if kind == "json":
        top = str(value.get("top") or "")[:24]
        if top:
            out["top"] = top
        for key, rows in value.items():
            if key == "keys" or key == "itemKeys" or key.endswith("Keys") or key.endswith("ItemKeys"):
                if isinstance(rows, list):
                    out[key] = [
                        str(item)[:48]
                        for item in rows[:16]
                        if str(item) and all(ch.isalnum() or ch in "_.:-" for ch in str(item))
                    ]
            elif key == "lengthBucket" or key.endswith("Type"):
                out[key] = str(rows)[:24]
        return out
    for key in ("sampleBytes", "forms", "iframes", "videos", "sources", "scripts", "anchors", "functions", "fetchCalls"):
        raw = value.get(key)
        if type(raw) is int:
            out[key] = max(0, min(raw, 65536 if key == "sampleBytes" else 99))
    for key, limit in (("classTokens", 16), ("idTokens", 12)):
        rows = value.get(key)
        if isinstance(rows, list):
            safe = [
                item
                for item in rows[:limit]
                if isinstance(item, str)
                and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,47}", item)
            ]
            if safe:
                out[key] = safe
    facts = value.get("classFacts")
    if isinstance(facts, list):
        safe_facts = []
        allowed_signals = {"movie", "series", "season", "episode", "download", "4k", "1080p", "720p", "year"}
        for row in facts[:8]:
            if not isinstance(row, dict):
                continue
            # Reject malformed evidence rather than manufacture a selector
            # through truncation or coercion of a JSON scalar.
            token = row.get("token")
            if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,47}", token):
                continue
            counters = {key: row.get(key, 0) for key in ("count", "selfHref", "nestedAnchors")}
            if any(type(raw) is not int for raw in counters.values()):
                continue
            raw_tags = row.get("tags")
            tags = [
                tag.lower()
                for tag in (raw_tags[:4] if isinstance(raw_tags, list) else [])
                if isinstance(tag, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,15}", tag)
            ]
            raw_signals = row.get("signals")
            safe_facts.append({
                "token": token,
                "count": max(0, min(counters["count"], 12)),
                "tags": tags,
                "selfHref": max(0, min(counters["selfHref"], 12)),
                "nestedAnchors": max(0, min(counters["nestedAnchors"], 24)),
                "signals": [
                    sig for sig in (raw_signals[:9] if isinstance(raw_signals, list) else [])
                    if isinstance(sig, str) and sig in allowed_signals
                ],
            })
        if safe_facts:
            out["classFacts"] = safe_facts
    markers = value.get("markers")
    allowed = {"next-data", "json-ld", "player", "download", "episode", "hls-literal", "mp4-literal", "turnstile", "embed"}
    if isinstance(markers, list):
        out["markers"] = [str(item) for item in markers[:12] if str(item) in allowed]
    return out


def _provider_targeted_observation(payload: Any, provider_id: str) -> dict[str, Any]:
    providers = payload.get("providers") if isinstance(payload, dict) else None
    if not isinstance(providers, dict):
        return {}
    wanted = _canon(provider_id)
    row = next(
        (
            value for key, value in providers.items()
            if _canon(key) == wanted and isinstance(value, dict)
        ),
        {},
    )
    if not row:
        return {}

    network_out: dict[str, list[dict[str, Any]]] = {}
    network = row.get("network") if isinstance(row.get("network"), dict) else {}
    for lane, values in list(network.items())[:8]:
        if not isinstance(values, list):
            continue
        safe_rows: list[dict[str, Any]] = []
        shape_index: dict[tuple[str, str, str, str], int] = {}
        for value in values[:16]:
            if not isinstance(value, dict):
                continue
            method = str(value.get("method") or "")[:12]
            host = str(value.get("host") or "")[:120]
            path = str(value.get("path") or "")[:180]
            status = value.get("status")
            shape = _safe_response_shape(value.get("shape"))
            if shape:
                signature = (
                    method,
                    host,
                    str(status),
                    json.dumps(shape, sort_keys=True, separators=(",", ":")),
                )
                prior_index = shape_index.get(signature)
                if prior_index is not None:
                    safe_rows[prior_index]["sameShapeRoutes"] = int(
                        safe_rows[prior_index].get("sameShapeRoutes") or 1
                    ) + 1
                    continue
            row_out = {
                "method": method,
                "host": host,
                "path": path,
                "status": status,
                **({"shape": shape} if shape else {}),
            }
            safe_rows.append(row_out)
            if shape:
                shape_index[signature] = len(safe_rows) - 1
            if len(safe_rows) >= 10:
                break
        if safe_rows:
            network_out[str(lane)[:40]] = safe_rows

    structure_hints: list[str] = []
    for lane, values in network_out.items():
        for value in values:
            shape = value.get("shape") if isinstance(value, dict) else None
            if not isinstance(shape, dict) or shape.get("kind") != "html":
                continue
            classes = [str(x) for x in (shape.get("classTokens") or [])[:12]]
            ids = [str(x) for x in (shape.get("idTokens") or [])[:8]]
            markers = [str(x) for x in (shape.get("markers") or [])[:8]]
            facts = []
            for fact in (shape.get("classFacts") or [])[:6]:
                if not isinstance(fact, dict):
                    continue
                bits = [
                    str(fact.get("token") or ""),
                    "count=" + str(int(fact.get("count") or 0)),
                    "selfHref=" + str(int(fact.get("selfHref") or 0)),
                    "nestedAnchors=" + str(int(fact.get("nestedAnchors") or 0)),
                ]
                tags = [str(x) for x in (fact.get("tags") or [])[:4]]
                signals = [str(x) for x in (fact.get("signals") or [])[:9]]
                if tags:
                    bits.append("tags=" + ",".join(tags))
                if signals:
                    bits.append("signals=" + ",".join(signals))
                facts.append("[" + ";".join(bits) + "]")
            parts = []
            if classes:
                parts.append("classes=" + ",".join(classes))
            if ids:
                parts.append("ids=" + ",".join(ids))
            if markers:
                parts.append("markers=" + ",".join(markers))
            if facts:
                parts.append("classFacts=" + "".join(facts))
            if parts:
                structure_hints.append(str(lane)[:40] + ":" + ";".join(parts))
            break

    return {
        "debugStages": row.get("debugStages") or {},
        "statuses": row.get("statuses") or {},
        "verifiedLanes": [str(x)[:40] for x in (row.get("verifiedLanes") or [])[:8]],
        "playableLanes": [str(x)[:40] for x in (row.get("playableLanes") or [])[:8]],
        "contradictions": int(row.get("contradictions") or 0),
        "sampleTitles": {
            str(lane)[:40]: [str(x)[:120] for x in values[:8]]
            for lane, values in (row.get("sampleTitles") or {}).items()
            if isinstance(values, list)
        },
        "network": network_out,
        "structureHints": structure_hints[:8],
    }

def _provider_sharded_observation(payload: Any, provider_id: str) -> dict[str, Any]:
    """Project exact current sharded-census rows into the bounded targeted shape."""
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}
    wanted = _canon(provider_id)
    debug_stages: dict[str, str] = {}
    statuses: dict[str, str] = {}
    network: dict[str, list[dict[str, Any]]] = {}
    sample_titles: dict[str, list[str]] = {}
    fanout: dict[str, dict[str, Any]] = {}
    verified_lanes: list[str] = []
    playable_lanes: list[str] = []
    contradictions = 0

    for row in rows:
        if not isinstance(row, dict) or _canon(row.get("provider_id")) != wanted:
            continue
        lane = str(row.get("semantic_type") or "")[:40]
        if not lane:
            continue
        stage = str(row.get("debug_stage") or "")[:80]
        status = str(row.get("status") or "")[:80]
        if stage:
            debug_stages[lane] = stage
        if status:
            statuses[lane] = status
        contradictions += max(0, int(row.get("contradictions") or 0))
        if row.get("verified") is True and lane not in verified_lanes:
            verified_lanes.append(lane)
        if row.get("playable") is True and lane not in playable_lanes:
            playable_lanes.append(lane)
        titles = [
            str(value)[:120]
            for value in (row.get("sample_titles") or [])
            if str(value).strip()
        ][:8]
        if titles:
            sample_titles[lane] = titles

        fanout_state = str(row.get("variant_fanout_state") or "")[:80].casefold()
        announced_players = max(0, int(row.get("announced_player_candidates") or 0))
        announced_variants = max(0, int(row.get("announced_variant_candidates") or 0))
        explored_requests = max(0, int(row.get("explored_player_requests") or 0))
        streams_returned = max(0, int(row.get("streams_returned") or row.get("raw") or 0))
        if (
            fanout_state
            or announced_players
            or announced_variants
            or explored_requests
        ):
            fanout[lane] = {
                "streamsReturned": streams_returned,
                "streamsPlayable": max(0, int(row.get("playable") or 0)),
                "streamsVerified": max(0, int(row.get("verified") or 0)),
                "announcedPlayerCandidates": announced_players,
                "announcedVariantCandidates": announced_variants,
                "announcedPlayerHosts": [
                    str(value)[:160].casefold()
                    for value in (row.get("announced_player_hosts") or [])[:24]
                    if str(value).strip()
                ],
                "announcedQualityHeights": [
                    int(value)
                    for value in (row.get("announced_quality_heights") or [])[:12]
                    if str(value or "").isdigit() and int(value) > 0
                ],
                "exploredPlayerRequests": explored_requests,
                "exploredPlayerHosts": [
                    str(value)[:160].casefold()
                    for value in (row.get("explored_player_hosts") or [])[:24]
                    if str(value).strip()
                ],
                "state": fanout_state,
                "fixtureTitle": str(row.get("fanout_fixture_title") or row.get("fixture_title") or "")[:160],
            }

        safe_fetches: list[dict[str, Any]] = []
        for fetch in (row.get("debug_fetches") or [])[:16]:
            if not isinstance(fetch, dict):
                continue
            raw_url = str(fetch.get("response_url") or fetch.get("url") or "")
            try:
                parsed = urlsplit(raw_url)
            except ValueError:
                continue
            host = str(parsed.hostname or "")[:120]
            path = str(parsed.path or "/")[:180]
            shape = _safe_response_shape(fetch.get("response_shape") or fetch.get("shape"))
            safe_fetches.append({
                "method": str(fetch.get("method") or "")[:12],
                "host": host,
                "path": path,
                "status": fetch.get("status"),
                **({"shape": shape} if shape else {}),
            })
        if safe_fetches:
            network[lane] = safe_fetches

    if not debug_stages and not statuses and not network and not fanout:
        return {}
    result = _provider_targeted_observation(
        {
            "providers": {
                provider_id: {
                    "debugStages": debug_stages,
                    "statuses": statuses,
                    "verifiedLanes": verified_lanes,
                    "playableLanes": playable_lanes,
                    "contradictions": contradictions,
                    "sampleTitles": sample_titles,
                    "network": network,
                }
            }
        },
        provider_id,
    )
    if fanout:
        result["fanout"] = fanout
    return result


def _dynamic_variant_coverage_gap(observation: dict[str, Any]) -> bool:
    """Treat current multi-player/server census evidence as repairable completeness debt."""
    fanout = observation.get("fanout") if isinstance(observation, dict) else None
    if not isinstance(fanout, dict):
        return False
    gap_states = {
        "announced-not-explored",
        "explored-not-resolved",
        "returned-subset",
        "quality-gap",
    }
    for raw in fanout.values():
        if not isinstance(raw, dict):
            continue
        announced = max(0, int(raw.get("announcedVariantCandidates") or 0))
        returned = max(0, int(raw.get("streamsReturned") or 0))
        state = str(raw.get("state") or "").strip().casefold()
        if announced >= 2 and (state in gap_states or returned < announced):
            return True
    return False


_USER_CLIENT_OBSERVATION_STATES = frozenset({
    "stream-played", "stream-returned", "not-in-stream-list",
    "stream-playback-failed", "provider-disabled-in-ui",
    "provider-not-installed", "unknown",
})
_USER_CLIENT_NAMES = frozenset({
    "desktop-macos", "desktop-windows", "android-tv",
    "android-mobile", "ios", "unspecified",
})


def _provider_user_client_field_observation(
    payload: Any,
    provider_id: str,
    *,
    active_manifest_scopes: list[str] | None = None,
) -> dict[str, Any]:
    """Sanitize user field observations; never turn a report into current proof.

    A Desktop stream playing and an Android TV stream missing can be a client,
    manifest-cache, media-type, runtime, network, or display difference. Without
    the installed build and executed JS hash, this is diagnosis context only.
    """
    if (
        not isinstance(payload, dict)
        or payload.get("schemaVersion") != 1
        or payload.get("authority") != "non-authoritative-user-field-report"
        or payload.get("proofAuthority") is not False
        or payload.get("publicationAuthority") is not False
        or payload.get("sourceBundleVerified") is not False
    ):
        return {}
    wanted = _canon(provider_id)
    reported = str(payload.get("reportedOn") or "")
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", reported):
        return {}
    for row in (payload.get("rows") or [])[:50]:
        if not isinstance(row, dict) or _canon(row.get("provider")) != wanted:
            continue
        if row.get("fixtureKnown") is not False:
            # Unknown user fixture cannot be silently assigned from a previous
            # assistant test request or synthetic Retest fixture.
            continue
        clients: list[dict[str, Any]] = []
        for item in (row.get("clients") or [])[:6]:
            if not isinstance(item, dict):
                continue
            client = str(item.get("client") or "")
            result = str(item.get("observation") or "")
            if client not in _USER_CLIENT_NAMES or result not in _USER_CLIENT_OBSERVATION_STATES:
                continue
            observed_count = item.get("streamCountObserved")
            audio = item.get("audioLanguagesObserved")
            languages = [
                value.casefold() for value in (audio if isinstance(audio, list) else [])[:8]
                if isinstance(value, str) and re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8}){0,2}", value)
            ][:4]
            clients.append({
                "client": client,
                "observation": result,
                "streamCountObserved": (
                    min(20, observed_count) if type(observed_count) is int
                    and 0 <= observed_count <= 20 else None
                ),
                "audioLanguagesObserved": languages,
            })
        if not clients:
            continue
        scopes = sorted({
            scope for scope in (active_manifest_scopes or [])
            if scope in {
                "manifest.json", "vf/manifest.json",
                "no-anime/manifest.json", "vf-no-anime/manifest.json",
            }
        })
        states = {x["observation"] for x in clients}
        return {
            "authority": "historical-user-report-only",
            "reportedOn": reported,
            "provider": wanted,
            "fixtureKnown": False,
            "executedJsKnown": False,
            "installedManifestKnown": False,
            "appBuildKnown": False,
            "activeManifestScopesAtCheckout": scopes,
            "clients": clients,
            "crossClientVisibilityDiscrepancy": (
                "stream-played" in states and "not-in-stream-list" in states
            ),
            "nextDiagnosticStages": [
                "installed_manifest_and_scraper_enabled",
                "media_type_and_client_selection",
                "native_getstreams_invocation",
                "network_and_terminal_media",
                "stream_ui_render_and_audio",
            ],
            "proofAuthority": False,
            "publicationAuthority": False,
            "mutationAuthority": False,
        }
    return {}


_RETEST_IDENTITY_REASONS = frozenset({
    "insufficient_identity_metadata", "duration_incomplete_hls",
    "duration_unavailable", "fixture_duration_mismatch",
    "provider_tmdb_route_mismatch", "wrong_season_episode", "wrong_episode",
    "forbidden_title_alias", "media_filename_title_mismatch",
    "strong_title_mismatch", "expected_title_alias", "season_episode_match",
    "episode_match", "provider_tmdb_direct_route",
})


def _provider_retest_observation(
    payload: Any,
    census: Any,
    provider_id: str,
    *,
    current_bundle_sha256: str = "",
) -> dict[str, Any]:
    """Bind sanitized Retest failure reasons to exact current JS and census run.

    A GitHub workflow success or one playable URL never grants a provider
    correctness, identity or client-playback assertion. Historical receipts
    and wrong-source-row data fail closed.
    """
    if not isinstance(payload, dict) or not isinstance(census, dict):
        return {}
    current_digest = str(current_bundle_sha256 or "").strip().casefold()
    if not re.fullmatch(r"[a-f0-9]{64}", current_digest):
        return {}
    source_run = str(payload.get("sourceCensusRunId") or "")
    source_sha = str(payload.get("sourceNiakvioSha") or "")
    if (
        payload.get("schemaVersion") != 1
        or payload.get("authority") != "current-retest-observation-only"
        or payload.get("proofAuthority") is not False
        or payload.get("publicationAuthority") is not False
        or not source_run.endswith("-retest")
        or source_run != str(census.get("runId") or "")
        or not re.fullmatch(r"[a-f0-9]{40}", source_sha)
        or source_sha != str(census.get("triggerSha") or "")
    ):
        return {}
    wanted = _canon(provider_id)
    current = next(
        (row for row in census.get("providers") or []
         if isinstance(row, dict) and _canon(row.get("provider")) == wanted), {}
    )
    if current.get("testedThisRun") is not True or current.get("status") == "DISABLED":
        return {}
    for row in (payload.get("rows") or [])[:8]:
        if not isinstance(row, dict) or _canon(row.get("provider")) != wanted:
            continue
        if (
            str(row.get("providerArtifactSha256") or "").strip().casefold()
            != current_digest
            or row.get("proofAuthority") is not False
            or row.get("publicationAuthority") is not False
            or row.get("nativePlaybackAuthority") is not False
        ):
            continue
        fixture = row.get("fixture") if isinstance(row.get("fixture"), dict) else {}
        def bounded(value: Any) -> int:
            return min(10000, max(0, value)) if type(value) is int else 0
        lane = str(row.get("lane") or "")
        status = str(row.get("status") or "")
        stage = str(row.get("debugStage") or "")
        if lane not in {"movie", "tv", "anime"}:
            lane = ""
        return {
            "source": "same-js-current-retest",
            "lane": lane,
            "status": status[:48] if re.fullmatch(r"[a-z_]+", status) else "",
            "debugStage": stage[:64] if re.fullmatch(r"[a-z_]+", stage) else "",
            "fixture": {
                "mediaType": lane,
                "tmdbId": str(fixture.get("tmdbId") or "")[:12] if str(fixture.get("tmdbId") or "").isdigit() else "",
                "season": bounded(fixture.get("season")),
                "episode": bounded(fixture.get("episode")),
            },
            "raw": bounded(row.get("raw")),
            "playable": bounded(row.get("playable")),
            "verified": bounded(row.get("verified")),
            "identityReasons": [
                v for v in (row.get("identityReasons") or [])[:12]
                if isinstance(v, str) and v in _RETEST_IDENTITY_REASONS
            ],
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
        }
    return {}


_CAUSAL_DIAGNOSTIC_LAYERS = frozenset({
    "unknown", "core", "client", "runtime", "network", "provider",
    "pipeline", "harness", "environment", "brain",
})
_CAUSAL_DIAGNOSTIC_STATUSES = frozenset({
    "completed", "abstained", "model_error", "route_only",
})


def _provider_causal_diagnostic_priors(
    payload: Any, provider_id: str, *, current_bundle_sha256: str = ""
) -> list[dict[str, Any]]:
    """Re-use past model diagnoses only for the same exact JS bytes.

    The guidance branch is historical and no hypothesis upgrades client
    playback, provider mutation, publisher authority or current facts.
    Free-text LLM output and private data are never ingested from this lane.
    """
    if (
        not isinstance(payload, dict)
        or payload.get("schemaVersion") != 1
        or payload.get("authority") != "brain-source-pinned-causal-hypotheses-only"
        or any(payload.get(key) is not False for key in (
            "proofAuthority", "publicationAuthority",
            "providerMutationAuthority", "nativePlaybackAuthority",
            "privateContentRetained",
        ))
    ):
        return []
    wanted = _canon(provider_id).replace(" ", "-")
    current_digest = str(current_bundle_sha256 or "").strip().casefold()
    if not re.fullmatch(r"[a-f0-9]{64}", current_digest):
        return []
    accepted: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in (payload.get("rows") or [])[:1400]:
        if not isinstance(row, dict):
            continue
        strategy = str(row.get("strategy") or "")
        failure = str(row.get("failureClass") or "")
        model_status = str(row.get("modelStatus") or "")
        source_sha = str(row.get("sourceNiakvioSha") or "")
        brain_sha = str(row.get("brainLlmSha") or "")
        if (
            _canon(row.get("providerId")).replace(" ", "-") != wanted
            or str(row.get("providerArtifactSha256") or "") != current_digest
            or row.get("historicalOnly") is not True
            or any(row.get(key) is not False for key in (
                "proofAuthority", "publicationAuthority",
                "providerMutationAuthority", "nativePlaybackAuthority",
            ))
            or not re.fullmatch(r"[a-f0-9]{40}", source_sha)
            or not re.fullmatch(r"[a-f0-9]{40}", brain_sha)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", strategy)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", failure)
            or model_status not in _CAUSAL_DIAGNOSTIC_STATUSES
        ):
            continue
        key = (source_sha, strategy)
        if key in seen:
            continue
        seen.add(key)
        routing_layer = str(row.get("routingLayer") or "")
        hypothesis_layer = str(row.get("hypothesisLayer") or "")
        accepted.append({
            "source": "same-js-historical-brain-causal-hypothesis",
            "strategy": strategy,
            "failureClass": failure,
            "routingLayer": (
                routing_layer if routing_layer in _CAUSAL_DIAGNOSTIC_LAYERS else "unknown"
            ),
            "hypothesisLayer": (
                hypothesis_layer if hypothesis_layer in _CAUSAL_DIAGNOSTIC_LAYERS else "unknown"
            ),
            "modelStatus": model_status,
            "historicalOnly": True,
            "proofAuthority": False,
            "publicationAuthority": False,
            "providerMutationAuthority": False,
            "nativePlaybackAuthority": False,
        })
        if len(accepted) >= 4:
            break
    return accepted


def _provider_retest_history_observations(
    payload: Any,
    provider_id: str,
    *,
    current_bundle_sha256: str = "",
    current_census_run_id: str = "",
) -> list[dict[str, Any]]:
    """Retain old failures on unchanged JS, explicitly historical and non-authoritative.

    Source SHA/census freshness is intentionally NOT promoted by this lane.
    Only exact current-bundle-byte matches are usable as negative hypotheses.
    """
    if not isinstance(payload, dict) or payload.get("schemaVersion") != 1:
        return []
    if (
        payload.get("authority") != "historical-exact-bundle-diagnostics-only"
        or payload.get("proofAuthority") is not False
        or payload.get("publicationAuthority") is not False
    ):
        return []
    digest = str(current_bundle_sha256 or "").strip().casefold()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        return []
    wanted = _canon(provider_id)
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in (payload.get("rows") or [])[:1400]:
        if not isinstance(row, dict):
            continue
        run = str(row.get("sourceCensusRunId") or "")
        sha = str(row.get("sourceNiakvioSha") or "")
        if (
            _canon(row.get("provider")) != wanted
            or str(row.get("providerArtifactSha256") or "").strip().casefold() != digest
            or run == current_census_run_id
            or not re.fullmatch(r"\d+-retest", run)
            or not re.fullmatch(r"[0-9a-f]{40}", sha)
            or row.get("proofAuthority") is not False
            or row.get("publicationAuthority") is not False
            or row.get("nativePlaybackAuthority") is not False
            or run in seen
        ):
            continue
        seen.add(run)
        def bounded(value: Any) -> int:
            return min(10000, max(0, value)) if type(value) is int else 0
        lane = str(row.get("lane") or "")
        if lane not in {"movie", "tv", "anime"}:
            continue
        output.append({
            "source": "historical-exact-js-retest",
            "sourceCensusRunId": run,
            "lane": lane,
            "playable": bounded(row.get("playable")),
            "verified": bounded(row.get("verified")),
            "identityReasons": [
                value for value in (row.get("identityReasons") or [])[:12]
                if isinstance(value, str) and value in _RETEST_IDENTITY_REASONS
            ],
            "historicalOnly": True,
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
        })
        if len(output) >= 4:
            break
    return output


def _source_pinned_movie_positive_stage_debt(row: dict[str, Any], lane: str) -> str:
    """Bounded stage-only receipt for a verified positive official movie route.

    A source-owned positive extraction can coexist with a false movie title or
    short trailer. Keep those different *negative debts* in source-pinned
    memory, never certify them or copy titles, tokens, URLs or player media.
    """
    if not (
        lane == "movie"
        and row.get("appSelected") is True
        and row.get("nativeExtractionPositiveObserved") is True
        and row.get("nativeExtractionZeroObserved") is not True
        and type(row.get("nativeExtractionReturnedCount")) is int
        and 0 < row["nativeExtractionReturnedCount"] <= 10000
    ):
        return "none"
    tasks = row.get("nativeProofDebtTasks")
    if not isinstance(tasks, list):
        return "none"
    states = row.get("playerStates") or []
    candidates: set[str] = set()
    for task in tasks[:8]:
        if not isinstance(task, dict):
            continue
        if not (
            task.get("kind") == "missing_media_identity_or_transport_proof"
            and task.get("causalHypothesisStatus") == "unproven"
            and task.get("peerFixture") in ("", None)
            and all(task.get(flag) is False for flag in (
                "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
                "providerMutationAuthority", "providerJsMutationAllowed",
                "rawAddressRetained",
            ))
        ):
            continue
        if ("ready" in states and task.get("blockedStage") == "conflicting_evidence"
                and task.get("nextEvidenceTool") == "identity_provenance_reconciliation"):
            candidates.add("ready_identity_conflict")
        elif ("short_media" in states
              and task.get("blockedStage") == "node_native_stream_hash_unmatched"
              and task.get("nextEvidenceTool") == "node_native_final_media_receipt"):
            candidates.add("short_media_unjoined")
    return next(iter(candidates)) if len(candidates) == 1 else "none"


def _source_pinned_movie_title_debt(row: dict[str, Any], lane: str) -> dict[str, Any] | None:
    """A narrow, non-promoting projection of NiakVIO's verified negative memory.

    Never copy arbitrary task strings, movie titles, HLS addresses or a model's
    claimed media identity. The upstream ledger already checks exact provider
    bytes and source/fixture correspondence before supplying this observation.
    """
    if lane != "movie" or row.get("nativeExtractionPositiveObserved") is not True:
        return None
    tasks = row.get("nativeProofDebtTasks")
    if not isinstance(tasks, list):
        return None
    valid = []
    for task in tasks[:4]:
        if not isinstance(task, dict):
            continue
        if not (
            task.get("kind") == "missing_media_identity_or_transport_proof"
            and task.get("blockedStage") == "stream_identity_unverified"
            and task.get("nextEvidenceTool") == "provider_owned_movie_title_and_runtime"
            and task.get("temporalState") in {
                "not_observed", "transition_into_visible_scene_unverified",
                "changing_visible_scene_candidate", "visual_transition_unverified",
            }
            and task.get("contextRelation") in {
                "not_run", "empty_context", "overlap_observed",
                "no_exact_overlap", "minimal_failed", "invalid_comparison",
            }
            and task.get("causalHypothesisStatus") == "unproven"
            and task.get("peerFixture") in ("", None)
            and all(task.get(flag) is False for flag in (
                "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
                "providerMutationAuthority", "providerJsMutationAllowed",
                "rawAddressRetained",
            ))
        ):
            continue
        valid.append(task)
    if len(valid) != 1:
        return None
    return {
        "kind": "missing_media_identity_or_transport_proof",
        "blockedStage": "stream_identity_unverified",
        "nextEvidenceTool": "provider_owned_movie_title_and_runtime",
        "temporalState": valid[0]["temporalState"],
        "proofAuthority": False,
        "publicationAuthority": False,
        "nativePlaybackAuthority": False,
        "providerMutationAuthority": False,
    }



_PORTFOLIO_SOURCE_STATES = frozenset({
    "validated", "site_validated", "retained_last_known_good",
    "hub_unresolved", "direct_unresolved", "pending_confirmation", "inconclusive",
})
_PORTFOLIO_SOURCE_KINDS = frozenset({
    "hub", "telegram_public", "redirect", "source_redirect",
    "search_confirmed", "curated_direct", "unknown",
})


def _provider_portfolio_authority_observation(payload: Any, provider_id: str) -> dict[str, Any]:
    """Admit one sanitized fleet source diagnosis as historical-only context.

    The report has no independent current provider JS digest, unlike actual
    NuvioTV receipts. It can rank *what to investigate*, never authorize a
    provider patch, classify an origin as healthy, or certify media playback.
    """
    if not isinstance(payload, dict) or (
        payload.get("schemaVersion") != 1
        or payload.get("authority") != "independent-github-source-diagnostic-only"
        or any(payload.get(k) is not False for k in (
            "proofAuthority", "publicationAuthority", "providerMutationAuthority",
            "nativePlaybackAuthority",
        ))
    ):
        return {}
    sha = str(payload.get("sourceNiakvioSha") or "")
    run = str(payload.get("sourceRunId") or "")
    census = str(payload.get("sourceCensusRunId") or "")
    rows = payload.get("rows")
    if (not re.fullmatch(r"[a-f0-9]{40}", sha)
            or not run.isdigit()
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", census)
            or not isinstance(rows, list) or not 1 <= len(rows) <= 400
            or type(payload.get("providerCount")) is not int
            or payload["providerCount"] != len(rows)):
        return {}
    wanted = _canon(provider_id).replace("_", "-")
    matching = [r for r in rows if isinstance(r, dict) and r.get("provider") == wanted]
    if len(matching) != 1:
        return {}
    row = matching[0]
    state = row.get("state")
    kind = row.get("sourceKind")
    count = row.get("candidateCount")
    if (state not in _PORTFOLIO_SOURCE_STATES
            or kind not in _PORTFOLIO_SOURCE_KINDS
            or type(count) is not int or not 0 <= count <= 64
            or type(row.get("siteCandidateObserved")) is not bool
            or any(row.get(k) is not False for k in (
                "officialClientVerified", "proofAuthority",
                "publicationAuthority", "providerMutationAuthority",
                "nativePlaybackAuthority", "rawAddressRetained",
            ))):
        return {}
    return {
        "source": "independent-github-source-diagnostic-only",
        "provider": wanted,
        "state": state,
        "sourceKind": kind,
        "candidateCount": count,
        "siteCandidateObserved": row["siteCandidateObserved"],
        "sourceRunId": run,
        "sourceCensusRunId": census,
        "sourceNiakvioSha": sha,
        "historicalOnly": True,
        "officialClientVerified": False,
        "proofAuthority": False,
        "publicationAuthority": False,
        "nativePlaybackAuthority": False,
        "providerMutationAuthority": False,
    }

_ANDROID_TV_STATES = frozenset({
    "ready", "playing", "error", "short_media", "buffering", "unknown",
    "ended", "timeout", "not_reached", "paused",
})
_ANDROID_TV_ERRORS = frozenset({
    "none", "reference_error", "type_error", "syntax_error", "timeout",
    "network_error", "http_error", "unspecified_js_exception",
})


def _source_pinned_tv_subtitle_ui_gap(row: dict[str, Any]) -> bool:
    """Source-pinned Media3 subtitles not visible in the official UI.

    Only diagnostic authority: neither extracted streams nor supported
    formats prove UI-selectable subtitles or a correct episode. Keep
    source/run/byte attestation and reject malformed or privileged witnesses.
    """
    if not (
        row.get("appSelected") is True
        and row.get("nativeExtractionPositiveObserved") is True
        and row.get("nativeExtractionZeroObserved") is not True
        and "ready" in (row.get("playerStates") or [])
    ):
        return False
    witnesses = row.get("nativeTvMedia3TrackEvidence")
    if not isinstance(witnesses, list) or not 1 <= len(witnesses) <= 4:
        return False
    matches = []
    for item in witnesses:
        if not isinstance(item, dict):
            return False
        if any(item.get(k) is not False for k in (
            "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
            "providerJsMutationAllowed", "contentIdentityAuthority",
            "rawAddressRetained",
        )):
            return False
        if (type(item.get("index")) is not int
            or not 0 <= item["index"] <= 3
            or type(item.get("sourceLogIndex")) is not int
            or not 0 <= item["sourceLogIndex"] < 512):
            return False
        if item.get("media3TrackState") != "observed":
            continue
        values = [item.get(k) for k in (
            "media3TextFormats", "media3TextSupported",
            "media3TextSelected", "uiSubtitleTrackCount",
        )]
        if any(type(n) is not int for n in values):
            return False
        formats, supported, selected, ui = values
        if not 0 <= selected <= supported <= formats <= 2048:
            return False
        if item.get("subtitleUiObserverGap") is True and supported >= 1 and ui == 0:
            if (item.get("diagnosis") != "native_tracks_present_but_tv_ui_unverified"
                or item.get("nextEvidenceTool") != "official_player_track_menu_vs_media3"):
                return False
            matches.append((item["sourceLogIndex"], item["index"]))
    return len(matches) == 1


def _source_pinned_tv_audio_ui_gap(row: dict[str, Any]) -> bool:
    """Retain ONE real Media3-vs-Compose UI discrepancy, not provider guilt.

    NiakVIO's ingestor already bound these rows to the same source log index,
    exact published bytes and selected native reader. Revalidate the compact
    authority and count contract before crossing into the external Brain.
    No URL, signed HLS token, track label or user data crosses this bridge.
    """
    if not (
        row.get("appSelected") is True
        and row.get("nativeExtractionPositiveObserved") is True
        and row.get("nativeExtractionZeroObserved") is not True
        and "ready" in (row.get("playerStates") or [])
    ):
        return False
    witnesses = row.get("nativeTvMedia3TrackEvidence")
    if not isinstance(witnesses, list) or not 1 <= len(witnesses) <= 4:
        return False
    matching = []
    for item in witnesses:
        if not isinstance(item, dict):
            return False
        if any(item.get(k) is not False for k in (
            "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
            "providerJsMutationAllowed", "contentIdentityAuthority",
            "rawAddressRetained",
        )):
            return False
        if (type(item.get("index")) is not int
            or not 0 <= item["index"] <= 3
            or type(item.get("sourceLogIndex")) is not int
            or not 0 <= item["sourceLogIndex"] < 512):
            return False
        if item.get("media3TrackState") != "observed":
            continue
        counts = [item.get(k) for k in (
            "media3AudioFormats", "media3AudioSupported",
            "media3AudioSelected", "uiAudioTrackCount",
        )]
        if any(type(n) is not int for n in counts):
            return False
        formats, supported, selected, ui = counts
        if not 0 <= selected <= supported <= formats <= 2048:
            return False
        if item.get("audioUiObserverGap") is True and supported >= 2 and selected >= 1 and ui == 0:
            if (item.get("diagnosis") != "native_tracks_present_but_tv_ui_unverified"
                or item.get("nextEvidenceTool") != "official_player_track_menu_vs_media3"):
                return False
            matching.append((item["sourceLogIndex"], item["index"]))
    return len(matching) == 1


def _source_pinned_tv_media_identity_join_gap(row: dict[str, Any]) -> bool:
    """Source-bound READY media and an unresolved Node/native media join."""
    if not (
        row.get("appSelected") is True
        and row.get("nativeExtractionPositiveObserved") is True
        and row.get("nativeExtractionZeroObserved") is not True
        and type(row.get("nativeExtractionReturnedCount")) is int
        and 0 < row["nativeExtractionReturnedCount"] <= 10000
        and isinstance(row.get("playerStates"), list)
        and "ready" in row["playerStates"]
        and row.get("requestType") in {"movie", "tv", "anime"}
        and all(row.get(k) is False for k in (
            "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
            "providerMutationAuthority",
        ))
    ):
        return False
    tasks = row.get("nativeProofDebtTasks")
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 8:
        return False
    matches = []
    for task in tasks:
        if not isinstance(task, dict):
            return False
        if task.get("blockedStage") != "node_native_stream_hash_unmatched":
            continue
        if not (
            task.get("kind") == "missing_media_identity_or_transport_proof"
            and task.get("nextEvidenceTool") == "node_url_rotation_vs_native_final_media"
            and task.get("causalHypothesisStatus") == "unproven"
            and task.get("peerFixture") in ("", None)
            and task.get("contextRelation") in {"no_exact_overlap", "overlap_observed"}
            and all(task.get(k) is False for k in (
                "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
                "providerMutationAuthority", "providerJsMutationAllowed",
                "rawAddressRetained",
            ))
        ):
            return False
        matches.append(task)
    return len(matches) == 1


def _provider_android_tv_emulator_observations(
    payload: Any, provider_id: str, *,
    current_bundle_sha256: str = "",
    active_manifest_scopes: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Use historical exact-JS official TV traces as a diagnostic oracle only.

    The emulator's historical source commit is not the current Brain source.
    Byte equality permits comparing failures, NEVER declaring current playback
    valid or granting provider mutation authority. Client patch ownership is
    determined separately from the provider's extraction path.
    """
    if not isinstance(payload, dict) or (
        payload.get("schemaVersion") != 1
        or payload.get("authority") != "official-android-tv-emulator-diagnostic-only"
        or payload.get("primaryClient") != "tv"
        or any(payload.get(key) is not False for key in (
            "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
            "providerMutationAuthority",
        ))
    ):
        return []
    digest = str(current_bundle_sha256 or "").strip().casefold()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        return []
    allowed_scopes = set(active_manifest_scopes or [])
    results: list[dict[str, Any]] = []
    wanted = _canon(provider_id).replace("_", "-")
    for row in (payload.get("rows") or [])[:1400]:
        if not isinstance(row, dict):
            continue
        if (
            _canon(row.get("provider")).replace("_", "-") != wanted
            or row.get("providerArtifactSha256") != digest
            or row.get("manifestScope") not in allowed_scopes
            or not re.fullmatch(r"[0-9a-f]{40}", str(row.get("sourceNiakvioSha") or ""))
            or not str(row.get("nativeRunId") or "").isdigit()
            or any(row.get(key) is not False for key in (
                "proofAuthority", "publicationAuthority", "nativePlaybackAuthority",
                "providerMutationAuthority",
            ))
        ):
            continue
        lane = str(row.get("requestType") or "")
        fixture = str(row.get("fixture") or "")
        if lane not in {"movie", "tv", "anime"} or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,95}", fixture):
            continue
        errors = [
            x for x in (row.get("quickJsErrors") or [])[:8]
            if isinstance(x, str) and x in _ANDROID_TV_ERRORS and x != "none"
        ]
        states = [
            x for x in (row.get("playerStates") or [])[:8]
            if isinstance(x, str) and x in _ANDROID_TV_STATES
        ]
        phases = [
            x for x in (row.get("quickJsPhases") or [])[:4]
            if isinstance(x, str) and x in {"call", "result", "error", "missing_export"}
        ]
        result = {
            "source": "official-android-tv-emulator",
            "client": "tv",
            "fixture": fixture,
            "requestType": lane,
            "sourceRunId": str(row["nativeRunId"]),
            "sourceNiakvioSha": str(row.get("sourceNiakvioSha") or "").lower(),
            "providerArtifactSha256": digest,
            # Exact official NuvioTV commit, separate from the NiakVIO JS SHA
            # and from an unverified user-installed APK version. Old receipts
            # without this field stay historical and are never backfilled.
            "officialClientSha": (
                str(row.get("officialClientSha") or "").lower()
                if re.fullmatch(r"[0-9a-f]{40}", str(row.get("officialClientSha") or "").lower())
                else ""
            ),
            "manifestScope": row["manifestScope"],
            "appSelected": row.get("appSelected") if type(row.get("appSelected")) is bool else None,
            "quickJsPhases": phases,
            "quickJsErrors": errors,
            "tvPromiseControl": str(row.get("tvPromiseControl") or "")
                if row.get("tvPromiseControl") in {
                    "bridge_ok", "promise_delivery_gap", "baseline_failed",
                } else "not_observed",
            "quickJsReturned": min(10000, max(0, row.get("quickJsReturned")))
                if type(row.get("quickJsReturned")) is int else 0,
            "nativeHardTimeoutObserved": row.get("nativeHardTimeoutObserved") is True,
            # This clock is imposed by NiakVIO's generated Future.get
            # harness, NOT by official NuvioTV PluginManager. It cannot
            # prove a provider code defect or a client playback failure.
            "nativeHardTimeoutOrigin": (
                "niakvio-test-harness" if row.get("nativeHardTimeoutObserved") is True
                else "not-observed"
            ),
            "nativeHardTimeoutMs": min(180000, max(0, row.get("nativeHardTimeoutMs")))
                if row.get("nativeHardTimeoutObserved") is True
                and type(row.get("nativeHardTimeoutMs")) is int else 0,
            "nativeExtractionZeroObserved": row.get("nativeExtractionZeroObserved") is True,
            # A global official PluginRuntime exception is unattributed even
            # when the app-selected provider returned zero. These fixed enums
            # only change the diagnostic strategy; never provider authority.
            "nativeRuntimeUnattributedPhases": [
                x for x in (row.get("nativeRuntimeUnattributedPhases") or [])[:8]
                if isinstance(x, str) and x in {
                    "async_fetch_error", "fetch_error", "execution_error",
                    "result_parse_error", "response_decode_error", "fetch_status",
                    "compile_error",
                }
            ],
            "nativeRuntimeUnattributedCategories": [
                x for x in (row.get("nativeRuntimeUnattributedCategories") or [])[:8]
                if isinstance(x, str) and x in {
                    "none", "tls_error", "dns_error", "timeout",
                    "connection_error", "http_error", "runtime_error",
                    "unclassified_runtime_error",
                }
            ],
            "nativeRuntimeUnattributedHttpClasses": [
                x for x in (row.get("nativeRuntimeUnattributedHttpClasses") or [])[:8]
                if isinstance(x, str) and x in {
                    "unknown", "1xx", "2xx", "3xx", "4xx", "5xx",
                }
            ],
            # Keep same-fetch co-occurrence, not independently merged shape
            # and path lists. The official PluginRuntime logger is global:
            # even a source-pinned fixture cannot grant provider ownership.
            "nativeRuntimeResponseHintPairs": [
                {
                    "httpClass": pair["httpClass"],
                    "resourceKindHint": pair["resourceKindHint"],
                    "responseShapeHint": pair["responseShapeHint"],
                }
                for pair in (row.get("nativeRuntimeResponseHintPairs") or [])[:12]
                if isinstance(pair, dict)
                and isinstance(pair.get("httpClass"), str)
                and pair["httpClass"] in {"unknown", "1xx", "2xx", "3xx", "4xx", "5xx"}
                and isinstance(pair.get("resourceKindHint"), str)
                and pair["resourceKindHint"] in {
                    "unknown", "hls_manifest", "dash_manifest", "episode_script",
                    "javascript_asset", "search_path_hint", "episode_path_hint",
                    "player_path_hint",
                }
                and isinstance(pair.get("responseShapeHint"), str)
                and pair["responseShapeHint"] in {
                    "unknown", "empty_body", "hls_prefix", "xml_prefix",
                    "html_prefix", "json_object_prefix", "json_array_prefix",
                    "javascript_prefix",
                }
            ],
            "nativeExtractionPositiveObserved": row.get("nativeExtractionPositiveObserved") is True,
            "nativeExtractionReturnedCount": min(10000, max(0, row.get("nativeExtractionReturnedCount")))
                if type(row.get("nativeExtractionReturnedCount")) is int else 0,
            # Sanitized pre-player signature from NiakVIO's official TV log:
            # the exact same HLS root succeeded once, then returned 403 on a
            # later Core/runtime probe. No URL, host, token or header survives.
            "sameMediaRootSuccessThenForbidden": row.get("sameMediaRootSuccessThenForbidden") is True,
            # HLS 2xx plus a completed 0 near 25s indicates an unresolved
            # Core/ProviderBase/runtime budget possibility, never ownership proof.
            "hlsPlaylist2xxNearProviderBudgetZeroObserved": row.get("hlsPlaylist2xxNearProviderBudgetZeroObserved") is True,
            "nativePrePlayerHostOutcomes": [
                {
                    "kind": str(value.get("kind") or ""),
                    "sequence": value.get("sequence"),
                    "host": str(value.get("host") or "").strip().lower(),
                    "httpStatus": value.get("httpStatus"),
                }
                for value in (row.get("nativePrePlayerHostOutcomes") or [])[:12]
                if isinstance(value, dict)
                and value.get("kind") in {"player-page", "hls"}
                and type(value.get("sequence")) is int and 1 <= value.get("sequence") <= 999
                and type(value.get("httpStatus")) is int and 200 <= value.get("httpStatus") <= 599
                and (
                    (value.get("kind") == "hls" and str(value.get("host") or "") == "")
                    or (
                        value.get("kind") == "player-page"
                        and re.fullmatch(
                            r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?",
                            str(value.get("host") or "").strip().lower(),
                        )
                    )
                )
            ],
            # Typed, source-pinned diagnostic from NiakVIO's official TV log.
            # A 2xx containing HTML at an expected episodes.js endpoint is not
            # an executable source, a WAF proof or a provider mutation license.
            "nativeSourceScriptShapePatterns": [
                x for x in (row.get("nativeSourceScriptShapePatterns") or [])[:2]
                if x in {"script_html_2xx", "script_http_missing"}
            ],
            # Exact-source, selected READY reader + real attached Media3
            # has >=2 audio tracks but the official Compose audio overlay
            # was NOT observed. Diagnostic only: this must point at the
            # client/harness, never at the provider or media identity.
            "nativeTvAudioUiObserverGap": _source_pinned_tv_audio_ui_gap(row),
            "nativeTvSubtitleUiObserverGap": _source_pinned_tv_subtitle_ui_gap(row),
            "nativeTvMediaIdentityJoinGap": _source_pinned_tv_media_identity_join_gap(row),
            "playerVideoFormatUnverified": row.get("playerVideoFormatUnverified") is True,
            "playerFailureClasses": [
                x for x in (row.get("playerFailureClasses") or [])[:8]
                if x in {
                    "healthy", "playback_decoder", "playback_http_access",
                    "playback_player_error", "playback_parser", "terminal_media_gap",
                }
            ],
            # Enum-only topology from an independent official-TV HLS probe.
            # It carries neither endpoint nor manifest bytes and grants no authority.
            "nativeHlsTopologyPatterns": [
                x for x in (row.get("nativeHlsTopologyPatterns") or [])[:4]
                if x in {"multivariant_child_multivariant_2xx"}
            ],
            # Independent network check is NOT the official player network's
            # HTTP status; this permits causal header/WAF investigation only.
            "independentTerminalHttpStatuses": sorted({
                v for v in (row.get("independentTerminalHttpStatuses") or [])[:8]
                if type(v) is int and 400 <= v <= 599
            }),
            "playerStates": states,
            # An independently captured official player READY + HLS media-child
            # is a reader-stage receipt only. Its work title/S/E can remain
            # UNKNOWN, and incomplete audio-UI/visual evidence is not promoted.
            # The upstream ledger has already been checked against the exact
            # provider bundle SHA, native source commit and scoped fixture.
            "nativeReaderStage": (
                "hls_ready_identity_unverified"
                if row.get("nativeReaderStage") == "hls_ready_identity_unverified"
                and row.get("appSelected") is True
                and row.get("nativeExtractionPositiveObserved") is True
                and row.get("nativeExtractionZeroObserved") is not True
                and "ready" in states
                else "not_observed"
            ),
            "nativeMovieTitleDebt": _source_pinned_movie_title_debt(row, lane),
            "nativeMoviePositiveStageDebt": _source_pinned_movie_positive_stage_debt(row, lane),
            "readerEvidenceComplete": row.get("readerEvidenceComplete") is True,
            "historicalOnly": True,
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
        }
        results.append(result)
    # The archive has multiple fixtures per exact JS/version. A blind first-4
    # cap discarded later *causally distinct* fetch errors while preserving
    # three low-signal siblings from the same run. Retain up to four typed
    # distinct signatures, then fill any remaining slots in original order.
    # All rows have already passed exact bundle, manifest and authority gates;
    # selection never creates a new diagnostic or promotes historical proof.
    def signature(row: dict[str, Any]) -> tuple[Any, ...]:
        return (
            tuple(row.get("nativeRuntimeUnattributedCategories") or []),
            tuple(row.get("nativeRuntimeUnattributedPhases") or []),
            tuple((pair["httpClass"], pair["resourceKindHint"], pair["responseShapeHint"])
                  for pair in row.get("nativeRuntimeResponseHintPairs") or []
                  if isinstance(pair, dict)),
            tuple(row.get("quickJsPhases") or []),
            tuple(row.get("quickJsErrors") or []),
            tuple(row.get("nativeSourceScriptShapePatterns") or []),
            tuple(row.get("playerFailureClasses") or []),
            tuple(row.get("nativeHlsTopologyPatterns") or []),
            bool(row.get("nativeMovieTitleDebt")),
            row.get("nativeMoviePositiveStageDebt") or "none",
            row.get("nativeTvMediaIdentityJoinGap") is True,
            # Newer positive audio runs cannot erase an older audio UI gap.
            # Subtitle UI debt is another independent, exact-source family.
            row.get("nativeTvAudioUiObserverGap") is True,
            row.get("nativeTvSubtitleUiObserverGap") is True,
            row.get("nativeHardTimeoutObserved") is True,
            row.get("nativeExtractionPositiveObserved") is True,
            row.get("hlsPlaylist2xxNearProviderBudgetZeroObserved") is True,
        )

    selected: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    # Do not let four historical low-signal siblings hide an exact positive
    # extraction with unproven movie identity. Still retain distinct families.
    ordered = sorted(results, key=lambda row: (
        bool(row.get("nativeMovieTitleDebt")),
        row.get("nativeTvMediaIdentityJoinGap") is True,
        row.get("nativeTvSubtitleUiObserverGap") is True,
        row.get("nativeTvAudioUiObserverGap") is True,
        row.get("nativeMoviePositiveStageDebt") != "none",
        row.get("nativeExtractionPositiveObserved") is True,
    ), reverse=True)
    for row in ordered:
        key = signature(row)
        if key in seen:
            continue
        seen.add(key)
        selected.append(row)
        if len(selected) == 4:
            return selected
    for row in ordered:
        if len(selected) >= 4:
            break
        if row not in selected:
            selected.append(row)
    return selected


_CATALOGUE_SHAPES = frozenset({
    "catalogue_inline_token_episode", "script_html_2xx",
    "script_http_missing", "legacy_external_episode_javascript",
    "unknown_response_shape",
})
_CATALOGUE_CAUSAL_HYPOTHESES = frozenset({
    "catalogue_search_slug_mismatch_unverified",
    "catalogue_slug_and_episode_source_contract_drift_candidate_unverified",
    "catalogue_inline_token_resolver_observed_unverified",
    "catalogue_inline_token_target_observed_unresolved",
    "catalogue_inline_token_player_target_observed_unresolved",
    "catalogue_inline_token_terminal_media_observed_unverified",
})
_RESOLVED_TARGET_SHAPES = frozenset({
    "hls_manifest", "dash_manifest", "media_binary",
    "html_player", "html_page", "json", "javascript",
    "text", "empty", "redirect", "http_error", "transport_error",
    "oversized",
})
_PLAYER_TARGET_STRUCTURE_CLASSES = frozenset({
    "none", "iframe_shell", "video_tag", "scripted_player",
    "form_handoff", "packed_script", "request_bootstrap", "mixed",
})
_PLAYER_TARGET_STRUCTURE_COUNT_LIMITS = {
    "resolvedTargetIframeCount": 8,
    "resolvedTargetVideoTagCount": 8,
    "resolvedTargetSourceTagCount": 16,
    "resolvedTargetExternalScriptCount": 16,
    "resolvedTargetInlineScriptCount": 16,
    "resolvedTargetFormCount": 8,
    "resolvedTargetHiddenInputCount": 32,
}
_PLAYER_TARGET_REQUEST_SHAPE_COUNT_LIMITS = {
    "resolvedTargetRequestCallCount": 32,
    "resolvedTargetFetchCallCount": 32,
    "resolvedTargetXhrCallCount": 32,
    "resolvedTargetAxiosCallCount": 32,
    "resolvedTargetAjaxCallCount": 32,
    "resolvedTargetRequestLiteralUrlCount": 32,
    "resolvedTargetRequestDynamicUrlCount": 32,
    "resolvedTargetRequestTemplateUrlCount": 32,
    "resolvedTargetRequestConcatUrlCount": 32,
    "resolvedTargetRequestIdentifierUrlCount": 32,
    "resolvedTargetRequestIdentifierStaticResolvableCount": 32,
    "resolvedTargetRequestIdentifierUnresolvedCount": 32,
    "resolvedTargetRequestIdentifierMissingDefinitionCount": 32,
    "resolvedTargetRequestIdentifierDynamicDefinitionCount": 32,
    "resolvedTargetRequestMemberUrlCount": 32,
    "resolvedTargetRequestCallExpressionUrlCount": 32,
    "resolvedTargetRequestOtherDynamicUrlCount": 32,
    "resolvedTargetRequestSameOriginLiteralCount": 32,
    "resolvedTargetRequestCrossOriginLiteralCount": 32,
    "resolvedTargetRequestStaticCandidateCount": 32,
    "resolvedTargetRequestStaticSameOriginCount": 32,
    "resolvedTargetRequestStaticCrossOriginCount": 32,
    "resolvedTargetRequestStaticMediaIntentCount": 32,
    "resolvedTargetRequestStaticSameOriginMediaIntentCount": 32,
}
_PLAYER_TARGET_STRUCTURE_FLAGS = (
    "resolvedTargetPostFormObserved",
    "resolvedTargetRequestBootstrapObserved",
    "resolvedTargetPackedScriptObserved",
    "resolvedTargetBase64DecodeObserved",
    "resolvedTargetMetaRefreshObserved",
)


def _provider_catalogue_source_probe_observations(
    payload: Any,
    provider_id: str,
    *,
    current_bundle_sha256: str = "",
    active_manifest_scopes: list[str] | None = None,
    official_tv_observations: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Join an independent CI source probe to *existing exact-byte* official TV zero.

    A 200 HTML with inline epsN tokens is NOT proof of source identity or
    playable media. Only bounded enums, hosts and catalogue slugs survive.
    """
    if not isinstance(payload, dict) or (
        payload.get("schemaVersion") != 1
        or payload.get("authority") != "independent-ci-source-shape-diagnostic-only"
        or payload.get("primaryClient") != "independent-github-runner-not-official-android-tv"
        or any(payload.get(key) is not False for key in (
            "proofAuthority", "publicationAuthority",
            "nativePlaybackAuthority", "providerMutationAuthority",
        ))
    ):
        return []
    digest = str(current_bundle_sha256 or "").lower().strip()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        return []
    scopes = set(active_manifest_scopes or [])
    provider = _canon(provider_id).replace("_", "-").replace(" ", "-")
    native = official_tv_observations or []
    out: list[dict[str, Any]] = []
    seen_runs: set[str] = set()

    for row in reversed((payload.get("rows") or [])[-1400:]):
        if not isinstance(row, dict):
            continue
        run = str(row.get("latestProbeRunId") or "")
        native_run = str(row.get("parentNativeRunId") or "")
        native_sha = str(row.get("parentNativeNiakvioSha") or "")
        scope = str(row.get("manifestScope") or "manifest.json")
        fixture = str(row.get("fixture") or "")
        observed_sha = str(row.get("parentNativeProviderArtifactSha256") or "")
        source_sha = str(row.get("latestProbeSourceSha") or "")
        slug = str(row.get("inputCatalogueSlug") or "")
        hint_slug = str(row.get("candidateNextSlug") or "")
        effective_slug = slug or hint_slug
        count = row.get("probeRequestCount")
        inline_count = row.get("inlineTokenResponseCount")
        if (
            row.get("providerId") != provider
            or observed_sha != digest
            or scope not in scopes
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,95}", fixture)
            or not re.fullmatch(r"[0-9]{8,20}", run)
            or run in seen_runs
            or not re.fullmatch(r"[0-9]{8,20}", native_run)
            or not re.fullmatch(r"[a-f0-9]{40}", native_sha)
            or not re.fullmatch(r"[a-f0-9]{40}", source_sha)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,125}", effective_slug)
            or (slug and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,125}", slug))
            or (hint_slug and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,125}", hint_slug))
            or type(count) is not int or not 0 <= count <= 18
            or type(inline_count) is not int or not 0 <= inline_count <= count
            or row.get("leadHypothesis") not in _CATALOGUE_CAUSAL_HYPOTHESES
            or row.get("independentNetworkNotOfficialClient") is not True
            or any(row.get(key) is not False for key in (
                "proofAuthority", "publicationAuthority",
                "nativePlaybackAuthority", "providerMutationAuthority",
                "sourceContractVerifiedOnOfficialTv",
                "catalogueIdentityVerified", "episodeIdentityVerified",
                "candidateMutationAllowed", "generatedByBrain",
                "modelExecuted", "validatedRepair", "publicationAllowed",
            ))
        ):
            continue
        # A fake or unrelated CI report cannot be attached by provider name
        # alone. Require its native parent to be an already-filtered official
        # observation on the same run, JS bytes, manifest and fixture.
        if not any(
            item.get("client") == "tv"
            and item.get("historicalOnly") is True
            and item.get("readerEvidenceComplete") is True
            and item.get("appSelected") is True
            and item.get("nativeExtractionZeroObserved") is True
            and item.get("sourceRunId") == native_run
            and item.get("sourceNiakvioSha") == native_sha
            and item.get("providerArtifactSha256") == digest
            and item.get("manifestScope") == scope
            and item.get("fixture") == fixture
            and any(shape in {"script_html_2xx", "script_http_missing"}
                    for shape in item.get("nativeSourceScriptShapePatterns") or [])
            and all(item.get(key) is False for key in (
                "proofAuthority", "publicationAuthority",
                "nativePlaybackAuthority", "providerMutationAuthority",
            ))
            for item in native
            if isinstance(item, dict)
        ):
            continue
        evidence = row.get("evidence")
        if not isinstance(evidence, list) or not 1 <= len(evidence) <= 3:
            continue
        sources = []
        for item in evidence:
            if not isinstance(item, dict):
                continue
            host = str(item.get("originHost") or "")
            season_shape = str(item.get("seasonSourceShape") or "")
            if not re.fullmatch(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host):
                continue
            if season_shape and season_shape not in _CATALOGUE_SHAPES:
                continue
            statuses = {}
            invalid_status = False
            for key in (
                "catalogueStatus", "seasonPageStatus", "legacyScriptStatus",
                "searchStatus", "tokenResolverStatus", "resolvedTargetStatus",
            ):
                raw = item.get(key)
                if raw is None:
                    continue
                if type(raw) is not int or not 0 <= raw <= 599:
                    invalid_status = True
                    break
                statuses[key] = raw
            if invalid_status:
                continue
            resolver_contract = str(item.get("tokenResolverContract") or "")
            resolver_flags = (
                item.get("tokenResolverJsonObjectObserved"),
                item.get("tokenResolverUrlFieldObserved"),
                item.get("tokenResolverHttpsUrlObserved"),
            )
            resolver_present = (
                "tokenResolverStatus" in statuses
                or bool(resolver_contract)
                or any(value is not None for value in resolver_flags)
            )
            if resolver_present and (
                resolver_contract != "same-origin-api-lien-j-l-v1"
                or any(type(value) is not bool for value in resolver_flags)
            ):
                continue
            target_shape = str(item.get("resolvedTargetShape") or "")
            target_flags = (
                item.get("resolvedTargetDirectMediaObserved"),
                item.get("resolvedTargetPlayerEmbedObserved"),
                item.get("resolvedTargetSameOrigin"),
                item.get("resolvedTargetRedirectObserved"),
            )
            target_present = (
                "resolvedTargetStatus" in statuses
                or bool(target_shape)
                or any(value is not None for value in target_flags)
            )
            structure_class = str(item.get("resolvedTargetPlayerStructureClass") or "")
            structure_counts: dict[str, int] = {}
            request_shape_counts: dict[str, int] = {}
            structure_flags: dict[str, bool] = {}
            structure_valid = True
            if target_present:
                if structure_class not in _PLAYER_TARGET_STRUCTURE_CLASSES:
                    structure_valid = False
                for key, limit in _PLAYER_TARGET_STRUCTURE_COUNT_LIMITS.items():
                    raw = item.get(key)
                    if type(raw) is not int or not 0 <= raw <= limit:
                        structure_valid = False
                        break
                    structure_counts[key] = raw
                if structure_valid:
                    for key, limit in _PLAYER_TARGET_REQUEST_SHAPE_COUNT_LIMITS.items():
                        if key not in item:
                            continue
                        raw = item.get(key)
                        if type(raw) is not int or not 0 <= raw <= limit:
                            structure_valid = False
                            break
                        request_shape_counts[key] = raw
                for key in _PLAYER_TARGET_STRUCTURE_FLAGS:
                    raw = item.get(key)
                    if type(raw) is not bool:
                        structure_valid = False
                        break
                    structure_flags[key] = raw
            if target_present and (
                target_shape not in _RESOLVED_TARGET_SHAPES
                or any(type(value) is not bool for value in target_flags)
                or not structure_valid
                or (
                    target_shape not in {"html_player", "html_page"}
                    and (
                        structure_class != "none"
                        or any(structure_counts.values())
                        or any(request_shape_counts.values())
                        or any(structure_flags.values())
                    )
                )
            ):
                continue
            projected = {
                "originHost": host,
                **statuses,
                "seasonSourceShape": season_shape,
                "inlineTokenSeasonObserved": (
                    season_shape == "catalogue_inline_token_episode"
                    and statuses.get("seasonPageStatus") == 200
                ),
                "searchLinkCount": (
                    min(32, item["searchLinkCount"])
                    if type(item.get("searchLinkCount")) is int
                    and 0 <= item["searchLinkCount"] <= 32 else 0
                ),
            }
            if resolver_present:
                projected.update({
                    "tokenResolverContract": resolver_contract,
                    "tokenResolverJsonObjectObserved": resolver_flags[0],
                    "tokenResolverUrlFieldObserved": resolver_flags[1],
                    "tokenResolverHttpsUrlObserved": resolver_flags[2],
                })
            if target_present:
                projected.update({
                    "resolvedTargetShape": target_shape,
                    "resolvedTargetDirectMediaObserved": target_flags[0],
                    "resolvedTargetPlayerEmbedObserved": target_flags[1],
                    "resolvedTargetSameOrigin": target_flags[2],
                    "resolvedTargetRedirectObserved": target_flags[3],
                    "resolvedTargetPlayerStructureClass": structure_class,
                    **structure_counts,
                    **request_shape_counts,
                    **structure_flags,
                })
            sources.append(projected)
        if not sources:
            continue
        seen_runs.add(run)
        out.append({
            "source": "independent-ci-source-shape",
            "primaryClient": "independent-github-runner-not-official-android-tv",
            "provider": provider,
            "fixture": fixture,
            "manifestScope": scope,
            "nativeParentRunId": native_run,
            "nativeParentSourceSha": native_sha,
            "currentProviderArtifactSha256": digest,
            "probeRunId": run,
            "probeSourceSha": source_sha,
            "catalogueSlugUnverified": effective_slug,
            "inputCatalogueSlugUnverified": slug,
            "candidateNextSlugUnverified": hint_slug,
            "causalHypothesisUnverified": row["leadHypothesis"],
            "probeRequestCount": count,
            "inlineTokenResponseCount": inline_count,
            "tokenResolverProbeCount": (
                min(3, row["tokenResolverProbeCount"])
                if type(row.get("tokenResolverProbeCount")) is int
                and 0 <= row["tokenResolverProbeCount"] <= 3 else 0
            ),
            "tokenResolverJsonUrlCount": (
                min(3, row["tokenResolverJsonUrlCount"])
                if type(row.get("tokenResolverJsonUrlCount")) is int
                and 0 <= row["tokenResolverJsonUrlCount"] <= 3 else 0
            ),
            "resolvedTargetProbeCount": (
                min(3, row["resolvedTargetProbeCount"])
                if type(row.get("resolvedTargetProbeCount")) is int
                and 0 <= row["resolvedTargetProbeCount"] <= 3 else 0
            ),
            "sourceObservations": sources,
            "historicalOnly": True,
            "independentNetworkNotOfficialClient": True,
            "catalogueIdentityVerified": False,
            "episodeIdentityVerified": False,
            "sourceContractVerifiedOnOfficialTv": False,
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
        })
        if len(out) >= 4:
            break
    return out


_NATIVE_CANDIDATE_VERDICTS = frozenset({
    "candidate_integrity_failure",
    "candidate_not_executed",
    "candidate_zero_stream",
    "candidate_runtime_nonempty_unconfirmed_extraction",
    "candidate_extraction_improved_reader_unverified",
    "candidate_reader_healthy_decode_unverified",
    "candidate_terminal_decode_observed",
})


def _provider_native_candidate_experiment_history(
    payload: Any, provider_id: str, *, current_bundle_sha256: str = "",
) -> list[dict[str, Any]]:
    """Sanitize executed candidate history for the exact current provider bytes."""
    if not isinstance(payload, dict) or (
        payload.get("schemaVersion") != 1
        or payload.get("authority") != "candidate-only"
        or payload.get("publicationAuthority") is not False
        or payload.get("providerMutationAuthority") is not False
    ):
        return []
    digest = str(current_bundle_sha256 or "").strip().casefold()
    if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        return []
    wanted = _canon(provider_id).replace("_", "-")
    out: list[dict[str, Any]] = []
    for row in (payload.get("rows") or [])[:512]:
        if not isinstance(row, dict):
            continue
        provider = _canon(row.get("providerId")).replace("_", "-")
        preferred = [
            str(value).strip().casefold().rstrip(".")
            for value in (row.get("preferredHosts") or [])[:4]
            if isinstance(value, str)
            and re.fullmatch(
                r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?",
                value.strip().casefold().rstrip("."),
            )
        ]
        deprioritized = [
            str(value).strip().casefold().rstrip(".")
            for value in (row.get("deprioritizedHosts") or [])[:4]
            if isinstance(value, str)
            and re.fullmatch(
                r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?",
                value.strip().casefold().rstrip("."),
            )
        ]
        if (
            provider != wanted
            or str(row.get("providerArtifactSha256") or "").casefold() != digest
            or row.get("runtimeScope") != "native-blocking-fetch"
            or row.get("evidencePattern") != "player-5xx-then-alternate-2xx-then-hls-2xx-near-budget-zero"
            or row.get("candidateOnly") is not True
            or row.get("generatedByBrain") is not True
            or not preferred
            or not deprioritized
            or any(row.get(flag) is not False for flag in (
                "proofAuthority", "publicationAuthority",
                "nativePlaybackAuthority", "providerMutationAuthority",
            ))
        ):
            continue
        attempts: list[dict[str, Any]] = []
        for attempt in (row.get("candidateAttempts") or [])[-8:]:
            if not isinstance(attempt, dict):
                continue
            run_id = str(attempt.get("candidateRunId") or "")
            source_sha = str(attempt.get("candidateSourceSha") or "").casefold()
            candidate_sha = str(attempt.get("candidateJsSha256") or "").casefold()
            verdict = str(attempt.get("candidateVerdict") or "")
            if (
                not run_id.isdigit()
                or re.fullmatch(r"[0-9a-f]{40}", source_sha) is None
                or re.fullmatch(r"[0-9a-f]{64}", candidate_sha) is None
                or verdict not in _NATIVE_CANDIDATE_VERDICTS
            ):
                continue
            attempts.append({
                "candidateRunId": run_id,
                "candidateSourceSha": source_sha,
                "candidateJsSha256": candidate_sha,
                "candidateExecutionObserved": attempt.get("candidateExecutionObserved") is True,
                "candidateRuntimeReturnedCount": min(
                    200, max(0, int(attempt.get("candidateRuntimeReturnedCount") or 0))
                ),
                "candidateRestoredObserved": attempt.get("candidateRestoredObserved") is True,
                "candidateExtractionNonEmpty": attempt.get("candidateExtractionNonEmpty") is True,
                "candidateTerminalReaderHealthy": attempt.get("candidateTerminalReaderHealthy") is True,
                "candidateDecodedVideoObserved": attempt.get("candidateDecodedVideoObserved") is True,
                "candidateFrAudioObserved": attempt.get("candidateFrAudioObserved") is True,
                "candidateVerdict": verdict,
                "validatedRepair": attempt.get("validatedRepair") is True,
                "publicationAllowed": attempt.get("publicationAllowed") is True,
            })
        if not attempts:
            continue
        # Only exact V30 follow-up SHA/run results are visible to V31 Brain.
        # Never pass raw native logs, playlist bodies or signed HLS URLs.
        v30_followups: list[dict[str, Any]] = []
        v31_fingerprints: list[str] = []
        v31_executed: list[dict[str, Any]] = []
        for child in (row.get("candidateFollowUpExperiments") or [])[:8]:
            if not isinstance(child, dict):
                continue
            fingerprint = str(child.get("experimentFingerprint") or "")
            if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
                continue
            if child.get("providerId") != provider or child.get("providerArtifactSha256") != digest:
                continue
            if any(child.get(flag) is not False for flag in (
                "proofAuthority", "publicationAuthority",
                "nativePlaybackAuthority", "providerMutationAuthority",
            )):
                continue
            kind = child.get("experimentType")
            if kind == "native-hls-master-receipt-dedupe-v31":
                v31_fingerprints.append(fingerprint)
                # Forward only typed, bounded *executed* outcomes to Brain.
                # Neither a success label nor a playlist URL grants promotion
                # authority. Every V31 result stays anchored to its V30 parent.
                if (child.get("candidateOnly") is True
                        and child.get("generatedByBrain") is True
                        and child.get("modelExecuted") is False
                        and re.fullmatch(r"[a-f0-9]{64}", str(child.get("parentExperimentFingerprint") or ""))):
                    v31_attempts: list[dict[str, Any]] = []
                    for attempt in (child.get("candidateAttempts") or [])[-8:]:
                        if not isinstance(attempt, dict):
                            continue
                        run = str(attempt.get("candidateRunId") or "")
                        source = str(attempt.get("candidateSourceSha") or "")
                        bundle = str(attempt.get("candidateJsSha256") or "")
                        count = attempt.get("candidateRuntimeReturnedCount")
                        if (not re.fullmatch(r"[0-9]{8,20}", run)
                                or not re.fullmatch(r"[a-f0-9]{40}", source)
                                or not re.fullmatch(r"[a-f0-9]{64}", bundle)
                                or type(count) is not int or not 0 <= count <= 200
                                or attempt.get("candidateExperimentType") != kind
                                or attempt.get("candidateVerdict") not in _NATIVE_CANDIDATE_VERDICTS):
                            continue
                        v31_attempts.append({
                            "candidateExperimentType": kind,
                            "candidateRunId": run,
                            "candidateSourceSha": source,
                            "candidateJsSha256": bundle,
                            "candidateRuntimeReturnedCount": count,
                            "candidateVerdict": attempt.get("candidateVerdict"),
                            "candidateExecutionObserved": attempt.get("candidateExecutionObserved") is True,
                            "candidateRestoredObserved": attempt.get("candidateRestoredObserved") is True,
                            "candidateExtractionNonEmpty": attempt.get("candidateExtractionNonEmpty") is True,
                            "candidateTerminalReaderHealthy": attempt.get("candidateTerminalReaderHealthy") is True,
                            "candidateDecodedVideoObserved": attempt.get("candidateDecodedVideoObserved") is True,
                            "candidateFrAudioObserved": attempt.get("candidateFrAudioObserved") is True,
                            "validatedRepair": attempt.get("validatedRepair") is True,
                            "publicationAllowed": attempt.get("publicationAllowed") is True,
                        })
                    if v31_attempts:
                        v31_executed.append({
                            "experimentType": kind,
                            "experimentFingerprint": fingerprint,
                            "parentExperimentFingerprint": str(child.get("parentExperimentFingerprint")),
                            "sourceNiakvioSha": str(child.get("sourceNiakvioSha") or ""),
                            "sourceRunId": str(child.get("sourceRunId") or ""),
                            "officialClientSha": str(child.get("officialClientSha") or ""),
                            "fixture": str(child.get("fixture") or ""),
                            "requestType": str(child.get("requestType") or ""),
                            "priorCandidateRunId": str(child.get("priorCandidateRunId") or ""),
                            "priorCandidateSourceSha": str(child.get("priorCandidateSourceSha") or ""),
                            "priorCandidateJsSha256": str(child.get("priorCandidateJsSha256") or ""),
                            "candidateAttempts": v31_attempts,
                        })
            if kind != "native-hls-master-receipt-v30":
                continue
            safe_attempts = []
            for attempt in (child.get("candidateAttempts") or [])[-8:]:
                if not isinstance(attempt, dict):
                    continue
                run = str(attempt.get("candidateRunId") or "")
                source = str(attempt.get("candidateSourceSha") or "")
                bundle = str(attempt.get("candidateJsSha256") or "")
                if not (re.fullmatch(r"[0-9]{8,20}", run)
                        and re.fullmatch(r"[a-f0-9]{40}", source)
                        and re.fullmatch(r"[a-f0-9]{64}", bundle)):
                    continue
                safe_attempts.append({
                    "candidateExperimentType": attempt.get("candidateExperimentType"),
                    "candidateRunId": run, "candidateSourceSha": source,
                    "candidateJsSha256": bundle,
                    "candidateVerdict": attempt.get("candidateVerdict"),
                    "candidateExecutionObserved": attempt.get("candidateExecutionObserved") is True,
                    "candidateRestoredObserved": attempt.get("candidateRestoredObserved") is True,
                    "candidateDecodedVideoObserved": attempt.get("candidateDecodedVideoObserved") is True,
                    "validatedRepair": attempt.get("validatedRepair") is True,
                    "publicationAllowed": attempt.get("publicationAllowed") is True,
                })
            v30_followups.append({
                "experimentType": kind,
                "experimentFingerprint": fingerprint,
                "priorCandidateRunId": str(child.get("priorCandidateRunId") or ""),
                "priorCandidateSourceSha": str(child.get("priorCandidateSourceSha") or ""),
                "priorCandidateJsSha256": str(child.get("priorCandidateJsSha256") or ""),
                "candidateAttempts": safe_attempts,
            })
        out.append({
            "providerId": wanted,
            "providerArtifactSha256": digest,
            "runtimeScope": "native-blocking-fetch",
            "preferredHosts": preferred,
            "deprioritizedHosts": [
                host for host in deprioritized if host not in preferred
            ],
            "evidencePattern": "player-5xx-then-alternate-2xx-then-hls-2xx-near-budget-zero",
            "candidateOnly": True,
            "generatedByBrain": True,
            "proofAuthority": False,
            "publicationAuthority": False,
            "nativePlaybackAuthority": False,
            "providerMutationAuthority": False,
            "candidateAttempts": attempts,
            "executedHlsReceiptFollowups": v30_followups,
            "executedHlsDedupeFollowups": v31_executed,
            "candidateV31ExperimentFingerprints": v31_fingerprints,
            "candidateFollowUpExperimentFingerprints": [
                str(plan.get("experimentFingerprint"))
                for plan in (row.get("candidateFollowUpExperiments") or [])[:8]
                if isinstance(plan, dict)
                and plan.get("experimentType") == "native-hls-master-receipt-v30"
                and re.fullmatch(
                    r"[0-9a-f]{64}", str(plan.get("experimentFingerprint") or "")
                )
            ],
        })
        if len(out) >= 8:
            break
    return out


def _provider_waf_observation(
    payload: Any, provider_id: str, *, current_bundle_sha256: str = ""
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    wanted = _canon(provider_id)
    rows = [
        row for row in payload.get("rows") or []
        if isinstance(row, dict) and _canon(row.get("provider")) == wanted
    ]
    replay_rows = [
        row for row in ((payload.get("residentialProviderReplay") or {}).get("rows") or [])
        if isinstance(row, dict) and _canon(row.get("provider")) == wanted
    ]
    # Browser/WAF probes remain transport observations across generations.
    # Full residential *provider* replay can drive Brain mutation causality only
    # when its exact executed JS bytes match this request's published bundle.
    current_digest = str(current_bundle_sha256 or "").strip().casefold()
    # No verified current bundle hash means NO executable residential replay
    # authority. Never accidentally promote an unpinned historical record.
    if re.fullmatch(r"[0-9a-f]{64}", current_digest) is None:
        replay_rows = []
    else:
        replay_rows = [
            row for row in replay_rows
            if str(row.get("providerArtifactSha256") or "").strip().casefold() == current_digest
        ]
    if not rows and not replay_rows:
        return {}
    return {
        "residentialReplayCurrentBundle": bool(current_digest and replay_rows),
        "browserOutcomes": sorted({
            str(row.get("outcome") or "") for row in rows if str(row.get("outcome") or "")
        }),
        "residentialOutcomes": sorted({
            str((row.get("residentialExitNodeProfile") or {}).get("outcome") or "")
            for row in rows
            if str((row.get("residentialExitNodeProfile") or {}).get("outcome") or "")
        }),
        "contentProfiles": sorted({
            str(profile)
            for row in rows
            for profile in (row.get("contentProfiles") or [])
            if str(profile)
        }),
        "nativeTvTransportStillUnproven": any(
            row.get("nativeTvTransportStillUnproven") is True for row in rows
        ),
        "residentialReplay": [
            {
                "lane": str(row.get("lane") or "")[:40],
                "status": str(row.get("status") or "")[:80],
                "debugStage": str(row.get("debugStage") or "")[:120],
                "sampleDebugStages": [
                    str(value or "")[:120]
                    for value in (row.get("sampleDebugStages") or [])[:16]
                    if str(value or "")
                ],
                "sampleStatuses": [
                    str(value or "")[:80]
                    for value in (row.get("sampleStatuses") or [])[:16]
                    if str(value or "")
                ],
                "raw": int(row.get("raw") or 0),
                "playable": int(row.get("playable") or 0),
                "verified": int(row.get("verified") or 0),
                "contradictions": int(row.get("contradictions") or 0),
                "identitySafe": row.get("identitySafe") is True,
            }
            for row in replay_rows[:8]
        ],
    }

def _provider_refined_groups(payload: Any, provider_id: str, *, census_run_id: str) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    source_run = str(payload.get("sourceRunId") or payload.get("sourcePlanRunId") or "")
    if census_run_id and source_run and source_run != census_run_id:
        return []
    wanted = _canon(provider_id)
    out: list[dict[str, Any]] = []
    for group in payload.get("groups") or []:
        if not isinstance(group, dict):
            continue
        providers = {_canon(value) for value in group.get("providers") or []}
        if wanted not in providers:
            continue
        out.append({
            "groupId": str(group.get("groupId") or "")[:180],
            "parentGroupId": str(group.get("parentGroupId") or "")[:180],
            "repairScope": str(group.get("repairScope") or "")[:80],
            "capabilityStrategy": str(group.get("capabilityStrategy") or "")[:100],
            "transportSignature": str(group.get("transportSignature") or "")[:120],
            "evidenceDepths": [str(x)[:80] for x in (group.get("evidenceDepths") or [])[:12]],
            "dominantIssues": [str(x)[:100] for x in (group.get("dominantIssues") or [])[:12]],
            "debugStages": [str(x)[:120] for x in (group.get("debugStages") or [])[:12]],
            "networkShape": [str(x)[:240] for x in (group.get("networkShape") or [])[:24]],
            "splitReason": str(group.get("splitReason") or "")[:120],
        })
    return out[:4]

CURRENT_REPAIR_PROVIDER_FAILURES = {
    "provider-transport-gap",
    "route-proven-gap",
    "chain-terminal-gap",
    "media-extraction-gap",
}


def _targeted_provider_execution_current(observation: Any) -> bool:
    """Require current provider-owned successful HTTP evidence, never TMDB-only traffic."""
    if not isinstance(observation, dict):
        return False
    network = observation.get("network")
    if not isinstance(network, dict):
        return False
    for rows in network.values():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            host = str(row.get("host") or "").strip().casefold()
            if not host or host in {"api.themoviedb.org", "www.themoviedb.org"}:
                continue
            try:
                status = int(row.get("status") or 0)
            except (TypeError, ValueError):
                continue
            if 200 <= status < 400:
                return True
    return False


def _provider_current_repair_execution(
    payload: Any,
    memory_payload: Any,
    provider_id: str,
    *,
    census_run_id: str,
    current_artifact_sha256: str = "",
    current_targeted_observation: Any = None,
) -> dict[str, Any]:
    """Reuse executed sandbox progress without confusing it with positive proof.

    Same-census progress is reusable directly. Cross-census progress is reusable
    only when the exact current published provider SHA256 equals the parent bytes
    of the attempt that produced diagnostic progress and the new census has fresh
    provider-owned successful network evidence.
    """
    if not isinstance(payload, dict) or not isinstance(memory_payload, dict):
        return {}
    source_run = str(payload.get("sourceCensusRunId") or "")
    if not census_run_id or not source_run:
        return {}
    wanted = _canon(provider_id)
    selected = {
        _canon(value)
        for value in payload.get("selectedProviders") or []
        if str(value or "").strip()
    }
    if wanted not in selected:
        return {}

    plan: dict[str, Any] = {}
    diagnostics: list[dict[str, Any]] = []
    for wave in payload.get("waves") or []:
        if not isinstance(wave, dict):
            continue
        for batch in wave.get("batches") or []:
            if not isinstance(batch, dict):
                continue
            brain = batch.get("brain") if isinstance(batch.get("brain"), dict) else {}
            plans = brain.get("plans") if isinstance(brain.get("plans"), dict) else {}
            for key, value in plans.items():
                key_provider = str(key or "").split(":", 1)[-1]
                if _canon(key_provider) == wanted and isinstance(value, dict):
                    plan = value
            diagnostics.extend(
                value
                for value in (brain.get("attemptDiagnostics") or [])
                if isinstance(value, dict) and _canon(value.get("provider")) == wanted
            )

    raw_failure = str(plan.get("failureClass") or "").strip()
    failure_key = "-".join(_canon(raw_failure).split())
    if failure_key not in CURRENT_REPAIR_PROVIDER_FAILURES:
        return {}
    progress = [
        row for row in diagnostics
        if str(row.get("phase") or "").strip().casefold() == "exploration_progress"
        and str(row.get("reasonCode") or "").strip().casefold() == "sandbox_diagnostic_progress"
    ]
    if not progress:
        return {}

    same_census = source_run == census_run_id
    reuse_authority = "same-census"
    current_sha = str(current_artifact_sha256 or "").strip().casefold()
    if not same_census:
        progress_repairs = {
            str(row.get("repairSha256") or "").strip().casefold()
            for row in progress
            if len(str(row.get("repairSha256") or "").strip()) == 64
        }
        progress_parents = {
            str(row.get("parentSha256") or "").strip().casefold()
            for row in diagnostics
            if str(row.get("phase") or "").strip().casefold() == "attempts"
            and str(row.get("status") or "").strip().casefold() == "generated"
            and str(row.get("repairSha256") or "").strip().casefold() in progress_repairs
            and len(str(row.get("parentSha256") or "").strip()) == 64
        }
        if (
            len(current_sha) != 64
            or not all(ch.isdigit() or ch in "abcdef" for ch in current_sha)
            or current_sha not in progress_parents
            or not _targeted_provider_execution_current(current_targeted_observation)
        ):
            return {}
        reuse_authority = "exact-byte-current-evidence"

    # Execution memory can legitimately carry the taxonomy that existed when
    # the sandbox first entered exploration (for example search_gap), while the
    # same Repair transaction later refines its current plan to
    # media_extraction_gap. Do not require those labels to be byte-identical:
    # bind the memory to this provider's explicit sandbox progress instead.
    safe_progress_memory_failures = CURRENT_REPAIR_PROVIDER_FAILURES | {"search-gap"}
    memory_rows = []
    for value in memory_payload.get("entries") or []:
        if not isinstance(value, dict) or _canon(value.get("providerId")) != wanted:
            continue
        memory_failure = "-".join(_canon(value.get("failureClass")).split())
        if memory_failure not in safe_progress_memory_failures:
            continue
        if value.get("executionObserved") is not True:
            continue
        if str(value.get("lastOutcome") or "").strip().casefold() != "exploration_progress_nonpublishable":
            continue
        last_reason = str(value.get("lastReason") or "").strip().casefold()
        if not last_reason.startswith("sandbox_diagnostic_progress:"):
            continue
        memory_rows.append(value)
    if not memory_rows:
        return {}

    # observedPipelineStage can lag the actual frontier (the real sandbox may
    # record "episode" while lastReason records provider-frontier:player).
    # Recover only a small allowlist of explicit persisted frontier tokens.
    stage_tokens = {
        "search", "lookup", "detail", "episode", "watch",
        "player", "embed", "source", "api", "terminal",
    }
    stages = {
        str(value.get("observedPipelineStage") or "").strip().casefold()[:40]
        for value in memory_rows
        if str(value.get("observedPipelineStage") or "").strip()
    }
    for value in memory_rows:
        last_reason = str(value.get("lastReason") or "").strip().casefold()
        marker = "provider-frontier:"
        if marker not in last_reason:
            continue
        suffix = last_reason.split(marker, 1)[1]
        for token in suffix.split(","):
            token = token.strip()
            if token in stage_tokens:
                stages.add(token)
    stages = sorted(stages)
    generated = sum(
        1 for row in diagnostics
        if str(row.get("phase") or "").strip().casefold() == "attempts"
        and str(row.get("status") or "").strip().casefold() == "generated"
    )
    return {
        "role": "current-fast-repair-sandbox-observation",
        "sourceCensusRunId": source_run,
        "currentCensusRunId": census_run_id,
        "reuseAuthority": reuse_authority,
        **({"providerArtifactSha256": current_sha} if current_sha else {}),
        "failureClass": raw_failure[:120],
        "executionObserved": True,
        "explorationProgress": True,
        "observedPipelineStages": stages[:8],
        "generatedAttemptCount": min(generated, 32),
        "proofAuthority": False,
        "publicationAuthority": False,
    }


_RESPONSE_FIELD_TOKEN = re.compile(
    r"^[A-Za-z_$][\w$-]{0,47}(?:\[\])?"
    r"(?:\.[A-Za-z_$][\w$-]{0,47}(?:\[\])?){0,5}:"
    r"(?:string|number|boolean|object|array|null)$"
)
_SENSITIVE_RESPONSE_FIELD = re.compile(
    r"key|token|auth|signature|secret|password|cookie|session|nonce",
    re.IGNORECASE,
)


def _safe_player_response_fields(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for raw in value[:256]:
        text = str(raw or "").strip()
        path = text.rsplit(":", 1)[0] if ":" in text else ""
        if (
            len(text) <= 192
            and _RESPONSE_FIELD_TOKEN.fullmatch(text)
            and not _SENSITIVE_RESPONSE_FIELD.search(path)
            and text not in out
        ):
            out.append(text)
            if len(out) >= 64:
                break
    return sorted(out)


def _safe_network_execution_summary(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {
        key: max(0, min(100000, int(value.get(key) or 0)))
        for key in (
            "providerRequestCount",
            "successfulProviderRequestCount",
            "networkFailureCount",
        )
    }
    # Retain exact executed-reader script signals before the LLM prompt.
    # Do NOT equate playerScriptResourceCount (aggregate responses) with
    # script src attributes in the specific player document being repaired.
    # Unknown/boolean/negative counters fail closed instead of becoming 0.
    reader_counters = (
        "successfulPlayerResponseCount",
        "playerScriptResourceCount",
        "playerExternalScriptTagsSeenCount",
        "playerExternalScriptSrcMissingCount",
        "playerExternalScriptSrcSeenCount",
        "playerExternalScriptCandidatesEmptyCount",
        "playerExternalScriptFetchAttemptedCount",
        "playerExternalScriptCodeAcceptedCount",
        # Bounded source-owned Video.js hoster resolution receipts: a source-
        # executed terminal probe, never native decode or identity authority.
        "playerTypedHosterTerminalCount",
        "playerTypedHosterReaderTerminalCount",
    )
    for key in reader_counters:
        raw = value.get(key)
        if type(raw) is int and raw >= 0:
            out[key] = min(raw, 10000)
    if (
        out.get("playerExternalScriptTagsSeenCount", 0) > 0
        and out.get("playerExternalScriptSrcMissingCount", 0) > 0
        and out.get("playerExternalScriptSrcSeenCount") == 0
        and out.get("playerExternalScriptCandidatesEmptyCount", 0) > 0
        and out.get("playerExternalScriptFetchAttemptedCount") == 0
    ):
        out["readerScriptFrontier"] = "selected-script-scan-no-src-no-fetch"
        if out.get("playerScriptResourceCount", 0) > 0:
            out["readerScriptResourceAttribution"] = "aggregate-resources-not-proven-in-selected-reader"
    for key in ("methods", "stages", "responseKinds"):
        raw = value.get(key)
        out[key] = [
            str(item)[:48].casefold()
            for item in raw[:16]
            if str(item).strip()
        ] if isinstance(raw, list) else []
    deepest = str(value.get("deepestStage") or "").strip().casefold()
    if deepest:
        out["deepestStage"] = deepest[:48]
    fields = _safe_player_response_fields(value.get("playerResponseFields"))
    if fields:
        out["playerResponseFields"] = fields
    buckets = value.get("statusBuckets")
    if isinstance(buckets, dict):
        out["statusBuckets"] = {
            str(key)[:16]: max(0, min(100000, int(raw or 0)))
            for key, raw in buckets.items()
            if isinstance(raw, int) and not isinstance(raw, bool)
        }
    return out


def _safe_network_execution_delta(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {
        key: max(-100000, min(100000, int(value.get(key) or 0)))
        for key in (
            "providerRequestDelta",
            "successfulProviderRequestDelta",
            "networkFailureDelta",
            "stageRankDelta",
        )
    }
    # Requested-vs-executed script deltas are non-authoritative counters.
    # Keep only int values; malformed present telemetry must not be coerced.
    for key in (
        "playerExternalScriptTagsSeenDelta",
        "playerExternalScriptSrcMissingDelta",
        "playerExternalScriptSrcSeenDelta",
        "playerExternalScriptCandidatesEmptyDelta",
        "playerExternalScriptFetchAttemptedDelta",
        "playerTypedHosterTerminalDelta",
        "playerTypedHosterReaderTerminalDelta",
    ):
        raw = value.get(key)
        if type(raw) is int and -10000 <= raw <= 10000:
            out[key] = raw
    out["stageAdvanced"] = value.get("stageAdvanced") is True
    for key in ("newMethods", "newStages", "newResponseKinds"):
        raw = value.get(key)
        out[key] = [
            str(item)[:48].casefold()
            for item in raw[:16]
            if str(item).strip()
        ] if isinstance(raw, list) else []
    fields = _safe_player_response_fields(value.get("newPlayerResponseFields"))
    if fields:
        out["newPlayerResponseFields"] = fields
    buckets = value.get("statusBucketDelta")
    if isinstance(buckets, dict):
        out["statusBucketDelta"] = {
            str(key)[:16]: max(-100000, min(100000, int(raw or 0)))
            for key, raw in buckets.items()
            if isinstance(raw, int) and not isinstance(raw, bool)
        }
    for key in ("parentDeepestStage", "candidateDeepestStage"):
        if str(value.get(key) or "").strip():
            out[key] = str(value.get(key))[:48].casefold()
    return out


def _provider_negative_memory(payload: Any, provider_id: str) -> list[dict[str, Any]]:
    """Keep the provider's sanitized ledger intact for deterministic exclusions.

    The source ledger has NiakVIO's global retention bound. Prompt construction
    separately bounds the narrative history; truncating here makes the selector
    forget failed fingerprints before the publication guard checks them.
    """
    if not isinstance(payload, dict):
        return []
    wanted = _canon(provider_id)
    entries: list[Any] = []
    direct = payload.get("entries")
    if isinstance(direct, list):
        entries.extend(direct)
    experiment = payload.get("experimentMemory")
    if isinstance(experiment, dict) and isinstance(experiment.get("entries"), list):
        entries.extend(experiment.get("entries") or [])
    if not entries:
        return []
    out: list[dict[str, Any]] = []
    for value in entries:
        if not isinstance(value, dict) or _canon(value.get("providerId")) != wanted:
            continue
        network_summary = _safe_network_execution_summary(value.get("networkExecutionSummary"))
        network_delta = _safe_network_execution_delta(value.get("networkExecutionDelta"))
        out.append({
            "failureClass": str(value.get("failureClass") or "")[:120],
            "profile": str(value.get("profile") or "")[:120],
            "llmAdvisorExperimentFingerprint": str(value.get("llmAdvisorExperimentFingerprint") or "")[:80],
            "experimentVariant": value.get("experimentVariant"),
            "experimentGeneration": value.get("experimentGeneration"),
            "consecutiveFailures": trusted_count(value.get("consecutiveFailures")),
            "failures": trusted_count(value.get("failures")),
            "successes": trusted_count(value.get("successes")),
            "lastOutcome": str(value.get("lastOutcome") or "")[:120],
            "lastReason": str(value.get("lastReason") or "")[:240],
            **(
                {"executionObserved": value.get("executionObserved") is True}
                if "executionObserved" in value else {}
            ),
            **(
                {"causalExerciseObserved": value.get("causalExerciseObserved") is True}
                if "causalExerciseObserved" in value else {}
            ),
            **({"networkExecutionSummary": network_summary} if network_summary else {}),
            **({"networkExecutionDelta": network_delta} if network_delta else {}),
        })
    return out


def _merge_provider_negative_memory(
    payloads: list[Any],
    provider_id: str,
) -> list[dict[str, Any]]:
    """Merge sanitized Repair/Learning ledgers before advisor routing.

    Cross-day Learning can contain the newest executed advisor fingerprint
    before canonical Repair persistence catches up. This projection grants no
    proof, mutation, native-playback or publication authority.
    """
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    order: list[tuple[Any, ...]] = []
    for payload in payloads:
        for row in _provider_negative_memory(payload, provider_id):
            key = (
                str(row.get("failureClass") or "").casefold(),
                str(row.get("profile") or "").casefold(),
                str(row.get("llmAdvisorExperimentFingerprint") or "").casefold(),
                row.get("experimentVariant"),
                row.get("experimentGeneration"),
            )
            current = merged.get(key)
            if current is None:
                merged[key] = dict(row)
                order.append(key)
                continue
            prior_executed = current.get("executionObserved") is True
            incoming_executed = row.get("executionObserved") is True
            combined = {**current, **row}
            if "executionObserved" in current or "executionObserved" in row:
                combined["executionObserved"] = prior_executed or incoming_executed
            for field in ("consecutiveFailures", "failures", "successes"):
                combined[field] = max(
                    trusted_count(current.get(field)),
                    trusted_count(row.get(field)),
                )
            if prior_executed and not incoming_executed:
                combined["lastOutcome"] = current.get("lastOutcome")
                combined["lastReason"] = current.get("lastReason")
                for field in (
                    "causalExerciseObserved",
                    "networkExecutionSummary",
                    "networkExecutionDelta",
                ):
                    if field in current:
                        combined[field] = current[field]
                    else:
                        combined.pop(field, None)
            merged[key] = combined
    return [merged[key] for key in order]


def _safe_execution_coverage(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    keys = {
        "streamsReturned", "streamsPlayable", "identityContradictions",
        "announcedPlayerCandidates", "announcedVariantCandidates",
        "exploredPlayerRequests", "reachableHostCount", "maxPlayableHeight",
        "qualityHeightCount",
    }
    return {
        key: max(-100000, min(100000, raw))
        for key, raw in value.items()
        if key in keys and isinstance(raw, int) and not isinstance(raw, bool)
    }


def _provider_force_negative_memory(payload: Any, provider_id: str) -> list[dict[str, Any]]:
    """Return safe rejected Force execution outcomes without mutation/source text."""
    if not isinstance(payload, dict):
        return []
    wanted = _canon(provider_id)
    entries = payload.get("entries")
    if not isinstance(entries, list):
        return []
    out: list[dict[str, Any]] = []
    for value in entries:
        if not isinstance(value, dict) or _canon(value.get("providerId")) != wanted:
            continue
        # No coerced bool, fractional or string counter may become an
        # executed negative or positive prior for this provider.
        failures = trusted_count(value.get("consecutiveFailures"))
        successes = trusted_count(value.get("successes"))
        total_failures = trusted_count(value.get("failures"))
        if failures <= 0 and successes <= 0:
            continue
        out.append({
            "memoryRole": "force_sandbox_execution",
            "consecutiveFailures": failures,
            "failures": total_failures,
            "successes": successes,
            "lastOutcome": str(value.get("lastOutcome") or "")[:80],
            "lastReason": str(value.get("lastReason") or "")[:240],
            **{
                key: _safe_execution_coverage(value[key])
                for key in ("lastBaselineCoverage", "lastCandidateCoverage", "lastCoverageDelta")
                if _safe_execution_coverage(value.get(key))
            },
            "lastMutationSummary": [
                {
                    "scope": str(item.get("scope") or "")[:40],
                    "operation": str(item.get("operation") or "")[:40],
                    **({"family": str(item.get("family") or "")[:80]} if str(item.get("family") or "") else {}),
                    **({"path": str(item.get("path") or "")[:160]} if str(item.get("path") or "") else {}),
                }
                for item in (value.get("lastMutationSummary") or [])[:8]
                if isinstance(item, dict) and str(item.get("scope") or "")
            ],
            "mutationFingerprint": str(value.get("mutationFingerprint") or "")[:64],
            "mutationContextFingerprint": str(value.get("mutationContextFingerprint") or "")[:64],
            "lastCurrentSha": str(value.get("lastCurrentSha") or "")[:40],
            "sourceNiakvioSha": str(value.get("sourceNiakvioSha") or "")[:40],
            "sourceBrainLlmSha": str(value.get("sourceBrainLlmSha") or "")[:40],
            # An unverified old ledger is a prior, never proof that a child
            # was executed/materialized. These fields have identical semantics
            # in the generator, adapter, publisher and current-byte sandbox.
            "executionObserved": (
                value.get("executionObserved") is True
                and value.get("materializedMutationObserved") is True
                and value.get("causalExerciseObserved") is not False
                and _canon(value.get("lastOutcome")) not in
                {"profile unavailable", "not generated", "accepted", "verified", "success"}
            ),
            "materializedMutationObserved": value.get("materializedMutationObserved") is True,
            **({"causalExerciseObserved": value.get("causalExerciseObserved") is True}
               if "causalExerciseObserved" in value else {}),
        })

    # Keep every execution key for deterministic replay exclusions, newest
    # verdict first. Prompts independently select only recent narrative rows.
    # De-duplicate keys so the newest verdict supersedes any older outcome.
    recent: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in reversed(out):
        key = (
            str(row.get("mutationFingerprint") or "").casefold(),
            str(row.get("mutationContextFingerprint") or "").casefold(),
        )
        if key in seen:
            continue
        seen.add(key)
        recent.append(row)
    return recent

def _refine_failure_from_catalogue_source_targets(
    failure: object,
    observations: list[dict[str, Any]] | None,
) -> str:
    """Refine provider-local taxonomy from exact-parent sanitized target shape.

    This is diagnostic routing only. Independent source evidence never grants
    playback, identity, mutation or publication authority. It may only narrow
    an already provider-local unresolved failure; transport/environment classes
    remain authoritative and cannot be overwritten here.
    """
    current = str(failure or "").strip() or "unknown_failure"
    key = _canon(current).replace("-", "_").replace(" ", "_")
    refinable = {
        "chain_terminal_gap",
        "route_proven_gap",
        "search_gap",
        "unknown_failure",
        "provider_zero_before_provider_network",
        "network_zero_result",
        "content_lookup_completed_no_streams",
        "regression_provider",
        "regression_provider_js",
    }
    if key not in refinable:
        return current

    for observation in observations or []:
        if not isinstance(observation, dict):
            continue
        if observation.get("source") != "independent-ci-source-shape":
            continue
        if observation.get("historicalOnly") is not True:
            continue
        if observation.get("independentNetworkNotOfficialClient") is not True:
            continue
        if any(observation.get(flag) is not False for flag in (
            "proofAuthority",
            "publicationAuthority",
            "nativePlaybackAuthority",
            "providerMutationAuthority",
            "catalogueIdentityVerified",
            "episodeIdentityVerified",
            "sourceContractVerifiedOnOfficialTv",
        )):
            continue
        for row in observation.get("sourceObservations") or []:
            if not isinstance(row, dict):
                continue
            status = row.get("resolvedTargetStatus")
            if (
                type(status) is int
                and 200 <= status < 300
                and row.get("resolvedTargetShape") == "html_player"
                and row.get("resolvedTargetDirectMediaObserved") is False
                and row.get("resolvedTargetPlayerEmbedObserved") is True
                and type(row.get("resolvedTargetSameOrigin")) is bool
                and type(row.get("resolvedTargetRedirectObserved")) is bool
            ):
                return "media_extraction_gap"
    return current


def classify_census_failure(row: dict[str, Any]) -> str:
    explicit = str(row.get("failureClass") or "").strip()
    if explicit:
        return explicit

    status = _canon(row.get("status"))
    depths = " ".join(str(x) for x in row.get("evidenceDepth") or []).casefold()
    dominant = str(row.get("dominantIssue") or "").strip()

    if (
        "harness mismatch" in status
        or "harness/env blocked" in status
        or "client transport gap" in status
    ):
        return "transport_environment_gap"

    if row.get("candidateProof") or "candidate ok" in status:
        return "candidate_replay_gap"

    if "chain_reached" in depths or "chain reached" in status:
        return "chain_terminal_gap"

    if row.get("routeProof") or "route proven" in status:
        return "route_proven_gap"

    if "provider network blocked" in status:
        return "provider_transport_gap"

    if any(token in dominant for token in (
        "provider_network_http_error",
        "provider_network_exception",
        "provider_waf_challenge",
    )):
        return "provider_transport_gap"

    return dominant or str(row.get("status") or "unknown")

def _route_synthesis_policy(
    status: object,
    failure_class: object,
    route_contract: dict[str, Any] | None,
) -> dict[str, Any]:
    """Describe whether runtime synthesis may trust, extend or must rediscover routes.

    Current census status is the authority. Structured route DATA is an input to
    traversal/runtime synthesis, never permission to invent a route when current
    proof is absent.
    """
    status_key = _canon(status).replace("_", " ")
    failure_key = _canon(failure_class).replace("_", " ")
    contract = dict(route_contract or {})
    proven = 0
    for key in ("provenRouteCount", "runtimePlanRouteCount"):
        try:
            proven = max(proven, int(contract.get(key) or 0))
        except (TypeError, ValueError):
            pass
    live = contract.get("liveEvidence")
    if isinstance(live, dict):
        try:
            proven = max(proven, int(live.get("validatedRoutes") or 0))
        except (TypeError, ValueError):
            pass

    if status_key == "no proof":
        return {
            "mode": "rediscover_by_traversal",
            "runtimeSynthesisAllowed": False,
            "routeAuthority": "current_census_no_proof",
            "next": [
                "provider_authority_or_hub",
                "search_or_lookup",
                "detail",
                "season_episode_if_needed",
                "player_or_embed",
                "terminal_media",
            ],
        }
    if status_key == "route proven":
        return {
            "mode": "reuse_proven_route_then_advance_chain",
            "runtimeSynthesisAllowed": True,
            "routeAuthority": "current_route_proof",
            "forbidBlindSearchRediscovery": True,
            "provenRouteCount": proven,
        }
    if status_key == "chain reached":
        return {
            "mode": "continue_proven_chain_to_terminal",
            "runtimeSynthesisAllowed": True,
            "routeAuthority": "current_chain_proof",
            "forbidBlindSearchRediscovery": True,
            "provenRouteCount": proven,
        }
    if status_key == "candidate ok":
        return {
            "mode": "replay_current_candidate_before_new_route",
            "runtimeSynthesisAllowed": True,
            "routeAuthority": "current_candidate_proof",
            "forbidBlindSearchRediscovery": True,
            "provenRouteCount": proven,
        }
    if "transport" in failure_key and proven <= 0:
        return {
            "mode": "rediscover_by_traversal",
            "runtimeSynthesisAllowed": False,
            "routeAuthority": "no_current_route_proof",
            "next": [
                "provider_authority_or_hub",
                "search_or_lookup",
                "detail",
                "player_or_embed",
                "terminal_media",
            ],
        }
    return {
        "mode": "use_current_route_authority",
        "runtimeSynthesisAllowed": True,
        "routeAuthority": "current_provider_data",
        "provenRouteCount": proven,
    }


def request_from_checkout(
    root: str | Path,
    provider_id: str,
    *,
    supplemental_memory: list[Any] | None = None,
) -> RepairRequest:
    """Build one bounded LLM request from a read-only NiakVIO checkout.

    supplemental_memory carries sanitized execution/hypothesis history only.
    It may affect deterministic exclusion and LLM escalation, never proof,
    mutation, native playback or publication authority.
    """
    root = Path(root)
    wanted = _canon(provider_id)

    census = _load(root / "automation" / "provider-census-status.json", {})
    census_run = str(census.get("runId") or "") if isinstance(census, dict) else ""
    census_sharded = (
        _load(root / "automation" / f"provider-census-sharded-{census_run}.json", {})
        if census_run.isdigit()
        else {}
    )
    experience = _load(root / "automation" / "brain-repair-experience.json", {})
    memory = _load(root / "automation" / "brain-repair-memory.json", {})
    force_memory = _load(root / "automation" / "brain-llm-force-memory.json", {})
    current_repair = _load(root / "automation" / "provider-brain-repair-latest.json", {})
    targeted = _load(root / "automation" / "provider-targeted-regression-recovery-latest.json", {})
    waf = _load(root / "automation" / "provider-waf-browser-session-latest.json", {})
    retest = _load(root / "automation" / "provider-retest-brain-evidence-latest.json", {})
    retest_history = _load(root / "automation" / "provider-retest-brain-evidence-history.json", {})
    causal_memory = _load(root / "automation" / "brain-causal-diagnostics-history.json", {})
    user_client_reports = _load(root / "automation" / "user-client-provider-field-observations.json", {})
    android_tv_emulator = _load(root / "automation" / "brain-android-tv-emulator-history.json", {})
    portfolio_source = _load(root / "automation" / "brain-portfolio-authority-observations.json", {})
    catalogue_source_probe = _load(
        root / "automation" / "brain-catalogue-source-probe-history.json", {},
    )
    native_candidate_experiments = _load(
        root / "automation" / "brain-native-candidate-experiments.json", {}
    )
    refined = _load(root / "automation" / "provider-repair-batch-refined-latest.json", {})
    current_structure_payload = _load(
        root / "automation" / "provider-current-structure-evidence.json",
        {},
    )

    row: dict[str, Any] = {}
    for candidate in census.get("providers") or []:
        if isinstance(candidate, dict) and _canon(candidate.get("provider")) == wanted:
            row = candidate
            break

    provider_context = build_provider_context(root, provider_id)
    failure = classify_census_failure(row)
    coverage = (
        provider_context.get("runtime_variant_coverage")
        if isinstance(provider_context.get("runtime_variant_coverage"), dict)
        else {}
    )
    status_key = _canon(row.get("status")).replace("_", " ")
    if coverage.get("risk") == "high" and status_key in {"full ok", "partial ok"}:
        failure = "variant_coverage_gap"

    provider_experience: list[Any] = []
    if isinstance(experience, dict):
        for key in ("providers", "providerExperience", "experiences"):
            block = experience.get(key)
            if isinstance(block, dict):
                value = block.get(provider_id) or block.get(wanted)
                if value:
                    provider_experience.append(value)

    negative_memory = _merge_provider_negative_memory(
        [memory, *(supplemental_memory or [])],
        provider_id,
    )
    force_negative_memory = _provider_force_negative_memory(force_memory, provider_id)

    targeted_source_run = str(targeted.get("sourceCensusRunId") or "") if isinstance(targeted, dict) else ""
    targeted_current = (
        not targeted_source_run
        or not census_run
        or targeted_source_run == census_run
    )
    targeted_observation = (
        _provider_targeted_observation(targeted, provider_id)
        if targeted_current
        else {}
    )
    published_bundle = (
        provider_context.get("published_bundle")
        if isinstance(provider_context.get("published_bundle"), dict)
        else {}
    )
    current_repair_observation = _provider_current_repair_execution(
        current_repair,
        memory,
        provider_id,
        census_run_id=census_run,
        current_artifact_sha256=str(published_bundle.get("sha256") or ""),
        current_targeted_observation=targeted_observation,
    )
    if current_repair_observation and status_key not in {"full ok", "partial ok", "candidate ok"}:
        failure = str(current_repair_observation.get("failureClass") or failure)

    supported = (
        row.get("declaredLanes")
        or row.get("declaredTypes")
        or row.get("supportedTypes")
        or row.get("types")
        or []
    )
    if isinstance(supported, str):
        supported = [part.strip() for part in supported.split(";") if part.strip()]
    if not isinstance(supported, list):
        supported = []

    census_sharded_observation = _provider_sharded_observation(census_sharded, provider_id)
    dynamic_variant_gap = _dynamic_variant_coverage_gap(census_sharded_observation)
    if dynamic_variant_gap and status_key in {"full ok", "partial ok", "candidate ok"}:
        failure = "variant_coverage_gap"
    current_structure_observation = _provider_current_structure_evidence(
        current_structure_payload,
        provider_id,
    )
    active_manifest_scopes = []
    for candidate_path in (
        "manifest.json", "vf/manifest.json",
        "no-anime/manifest.json", "vf-no-anime/manifest.json",
    ):
        document = _load(root / candidate_path, {})
        if any(
            isinstance(item, dict)
            and _canon(item.get("id")) == wanted
            and item.get("enabled") is True
            for item in (document.get("scrapers") or [])
        ):
            active_manifest_scopes.append(candidate_path)
    user_client_observation = _provider_user_client_field_observation(
        user_client_reports, provider_id,
        active_manifest_scopes=active_manifest_scopes,
    )
    retest_observation = _provider_retest_observation(
        retest, census, provider_id,
        current_bundle_sha256=str(published_bundle.get("sha256") or row.get("providerArtifactSha256") or ""),
    )
    retest_history_observations = _provider_retest_history_observations(
        retest_history, provider_id,
        current_bundle_sha256=str(published_bundle.get("sha256") or row.get("providerArtifactSha256") or ""),
        current_census_run_id=census_run,
    )
    causal_diagnostic_priors = _provider_causal_diagnostic_priors(
        causal_memory, provider_id,
        current_bundle_sha256=str(published_bundle.get("sha256") or ""),
    )
    portfolio_source_observation = _provider_portfolio_authority_observation(
        portfolio_source, provider_id,
    )
    android_tv_observations = _provider_android_tv_emulator_observations(
        android_tv_emulator, provider_id,
        current_bundle_sha256=str(published_bundle.get("sha256") or ""),
        active_manifest_scopes=active_manifest_scopes,
    )
    catalogue_source_observations = _provider_catalogue_source_probe_observations(
        catalogue_source_probe, provider_id,
        current_bundle_sha256=str(published_bundle.get("sha256") or ""),
        active_manifest_scopes=active_manifest_scopes,
        official_tv_observations=android_tv_observations,
    )
    native_candidate_history = _provider_native_candidate_experiment_history(
        native_candidate_experiments, provider_id,
        current_bundle_sha256=str(published_bundle.get("sha256") or ""),
    )
    waf_observation = _provider_waf_observation(
        waf, provider_id,
        current_bundle_sha256=str(published_bundle.get("sha256") or row.get("providerArtifactSha256") or ""),
    )
    targeted_stages = {
        str(value or "").strip().casefold()
        for value in (targeted_observation.get("debugStages") or {}).values()
        if str(value or "").strip()
    }
    targeted_network = [
        item
        for rows in (targeted_observation.get("network") or {}).values()
        if isinstance(rows, list)
        for item in rows
        if isinstance(item, dict)
    ]
    provider_origin_network = [
        item
        for item in targeted_network
        if str(item.get("host") or "").strip().casefold() not in {
            "api.themoviedb.org",
            "www.themoviedb.org",
        }
    ]
    targeted_explicit_waf = "provider_waf_challenge" in targeted_stages
    targeted_provider_waf = (
        bool(provider_origin_network)
        and (
            targeted_explicit_waf
            or (
                all(int(item.get("status") or 0) in {401, 403, 429} for item in provider_origin_network)
                and (
                    targeted_stages <= {"provider_waf_challenge", "provider_network_http_error"}
                    or not targeted_stages
                )
            )
        )
        and not targeted_observation.get("playableLanes")
        and not targeted_observation.get("verifiedLanes")
    )
    content_profiles = set(waf_observation.get("contentProfiles") or [])
    browser_outcomes = set(waf_observation.get("browserOutcomes") or [])
    residential_outcomes = set(waf_observation.get("residentialOutcomes") or [])
    browser_content_reached = (
        "browser_content_reached" in browser_outcomes
        or "browser_content_reached" in residential_outcomes
    )
    native_like_content_reached = bool(
        content_profiles & {"nuvio-tv-ua-browser", "nuvio-tv-direct-http-approx", "nuvio-tv-okhttp-jvm"}
    )
    replay_rows = [
        row for row in (waf_observation.get("residentialReplay") or [])
        if isinstance(row, dict)
    ]
    replay_provider_signal = bool(replay_rows) and all(
        row.get("identitySafe") is True
        and int(row.get("contradictions") or 0) == 0
        and not (
            {
                str(row.get("debugStage") or "").strip().casefold(),
                *{
                    str(value or "").strip().casefold()
                    for value in row.get("sampleDebugStages") or []
                    if str(value or "").strip()
                },
            }
            & {"provider_waf_challenge", "provider_network_timeout", "timeout"}
        )
        and str(row.get("status") or "").strip().casefold() != "timeout"
        and "timeout" not in {
            str(value or "").strip().casefold()
            for value in row.get("sampleStatuses") or []
            if str(value or "").strip()
        }
        for row in replay_rows
    )
    persistent_waf = bool(browser_outcomes) and bool(residential_outcomes) and all(
        "challenge_persisted" in outcome
        for outcome in (browser_outcomes | residential_outcomes)
        if outcome
    )

    if targeted_provider_waf and replay_provider_signal:
        # Full provider replay through the residential exit outranks a narrow
        # WAF seed. If the actual provider runtime still reaches a clean
        # identity-safe zero/error after residential routing, keep the normal
        # provider failure class so Brain can repair it.
        pass
    elif targeted_provider_waf and persistent_waf:
        failure = "transport_environment_gap"
    elif targeted_provider_waf and browser_content_reached and native_like_content_reached:
        # The seed URL is reachable with audited Nuvio-like transport, but no
        # full provider replay has yet isolated a provider-local failure.
        failure = "client_transport_gap"
    elif targeted_explicit_waf:
        # A current provider probe has already classified an actual provider
        # request as an interactive challenge. HTTP 200 does not make that a
        # provider-code defect; keep it outside mutation until stronger replay
        # evidence proves a provider-local failure.
        failure = "provider_transport_gap"

    # Exact-parent target shape may narrow a provider-local gap after transport
    # ownership has been decided. It cannot turn browser/transport evidence into
    # provider mutation authority and never counts as media/playback proof.
    failure = _refine_failure_from_catalogue_source_targets(
        failure, catalogue_source_observations,
    )

    refined_groups = _provider_refined_groups(
        refined,
        provider_id,
        census_run_id=str(census.get("runId") or ""),
    )

    census_prior = {
        "sourceCensusRunId": census_run,
        "status": row.get("status"),
        "underlyingStatus": row.get("underlyingStatus"),
        "dominantIssue": row.get("dominantIssue"),
        "repairEligible": row.get("repairEligible"),
        "brainCheckRequired": row.get("brainCheckRequired"),
        "authorityClass": row.get("authorityClass"),
        "authorityConfidence": row.get("authorityConfidence"),
        "authorityAction": row.get("authorityAction"),
        "latestLaneVerdicts": row.get("latestLaneVerdicts") or [],
        "evidenceDepth": row.get("evidenceDepth") or [],
        "routeProof": row.get("routeProof") or [],
        "candidateProof": row.get("candidateProof") or [],
        "testedThisRun": row.get("testedThisRun") is True,
        "residentialProviderReplayClass": row.get("residentialProviderReplayClass"),
        "residentialProviderReplayEvidence": row.get("residentialProviderReplayEvidence") or [],
        "harnessTransportClass": row.get("harnessTransportClass"),
        "harnessTransportEvidence": row.get("harnessTransportEvidence") or [],
    }

    route_contract = (
        dict(provider_context.get("route_contract"))
        if isinstance(provider_context.get("route_contract"), dict)
        else {}
    )
    route_contract["synthesisPolicy"] = _route_synthesis_policy(
        row.get("status"),
        failure,
        route_contract,
    )
    if current_structure_observation:
        current_routes = [
            str(value.get("path") or "")
            for value in current_structure_observation.get("routes") or []
            if isinstance(value, dict) and str(value.get("path") or "").startswith("/")
        ][:12]
        if current_routes:
            route_contract["currentObservedRoutes"] = current_routes
            route_contract["currentObservedRoutesAuthority"] = "observation-only"
        provider_context["current_structure_evidence"] = current_structure_observation
    provider_context["route_contract"] = route_contract
    provider_context["advisor_experiment_history"] = [
        *negative_memory,
        # FORCE ingestion returns newest first, whereas prompt history keeps
        # a recent suffix. Store chronological order consistently here.
        *reversed(force_negative_memory),
    ]
    if native_candidate_history:
        provider_context["native_candidate_experiment_history"] = native_candidate_history
    references = build_validated_reference_patterns(
        root,
        provider_id,
        str(failure),
        census,
        target_context=provider_context,
        limit=3,
    )
    if references:
        provider_context["validated_reference_patterns"] = references

    return RepairRequest(
        provider_id=provider_id,
        failure_class=str(failure),
        status=str(row.get("status") or ""),
        supported_types=[str(x) for x in supported][:8],
        census_prior=census_prior,
        observations=[
            {"source": "census_current", "value": census_prior},
            *(
                [{"source": "official-android-tv-emulator", "value": item}
                 for item in android_tv_observations]
            ),
            *(
                [{"source": "independent-portfolio-source-probe", "value": portfolio_source_observation}]
                if portfolio_source_observation else []
            ),
            *(
                [{"source": "independent-catalogue-source-probe", "value": item}
                 for item in catalogue_source_observations]
            ),
            *(
                [{"source": "user-client-field-report", "value": user_client_observation}]
                if user_client_observation else []
            ),
            *(
                [{"source": "historical-provider-retest-media", "value": item}
                 for item in retest_history_observations]
            ),
            *(
                [{"source": "historical-brain-causal-diagnosis", "value": item}
                 for item in causal_diagnostic_priors]
            ),
            *(
                [{"source": "current-provider-retest-media", "value": retest_observation}]
                if retest_observation else []
            ),
            *(
                [{"source": "fast-repair-current", "value": current_repair_observation}]
                if current_repair_observation else []
            ),
            *(
                [{"source": "runtime-variant-coverage-current", "value": coverage}]
                if coverage else []
            ),
            *(
                [{"source": "targeted-regression-current", "value": targeted_observation}]
                if targeted_observation else []
            ),
            *(
                [{"source": "census-sharded-current", "value": census_sharded_observation}]
                if census_sharded_observation else []
            ),
            *(
                [{"source": "current-provider-structure", "value": current_structure_observation}]
                if current_structure_observation else []
            ),
            *(
                [{"source": "waf-client-differential-current", "value": waf_observation}]
                if waf_observation else []
            ),
            *(
                [{"source": "refined-repair-batch-current", "value": refined_groups}]
                if refined_groups else []
            ),
            {"source": "brain-repair-experience", "value": provider_experience[:4]},
            {"source": "brain-repair-memory", "value": list(reversed(negative_memory[-4:]))},
            *(
                [{"source": "brain-force-sandbox-memory", "value": force_negative_memory}]
                if force_negative_memory else []
            ),
        ],
        provider_context=provider_context,
    )

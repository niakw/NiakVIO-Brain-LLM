import hashlib
import json
import unittest

from niakvio_brain_llm.backend import StaticBackend
from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.document_memory import DocumentStore
from niakvio_brain_llm.planner import BrainPlanner, COMPACT_FORCE_SYSTEM_PROMPT, _compact_edit_to_mutation, _deterministic_catalog_identity_query_variants_mutation, _deterministic_class_text_boundary_mutation, _deterministic_optional_format_gate_mutation, _deterministic_quality_diversity_source_mutation, _deterministic_structural_force_mutation, _deterministic_variant_coverage_mutation, _force_memory_blocks_mutation, _resolve_structured_anchor
from niakvio_brain_llm.prompting import _force_source_windows, build_force_prompt_payload

class PlannerTests(unittest.TestCase):
    def test_force_prompts_exclude_recent_semantic_noops_without_weakening_proof(self):
        from niakvio_brain_llm.planner import SYSTEM_PROMPT
        for marker in ("regex character-class", "split/join"):
            self.assertIn(marker, SYSTEM_PROMPT)
        self.assertIn("[=:]", COMPACT_FORCE_SYSTEM_PROMPT)
        self.assertIn("split(\"/\").join(\"/\")", COMPACT_FORCE_SYSTEM_PROMPT)
        self.assertIn("abstain", COMPACT_FORCE_SYSTEM_PROMPT)
        self.assertIn("current", COMPACT_FORCE_SYSTEM_PROMPT)
        self.assertIn("terminal media", SYSTEM_PROMPT)

    def test_deterministic_variant_coverage_defers_quota_until_bounded_source_loop_finishes(self):
        source = (
            'function quality(f){return /(2160|1080|720|480)p/i.test(f)} '
            'async function resolve(){var out=[],urlSeen={};'
            'for(var k=0;k<links.length&&k<8&&!expired();k++){'
            'var z=await chain(links[k]);for(var n=0;n<z.length;n++)'
            'if(!urlSeen[z[n].url]){urlSeen[z[n].url]=1;out.push(z[n])}'
            'if(out.length>=4)break}return out}'
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "preferredRuntimeMutationSource": source,
                "runtime_variant_coverage": {
                    "riskKind": "variant-coverage-truncation",
                    "risk": "high",
                    "dimensions": ["quality", "source"],
                    "qualityHints": ["2160p", "1080p", "720p", "480p"],
                },
            },
        )
        mutation = _deterministic_variant_coverage_mutation(
            request,
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["scope"], "provider_bloc")
        self.assertEqual(mutation["family"], "bounded_variant_enumeration_before_cap")
        updated = source.replace(mutation["find"], mutation["replace"], 1)
        self.assertIn("k<8", updated)
        self.assertNotIn("if(out.length>=4)break", updated)
        self.assertIn("return out", updated)

    def test_deterministic_variant_negative_memory_advances_to_quality_source_slice(self):
        source = (
            'function files(src){var out=[],m,re=/[^ ]+\\.(?:mkv|mp4|avi)/gi;'
            'while((m=re.exec(src))!==null){out.push(m[0])}return out.slice(0,3)} '
            'function quality(f){var m=/(2160|1080|720|480)p/i.exec(f);return m?m[1]+"p":"HD"} '
            'async function resolve(){var out=[],urlSeen={};'
            'for(var k=0;k<links.length&&k<8&&!expired();k++){'
            'var z=await chain(links[k]);for(var n=0;n<z.length;n++)'
            'if(!urlSeen[z[n].url]){urlSeen[z[n].url]=1;out.push(z[n])}'
            'if(out.length>=4)break}return out}'
        )
        context = {
            "runtimeMutationSource": source,
            "preferredRuntimeMutationSource": source,
            "runtime_variant_coverage": {
                "riskKind": "variant-coverage-truncation",
                "risk": "high",
                "dimensions": ["quality", "source"],
                "mechanisms": ["global_output_quota_break", "source_list_slice_cap"],
                "qualityHints": ["2160p", "1080p", "720p", "480p"],
            },
            "current_structure_evidence": {
                "proofAuthority": False,
                "executionAuthority": False,
                "fanout": {"qualityHeights": [480, 720, 1080, 2160]},
            },
        }
        policy = {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]}
        first_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        first = _deterministic_variant_coverage_mutation(first_request, policy)
        self.assertIsNotNone(first)
        first_updated = source.replace(first["find"], first["replace"], 1)
        self.assertNotIn("if(out.length>=4)break", first_updated)
        self.assertIn("out.slice(0,3)", first_updated)

        fp = hashlib.sha256(
            json.dumps([first], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        second_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            observations=[{
                "source": "brain-force-sandbox-memory",
                "value": [{
                    "mutationFingerprint": fp,
                    "mutationContextFingerprint": "0" * 64,
                    "consecutiveFailures": 1,
                    "executionObserved": True,
                    "materializedMutationObserved": True,
                    "lastReason": "variant_coverage_stream_regression",
                }],
            }],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        second = _deterministic_variant_coverage_mutation(second_request, policy)
        self.assertIsNotNone(second)
        self.assertEqual(second["family"], "bounded_variant_enumeration_before_cap")
        self.assertEqual(source.count(second["find"]), 1)
        second_updated = source.replace(second["find"], second["replace"], 1)
        self.assertIn("if(out.length>=4)break", second_updated)
        self.assertNotIn("out.slice(0,3)", second_updated)
        self.assertIn("out.slice(0,4)", second_updated)

    def test_deterministic_variant_second_negative_advances_to_quality_diversity(self):
        source = (
            'function files(src){var out=[],seen={},re=/[^ ]+\\.(?:mkv|mp4|avi)/gi,m;'
            'while((m=re.exec(src))!==null){var f=String(m[0]);if(!seen[f]){seen[f]=1;out.push(f)}}'
            'return out.slice(0,3)} '
            'function quality(f){var m=/(2160|1080|720|480|360)p/i.exec(f);return m?m[1]+"p":"HD"} '
            'function finals(src){var out=[];if(/[?&]file=/i.test(src))out.push(src);return out.slice(0,4)} '
            'function expired(){return false} '
            'async function resolve(){var out=[];for(var k=0;k<links.length&&k<8&&!expired();k++){'
            'var z=await chain(links[k]);for(var n=0;n<z.length;n++)out.push(z[n]);'
            'if(out.length>=4)break}return out}'
        )
        context = {
            "runtimeMutationSource": source,
            "preferredRuntimeMutationSource": source,
            "runtime_variant_coverage": {
                "riskKind": "variant-coverage-truncation",
                "risk": "high",
                "dimensions": ["quality", "source"],
                "mechanisms": ["global_output_quota_break", "source_list_slice_cap"],
            },
            "current_structure_evidence": {
                "fanout": {"qualityHeights": [480, 720, 1080, 2160]},
            },
        }
        policy = {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]}

        first_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        first = _deterministic_variant_coverage_mutation(first_request, policy)
        self.assertIsNotNone(first)
        first_fp = hashlib.sha256(
            json.dumps([first], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()

        second_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            observations=[{
                "source": "brain-force-sandbox-memory",
                "value": [{
                    "mutationFingerprint": first_fp,
                    "consecutiveFailures": 1,
                    "executionObserved": True,
                    "materializedMutationObserved": True,
                    "lastReason": "variant_coverage_stream_regression",
                }],
            }],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        second = _deterministic_variant_coverage_mutation(second_request, policy)
        self.assertIsNotNone(second)
        second_fp = hashlib.sha256(
            json.dumps([second], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()

        third_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            observations=[{
                "source": "brain-force-sandbox-memory",
                "value": [
                    {
                        "mutationFingerprint": first_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "variant_coverage_stream_regression",
                    },
                    {
                        "mutationFingerprint": second_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "identity_gate:playable_identity_not_fully_verified",
                        "lastCoverageDelta": {
                            "maxPlayableHeight": 0,
                            "announcedVariantCandidates": -13,
                            "exploredPlayerRequests": -1,
                        },
                    },
                ],
            }],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        self.assertTrue(_force_memory_blocks_mutation(third_request, second))
        quality_direct = _deterministic_quality_diversity_source_mutation(third_request, policy)
        self.assertIsNotNone(quality_direct)
        third = _deterministic_variant_coverage_mutation(third_request, policy)
        self.assertIsNotNone(third)
        self.assertEqual(third["family"], "quality_stratified_variant_enumeration")
        updated = source.replace(third["find"], third["replace"], 1)
        self.assertIn("__qv", updated)
        self.assertIn("(2160|1080|720|480)p", updated)
        self.assertIn("return __qv.slice(0,4)", updated)
        self.assertIn("if(out.length>=4)break", updated)
        self.assertNotIn("return out.slice(0,3)", updated)
        self.assertIn("function finals(src)", updated)
        self.assertIn("return out.slice(0,4)", updated)

        third_fp = hashlib.sha256(
            json.dumps([third], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        fourth_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            observations=[{
                "source": "brain-force-sandbox-memory",
                "value": [
                    {
                        "mutationFingerprint": first_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "variant_coverage_stream_regression",
                    },
                    {
                        "mutationFingerprint": second_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "identity_gate:playable_identity_not_fully_verified",
                    },
                    {
                        "mutationFingerprint": third_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "variant_coverage_playable_regression",
                        "lastCoverageDelta": {
                            "maxPlayableHeight": -600,
                            "announcedVariantCandidates": -13,
                            "exploredPlayerRequests": -8,
                        },
                    },
                ],
            }],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        self.assertTrue(_force_memory_blocks_mutation(fourth_request, third))
        fourth = _deterministic_variant_coverage_mutation(fourth_request, policy)
        self.assertIsNotNone(fourth)
        self.assertEqual(
            fourth["family"],
            "cross_source_round_robin_before_global_cap",
        )
        fourth_updated = source.replace(fourth["find"], fourth["replace"], 1)
        self.assertIn("k<8", fourth_updated)
        self.assertIn("if(out.length>=4)break", fourth_updated)
        self.assertIn("for(var n=0;n<z.length&&n<1;n++)", fourth_updated)
        self.assertIn("return out.slice(0,3)", fourth_updated)

        fourth_fp = hashlib.sha256(
            json.dumps([fourth], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        fifth_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            observations=[{
                "source": "brain-force-sandbox-memory",
                "value": [
                    {
                        "mutationFingerprint": first_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "variant_coverage_stream_regression",
                    },
                    {
                        "mutationFingerprint": second_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "identity_gate:playable_identity_not_fully_verified",
                    },
                    {
                        "mutationFingerprint": third_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "variant_coverage_playable_regression",
                    },
                    {
                        "mutationFingerprint": fourth_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "identity_gate:playable_identity_not_fully_verified",
                        "lastCoverageDelta": {
                            "maxPlayableHeight": 0,
                            "announcedVariantCandidates": -13,
                            "exploredPlayerRequests": -1,
                        },
                    },
                ],
            }],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        self.assertTrue(_force_memory_blocks_mutation(fifth_request, fourth))
        fifth = _deterministic_variant_coverage_mutation(fifth_request, policy)
        self.assertIsNotNone(fifth)
        self.assertEqual(fifth["family"], "quality_aware_global_stop")
        fifth_updated = source.replace(fifth["find"], fifth["replace"], 1)
        self.assertIn("k<8", fifth_updated)
        self.assertIn("for(var n=0;n<z.length&&out.length<8;n++)", fifth_updated)
        self.assertIn("Object.keys(__qh).length>=4", fifth_updated)
        self.assertIn("out.length>=8", fifth_updated)
        self.assertIn("/(2160|1080|720|480)p/i", fifth_updated)
        self.assertNotIn("if(out.length>=4)break", fifth_updated)
        self.assertIn("return out.slice(0,3)", fifth_updated)

        fifth_fp = hashlib.sha256(
            json.dumps([fifth], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        sixth_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            observations=[{
                "source": "brain-force-sandbox-memory",
                "value": [
                    {"mutationFingerprint": first_fp, "consecutiveFailures": 1, "executionObserved": True, "materializedMutationObserved": True},
                    {"mutationFingerprint": second_fp, "consecutiveFailures": 1, "executionObserved": True, "materializedMutationObserved": True},
                    {"mutationFingerprint": third_fp, "consecutiveFailures": 1, "executionObserved": True, "materializedMutationObserved": True},
                    {"mutationFingerprint": fourth_fp, "consecutiveFailures": 1, "executionObserved": True, "materializedMutationObserved": True},
                    {
                        "mutationFingerprint": fifth_fp,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                        "lastReason": "variant_coverage_no_verified_dimension_gain",
                        "lastCoverageDelta": {
                            "maxPlayableHeight": 0,
                            "announcedVariantCandidates": -13,
                            "exploredPlayerRequests": -1,
                        },
                    },
                ],
            }],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        self.assertTrue(_force_memory_blocks_mutation(sixth_request, fifth))
        sixth = _deterministic_variant_coverage_mutation(sixth_request, policy)
        self.assertIsNotNone(sixth)
        self.assertEqual(
            sixth["family"],
            "bidirectional_source_frontier_before_global_cap",
        )
        sixth_updated = source.replace(sixth["find"], sixth["replace"], 1)
        self.assertIn(
            "chain(links[(k%2===0)?Math.floor(k/2):(links.length-1-Math.floor(k/2))])",
            sixth_updated,
        )
        self.assertIn("k<8&&!expired()", sixth_updated)
        self.assertIn("if(out.length>=4)break", sixth_updated)
        self.assertIn("return out.slice(0,3)", sixth_updated)

    def test_deterministic_variant_source_slice_requires_observed_quality_gain(self):
        source = (
            'function files(src){var out=[];return out.slice(0,3)} '
            'async function resolve(){var out=[];for(var k=0;k<links.length&&k<8;k++){'
            'var z=await chain(links[k]);for(var n=0;n<z.length;n++)out.push(z[n]);'
            'if(out.length>=4)break}return out}'
        )
        context = {
            "runtimeMutationSource": source,
            "preferredRuntimeMutationSource": source,
            "runtime_variant_coverage": {
                "riskKind": "variant-coverage-truncation",
                "risk": "high",
                "dimensions": ["quality", "source"],
            },
            "current_structure_evidence": {
                "fanout": {"qualityHeights": [480, 720, 1080]},
            },
        }
        policy = {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]}
        first_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        first = _deterministic_variant_coverage_mutation(first_request, policy)
        self.assertIsNotNone(first)
        fp = hashlib.sha256(
            json.dumps([first], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        second_request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            observations=[{
                "source": "brain-force-sandbox-memory",
                "value": [{
                    "mutationFingerprint": fp,
                    "mutationContextFingerprint": "0" * 64,
                    "consecutiveFailures": 1,
                    "executionObserved": True,
                    "materializedMutationObserved": True,
                }],
            }],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        self.assertIsNone(_deterministic_variant_coverage_mutation(second_request, policy))

    def test_deterministic_variant_coverage_widens_bounded_player_fanout_header_caps(self):
        source = (
            'async function terminal(rows,ref){var out=[],seen={};'
            'for(var i=0;i<rows.length&&i<8;i++){'
            'var direct=await _crawlDirectMedia([rows[i].url],ref,2);'
            'for(var j=0;j<direct.length&&out.length<8;j++){'
            'if(!seen[direct[j].url]){seen[direct[j].url]=1;out.push(direct[j])}}}'
            'return out}'
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "preferredRuntimeMutationSource": source,
                "runtime_variant_coverage": {
                    "riskKind": "variant-coverage-truncation",
                    "risk": "high",
                    "dimensions": ["quality", "source"],
                    "qualityHints": ["2160p", "1080p", "720p", "480p"],
                },
            },
        )
        mutation = _deterministic_variant_coverage_mutation(
            request,
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["family"], "bounded_variant_enumeration_before_cap")
        updated = source.replace(mutation["find"], mutation["replace"], 1)
        self.assertIn("i<16", updated)
        self.assertIn("out.length<32", updated)
        self.assertNotIn("i<8", updated)
        self.assertNotIn("out.length<8", updated)

    def test_deterministic_variant_coverage_prefers_terminal_fanout_over_search_quota(self):
        source = (
            'async function search(als){var out=[];'
            'for(var i=0;i<als.length&&i<5;i++){out.push(als[i]);if(out.length>=4)break}'
            'return out} '
            'async function terminal(rows,referer,q){var out=[],seen={};'
            'for(var i=0;i<rows.length&&i<8;i++){var direct=[];'
            'try{if(typeof _crawlDirectMedia==="function")'
            'direct=await _crawlDirectMedia([rows[i].url],referer,2)}catch(_e){direct=[]}'
            'if(!Array.isArray(direct))continue;'
            'for(var j=0;j<direct.length&&out.length<8;j++){'
            'var row=direct[j];if(!row||seen[row.url])continue;'
            'seen[row.url]=1;out.push(row)}}return out}'
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "preferredRuntimeMutationSource": source,
                "runtime_variant_coverage": {
                    "riskKind": "variant-coverage-truncation",
                    "risk": "high",
                    "dimensions": ["language", "player"],
                    "qualityHints": [],
                },
            },
        )
        mutation = _deterministic_variant_coverage_mutation(
            request,
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["family"], "bounded_variant_enumeration_before_cap")
        updated = source.replace(mutation["find"], mutation["replace"], 1)
        self.assertIn("if(out.length>=4)break", updated)
        self.assertIn("i<16", updated)
        self.assertIn("out.length<32", updated)
        self.assertNotIn("i<rows.length&&i<8", updated)
        self.assertNotIn("direct.length&&out.length<8", updated)

    def test_deterministic_variant_coverage_header_caps_require_shared_player_crawler(self):
        source = (
            'async function resolve(rows){var out=[];'
            'for(var i=0;i<rows.length&&i<8;i++){'
            'for(var j=0;j<rows[i].length&&out.length<8;j++)out.push(rows[i][j])}'
            'return out}'
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "runtime_variant_coverage": {
                    "riskKind": "variant-coverage-truncation",
                    "risk": "high",
                    "dimensions": ["quality", "source"],
                    "qualityHints": ["1080p", "720p", "480p"],
                },
            },
        )
        mutation = _deterministic_variant_coverage_mutation(
            request,
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        self.assertIsNone(mutation)

    def test_deterministic_variant_coverage_extracts_last_resolver_before_wrapper_registration(self):
        source = (
            'function quality(f){var m=/(2160|1080|720|480)p/i.exec(f);return m?m[1]+"p":"HD"} '
            'async function chain(mv){var names=files(mv).slice(0,3),out=[];'
            'for(var i=0;i<names.length&&!expired();i++){var us=finals(names[i]);'
            'for(var j=0;j<us.length;j++)out.push(us[j]);if(out.length>=4)break}return out} '
            'async function resolve(){var out=[],urlSeen={};'
            'for(var k=0;k<links.length&&k<8&&!expired();k++){var z=await chain(links[k]);'
            'for(var n=0;n<z.length;n++)if(!urlSeen[z[n]]){urlSeen[z[n]]=1;out.push(z[n])}'
            'if(out.length>=4)break}return out} '
            'try{globalThis.__runtimeResolver={resolve:resolve}}catch(_e){}'
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "preferredRuntimeMutationSource": source,
                "runtime_variant_coverage": {
                    "riskKind": "variant-coverage-truncation",
                    "risk": "high",
                    "dimensions": ["quality", "language"],
                    "qualityHints": ["2160p", "1080p", "720p", "480p"],
                },
            },
        )
        mutation = _deterministic_variant_coverage_mutation(
            request,
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["family"], "bounded_variant_enumeration_before_cap")
        updated = source.replace(mutation["find"], mutation["replace"], 1)
        self.assertIn("for(var k=0;k<links.length&&k<8&&!expired();k++)", updated)
        self.assertIn("if(out.length>=4)break}return out} async function resolve", updated)
        self.assertNotIn(
            "for(var k=0;k<links.length&&k<8&&!expired();k++){var z=await chain(links[k]);"
            "for(var n=0;n<z.length;n++)if(!urlSeen[z[n]]){urlSeen[z[n]]=1;out.push(z[n])}"
            "if(out.length>=4)break",
            updated,
        )
        self.assertIn("__runtimeResolver={resolve:resolve}", updated)

    def test_deterministic_variant_coverage_refuses_unbounded_source_loop(self):
        source = (
            'async function resolve(){var out=[];'
            'for(var k=0;k<links.length;k++){var z=await chain(links[k]);'
            'for(var n=0;n<z.length;n++)out.push(z[n]);'
            'if(out.length>=4)break}return out}'
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="variant_coverage_gap",
            status="FULL_OK",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "runtime_variant_coverage": {
                    "riskKind": "variant-coverage-truncation",
                    "risk": "high",
                    "dimensions": ["quality", "source"],
                    "qualityHints": ["2160p", "1080p", "720p", "480p"],
                },
            },
        )
        mutation = _deterministic_variant_coverage_mutation(
            request,
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        self.assertIsNone(mutation)

    def test_compact_force_function_unit_prompt_requires_body_only_rewrite(self):
        self.assertIn("kind=function_unit", COMPACT_FORCE_SYSTEM_PROMPT)
        self.assertIn("NEW FUNCTION BODY ONLY", COMPACT_FORCE_SYSTEM_PROMPT)
        self.assertIn("Never emit or rename the function declaration/name/signature", COMPACT_FORCE_SYSTEM_PROMPT)

    def test_deterministic_class_prefix_collision_synthesizes_exact_boundary(self):
        source = r'''function classBlocks(html,cls){var esc=cls;var re=new RegExp("\\b"+esc+"\\b");return re.test(html)?[html]:[]} async function resolve(args){return []}'''
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"targeted-regression-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format,movie-card-content"
                ]},
            }],
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":source,
            },
        )
        mutation = _deterministic_structural_force_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["scope"], "provider_bloc")
        self.assertEqual(mutation["family"], "exact_class_token_boundary")
        updated = source.replace(mutation["find"], mutation["replace"], 1)
        self.assertIn('(?![-_])', updated)
        self.assertNotEqual(updated, source)

    def test_deterministic_mixed_nested_class_container_uses_balanced_extraction(self):
        source = r'''function classBlocks(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&"),re=new RegExp("<(?:div|article|li|a)\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} async function resolve(args){return []}'''
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"targeted-regression-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format,movie-card-content;"
                    "classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=24;"
                    "tags=a,div,span;signals=movie,series,year]"
                ]},
            }],
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":source,
            },
        )
        mutation = _deterministic_structural_force_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["scope"], "provider_bloc")
        self.assertEqual(mutation["family"], "balanced_class_container")
        updated = source.replace(mutation["find"], mutation["replace"], 1)
        self.assertIn("closeRe", updated)
        self.assertIn('(?![-_])', updated)
        self.assertNotIn("starts[i+1].at", updated)
        self.assertNotEqual(updated, source)

    def test_deterministic_classfacts_only_focuses_prefix_collision(self):
        source = r'''function classBlocks(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&"),re=new RegExp("<(?:div|article|li|a)\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} async function resolve(args){return []}'''
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"census-sharded-current",
                "value":{"structureHints":[
                    "movie:classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=24;"
                    "tags=a,div,span;signals=movie,series,year]"
                    "[movie-card-format;count=12;selfHref=0;nestedAnchors=0;"
                    "tags=span;signals=movie,series]"
                ]},
            }],
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":source,
            },
        )
        mutation = _deterministic_structural_force_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["family"], "balanced_class_container")

    def test_deterministic_balanced_container_prefers_classblocks_when_classtext_also_matches(self):
        source = r'''function classText(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&"),re=new RegExp("<span\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi");return re.test(html)?"x":""} function classBlocks(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&"),re=new RegExp("<(?:div|article|li|a)\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} async function resolve(args){return []}'''
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"targeted-regression-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format,movie-card-content;"
                    "classFacts=[movie-card;count=12;selfHref=0;nestedAnchors=24;"
                    "tags=a,div,span;signals=movie,series,year]"
                ]},
            }],
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":source,
            },
        )
        mutation = _deterministic_structural_force_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["family"], "balanced_class_container")
        self.assertIn("closeRe", mutation["replace"])
        self.assertIn("starts=[]", mutation["find"])

    def test_deterministic_duplicate_patch_and_bloc_prefers_durable_patch(self):
        runtime = r'''function classBlocks(html,cls){var esc=cls,re=new RegExp("<div\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} async function resolve(args){return []}'''
        patch = (
            'MANAGED_FIX_ID="PROVIDER.DEMO.RUNTIME.V1"\n'
            'RUNTIME = r"""' + runtime + '"""\n'
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"census-sharded-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format,movie-card-content;"
                    "classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=24;"
                    "tags=a,div,span;signals=movie,series,year]"
                ]},
            }],
            allowed_mutations=["provider_patch","provider_bloc"],
            provider_context={
                "registered_patch_sources":{"scripts/provider_patches/demo_runtime_v1.py":patch},
                "preferredRuntimeMutationSource":runtime,
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":runtime,
            },
        )
        mutation = _deterministic_structural_force_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_patch","provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["scope"], "provider_patch")
        self.assertEqual(mutation["path"], "scripts/provider_patches/demo_runtime_v1.py")
        self.assertIn("closeRe", mutation["diff"])

    def test_deterministic_negative_memory_blocks_identical_provider_bloc(self):
        runtime = r'''function classBlocks(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\    def test_deterministic_negative_memory_advances_to_class_text_boundary(self):
")"),re=new RegExp("<(?:div|article|li|a)\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} async function resolve(args){return []}'''
        observations = [{
            "source":"census-sharded-current",
            "value":{"structureHints":[
                "movie:classes=movie-card,movie-card-format,movie-card-content;"
                "classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=24;"
                "tags=a,div,span;signals=movie,series,year]"
            ]},
        }]
        context = {
            "preferredRuntimeMutationSource":runtime,
            "runtimeMutationFilename":"providers/demo.js",
            "runtimeMutationSource":runtime,
        }
        policy = {"allow_mutations":True,"allowed_scopes":["provider_bloc"]}
        first_request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=observations,
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        first = _deterministic_structural_force_mutation(first_request, policy)
        self.assertIsNotNone(first)
        self.assertEqual(first["scope"], "provider_bloc")
        fp = hashlib.sha256(
            json.dumps([first], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        second_request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[
                *observations,
                {"source":"brain-force-sandbox-memory","value":[{
                    "mutationFingerprint":fp,
                    "mutationContextFingerprint":"f"*64,
                    "consecutiveFailures":1,
                    "executionObserved": True,
                    "materializedMutationObserved": True,
                }]},
            ],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        second = _deterministic_structural_force_mutation(second_request, policy)
        self.assertIsNone(second)

    def test_class_text_progression_ignores_linewise_container_helper(self):
        runtime = r'''function classText(html,cls){var re=new RegExp("class="+cls.replace(/x/g,"x")+"\\b");return re.test(html)?"x":""}
function classBlocks(html,cls){var re=new RegExp("class="+cls.replace(/x/g,"x")+"\\b"),starts=[],m,out=[];while((m=re.exec(html||""))!==null){starts.push({at:m.index})}for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:String(html||"").length;out.push({html:String(html||"").slice(starts[i].at,end)})}return out}
function resolve(){return []}'''
        path = "scripts/provider_patches/demo_runtime_v1.py"
        patch = 'WRAPPER = r"""' + runtime + '"""\n'
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"targeted-regression-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format,movie-card-content"
                ]},
            }],
            allowed_mutations=["provider_patch"],
            provider_context={"registered_patch_sources": {path: patch}},
        )
        mutation = _deterministic_class_text_boundary_mutation(
            request,
            {"allow_mutations": True, "allowed_scopes": ["provider_patch"]},
        )
        self.assertIsNotNone(mutation)
        self.assertIn("function classText", mutation["diff"])
        changed = [
            line for line in mutation["diff"].splitlines()
            if line[:1] in {"+", "-"} and not line.startswith(("+++", "---"))
        ]
        self.assertTrue(changed)
        self.assertTrue(all("function classBlocks" not in line for line in changed))
        self.assertIn("(?![-_])", mutation["diff"])

    def test_provider_bloc_negative_memory_advances_to_class_text_boundary(self):
        runtime = r'''function attr(tag,key){var m=String(tag||"").match(new RegExp("\\b"+key+"\\s*=\\s*[\\x22\\x27]([^\\x22\\x27]+)[\\x22\\x27]","i"));return m?m[1]:""} function classText(html,cls){var re=new RegExp("<span\\b[^>]*class=[\\x22\\x27][^\\x22\\x27]*\\b"+cls.replace(/[-/\\^$*+?.()|[\\]{}]/g,"\\$&")+"\\b[^\\x22\\x27]*[\\x22\\x27][^>]*>","i");return re.test(html)?"x":""} function classBlocks(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\\]{}]/g,"\\$&"),re=new RegExp("<(?:div|article|li|a)\\b[^>]*class=[\\x22\\x27][^\\x22\\x27]*\\b"+esc+"\\b[^\\x22\\x27]*[\\x22\\x27][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} function resolve(){return []}'''
        evidence = [{
            "source":"census-sharded-current",
            "value":{"structureHints":[
                "movie:classes=movie-card,movie-card-format,movie-card-content;"
                "classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=24;"
                "tags=a,div,span;signals=movie,series,year]"
            ]},
        }]
        context = {
            "preferredRuntimeMutationSource": runtime,
            "runtimeMutationFilename": "providers/demo.js",
            "runtimeMutationSource": runtime,
        }
        policy = {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]}
        first_request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=evidence,
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        first = _deterministic_structural_force_mutation(first_request, policy)
        self.assertIsNotNone(first)
        self.assertEqual(first["scope"], "provider_bloc")
        self.assertEqual(first["family"], "balanced_class_container")
        fp = hashlib.sha256(
            json.dumps([first], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()

        second_request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[
                *evidence,
                {"source":"brain-force-sandbox-memory","value":[{
                    "mutationFingerprint": fp,
                    "mutationContextFingerprint": "f"*64,
                    "consecutiveFailures": 1,
                    "executionObserved": True,
                    "materializedMutationObserved": True,
                }]},
            ],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        second = _deterministic_structural_force_mutation(second_request, policy)
        self.assertIsNotNone(second)
        self.assertEqual(second["scope"], "provider_bloc")
        self.assertEqual(second["family"], "class_text_boundary")
        self.assertIn("(?![-_])", second["replace"])
        self.assertNotIn("starts[i+1].at", second["replace"])

        second_fp = hashlib.sha256(
            json.dumps([second], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        third_request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[
                *evidence,
                {"source":"brain-force-sandbox-memory","value":[
                    {
                        "mutationFingerprint": fp,
                        "mutationContextFingerprint": "f"*64,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                    },
                    {
                        "mutationFingerprint": second_fp,
                        "mutationContextFingerprint": "e"*64,
                        "consecutiveFailures": 1,
                        "executionObserved": True,
                        "materializedMutationObserved": True,
                    },
                ]},
            ],
            allowed_mutations=["provider_bloc"],
            provider_context=context,
        )
        third = _deterministic_structural_force_mutation(third_request, policy)
        self.assertIsNotNone(third)
        self.assertEqual(third["scope"], "provider_bloc")
        self.assertEqual(third["family"], "exact_class_attribute_tokens")
        self.assertIn('attr(m[0],"class").split(/\\s+/)', third["replace"])
        self.assertIn("names.indexOf(cls)>=0", third["replace"])
        self.assertNotIn('"+esc+"', third["replace"])

    def test_deterministic_negative_memory_advances_to_class_text_boundary(self):
        runtime = r'''function classText(html,cls){var re=new RegExp("<[a-z0-9]+\\b[^>]*class=[\"'][^\"']*\\b"+cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&")+"\\b[^\"']*[\"'][^>]*>([\\s\\S]*?)<\\/[a-z0-9]+>","i"),m=re.exec(html||"");return m?m[1]:""} function classBlocks(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&"),re=new RegExp("<(?:div|article|li|a)\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} async function resolve(args){return []}'''
        patch = (
            'MANAGED_FIX_ID="PROVIDER.DEMO.RUNTIME.V1"\n'
            'RUNTIME = r"""' + runtime + '"""\n'
        )
        patch_path = "scripts/provider_patches/demo_runtime_v1.py"
        digest = hashlib.sha256(patch.encode("utf-8")).hexdigest()
        base_observations = [{
            "source":"census-sharded-current",
            "value":{"structureHints":[
                "movie:classes=movie-card,movie-card-format,movie-card-formats;"
                "classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=24;"
                "tags=a,div,span;signals=movie,series,year]"
            ]},
        }]
        context = {
            "registered_patch_sources":{patch_path:patch},
            "registered_patch_sha256":{patch_path:digest},
            "preferredRuntimeMutationSource":runtime,
            "runtimeMutationFilename":"providers/demo.js",
            "runtimeMutationSource":runtime,
        }
        policy = {"allow_mutations":True,"allowed_scopes":["provider_patch","provider_bloc"]}
        first_request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=base_observations,
            allowed_mutations=["provider_patch","provider_bloc"],
            provider_context=context,
        )
        first = _deterministic_structural_force_mutation(first_request, policy)
        self.assertIsNotNone(first)
        self.assertIn("closeRe", first["diff"])

        fp = hashlib.sha256(
            json.dumps([first], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        ctx_fp = hashlib.sha256(
            json.dumps(
                [{"scope":"provider_patch","path":patch_path,"sha256":digest}],
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii")
        ).hexdigest()

        second_request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[
                *base_observations,
                {"source":"brain-force-sandbox-memory","value":[{
                    "mutationFingerprint":fp,
                    "mutationContextFingerprint":ctx_fp,
                    "consecutiveFailures":2,
                    "executionObserved": True,
                    "materializedMutationObserved": True,
                }]},
            ],
            allowed_mutations=["provider_patch","provider_bloc"],
            provider_context=context,
        )
        second = _deterministic_structural_force_mutation(second_request, policy)
        self.assertIsNotNone(second)
        self.assertIn("function classText", second["diff"])
        self.assertIn("(?![-_])", second["diff"])
        self.assertNotIn("closeRe", second["diff"])




    def test_deterministic_catalog_identity_query_variants_are_bounded_and_identity_safe(self):
        runtime = r'''function s(v){return String(v||"").trim()} function norm(v){return s(v).toLowerCase()} function base(){return "https://example.invalid"} async function meta(q){return {title:"Localized",original_title:"Original",name:"Show",original_name:"Original Show"}} async function fetchText(u,r){return null} function classBlocks(h,c){return []} function classText(h,c){return ""} function visible(h){return ""} function attr(t,k){return ""} function anchors(h,b){return []} function abs(u,b){return u} function scoreTitle(a,b){return 0} async function detail(q,m){var b=base();if(!b||!m.title)return null;var query=q.type==="tv"?m.title+" Season "+q.season:(m.title+(m.year?" "+m.year:""));var sr=await fetchText(b+"/?s="+encodeURIComponent(query),b+"/");if(!sr)return null;var cards=classBlocks(sr.text,"movie-card"),best=null;for(var i=0;i<cards.length;i++){var card=cards[i],title=classText(card.html,"movie-card-title")||visible(card.html),format=classText(card.html,"movie-card-format"),metaText=classText(card.html,"movie-card-meta"),href=attr(card.tag,"href"),aa=anchors(card.html,sr.url);if(!href&&aa.length)href=aa[0].url;href=abs(href,sr.url);if(!href)continue;if(q.type==="tv"&&!/series/i.test(format))continue;if(q.type==="movie"&&!/movies?/i.test(format))continue;var sc=scoreTitle(m.title,title),ym=metaText.match(/\\b(19|20)\\d{2}\\b/),y=ym?Number(ym[0]):0,w=Number(m.year)||0;if(w&&y){if(y===w)sc+=0.35;else if(Math.abs(y-w)>1)sc-=0.5}if(q.type==="tv"){var sm=title.match(/(?:season\\s*|s)(\\d+)/i);if(sm&&Number(sm[1])===q.season)sc+=0.4;else if(sm)sc-=0.6}if(!best||sc>best.score)best={url:href,score:sc,title:title}}if(!best||best.score<0.7)return null;return await fetchText(best.url,sr.url)}'''
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"census-sharded-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-title;provider-http-2xx",
                    "tv:classes=movie-card-format;provider-network-zero-result",
                ]},
            }],
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":runtime,
                "preferredRuntimeMutationSource":runtime,
            },
        )
        mutation = _deterministic_catalog_identity_query_variants_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["family"], "catalog_identity_query_variants")
        updated = runtime.replace(mutation["find"], mutation["replace"], 1)
        self.assertIn("raw.original_title||raw.title", updated)
        self.assertIn("raw.original_name||raw.name", updated)
        self.assertIn("queries.length&&qi<6", updated)
        self.assertIn("Math.max(scoreTitle(m.title,title),alt?scoreTitle(alt,title):0)", updated)
        self.assertIn('q.type==="tv"&&!/series/i.test(format)', updated)
        self.assertIn('q.type==="movie"&&!/movies?/i.test(format)', updated)
        self.assertLessEqual(len(mutation["replace"]), 1800)


    def test_deterministic_optional_format_gate_preserves_known_type_and_allows_missing_label(self):
        runtime = r'''function classBlocks(html,cls){return []} function classText(html,cls){return ""} function anchors(html,b){return []} function scoreTitle(a,b){return 1} async function detail(q,m){var sr={text:"",url:"https://example.invalid/"},cards=classBlocks(sr.text,"movie-card"),best=null;for(var i=0;i<cards.length;i++){var card=cards[i],title=classText(card.html,"movie-card-title"),format=classText(card.html,"movie-card-format"),href="",aa=anchors(card.html,sr.url);if(!href&&aa.length)href=aa[0].url;if(!href)continue;if(q.type==="tv"&&!/series/i.test(format))continue;if(q.type==="movie"&&!/movies?/i.test(format))continue;var sc=scoreTitle(m.title,title);if(!best||sc>best.score)best={url:href,score:sc}}return best} function resolve(){return []}'''
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"census-sharded-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format,movie-card-title;"
                    "classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=12;"
                    "tags=a,div;signals=movie,series,year]"
                ]},
            }],
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":runtime,
                "preferredRuntimeMutationSource":runtime,
            },
        )
        mutation = _deterministic_optional_format_gate_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        self.assertIsNotNone(mutation)
        self.assertEqual(mutation["family"], "optional_metadata_format_gate")
        self.assertIn('format&&!/series/i.test(format)', mutation["replace"])
        self.assertIn('q.type==="movie"&&format', mutation["replace"])
        self.assertNotIn('q.type==="movie"&&!/movies?/i.test(format)', mutation["replace"])


    def test_class_text_progression_scans_beyond_compact_prompt_unit_budget(self):
        helpers = " ".join(
            f"function helper{i}(html,cls){{return html.indexOf(cls)>=0?html:''}}"
            for i in range(10)
        )
        runtime = (
            r'''function classBlocks(html,cls){var esc=cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&"),re=new RegExp("<(?:div|article|li|a)\\b[^>]*class=[\"'][^\"']*\\b"+esc+"\\b[^\"']*[\"'][^>]*>","gi"),starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} '''
            + helpers
            + r''' function detail(html,cls){return classBlocks(html,cls)} function resolve(html,cls){return detail(html,cls)} function classText(html,cls){var re=new RegExp("<[a-z0-9]+\\b[^>]*class=[\"'][^\"']*\\b"+cls.replace(/[-/\\^$*+?.()|[\]{}]/g,"\\$&")+"\\b[^\"']*[\"'][^>]*>([\\s\\S]*?)<\\/[a-z0-9]+>","i"),m=re.exec(html||"");return m?m[1]:""}'''
        )
        patch_path = "scripts/provider_patches/demo_runtime_v1.py"
        patch = 'MANAGED_FIX_ID="PROVIDER.DEMO.RUNTIME.V1"\nRUNTIME = r"""' + runtime + '"""\n'
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"census-sharded-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format;"
                    "classFacts=[movie-card;count=12;selfHref=1;nestedAnchors=24;"
                    "tags=a,div,span;signals=movie,series,year]"
                ]},
            }],
            allowed_mutations=["provider_patch"],
            provider_context={"registered_patch_sources":{patch_path:patch}},
        )
        mutation = _deterministic_class_text_boundary_mutation(
            request,
            {"allow_mutations":True,"allowed_scopes":["provider_patch"]},
        )
        self.assertIsNotNone(mutation)
        self.assertIn("function classText", mutation["diff"])
        self.assertIn("(?![-_])", mutation["diff"])

    def test_minified_single_line_runtime_extracts_named_helpers_individually(self):
        from niakvio_brain_llm.planner import _deterministic_complete_line_function_units

        source = r'''function attr(tag,key){return key} function classText(html,cls){return cls} function classBlocks(html,cls){var re=/[{}]/g,starts=[],m;while((m=re.exec(html||""))!==null)starts.push({at:m.index,tag:m[0]});var out=[];for(var i=0;i<starts.length;i++){var end=i+1<starts.length?starts[i+1].at:Math.min(String(html||"").length,starts[i].at+12000);out.push({html:String(html||"").slice(starts[i].at,end),tag:starts[i].tag})}return out} function scoreTitle(want,label){return want===label?1:0}'''
        units = _deterministic_complete_line_function_units(source)
        by_name = {
            row["source"].split("(", 1)[0].strip(): row
            for row in units
        }
        self.assertIn("function classBlocks", by_name)
        unit = by_name["function classBlocks"]
        self.assertLess(len(unit["source"]), 1800)
        self.assertIn("starts[i+1].at", unit["source"])
        self.assertIn("/[{}]/g", unit["source"])
        self.assertNotIn("function scoreTitle", unit["source"])
        self.assertEqual(
            source[unit["offset"]:unit["end_offset"]],
            unit["source"],
        )

    def test_structural_focus_unit_id_resolves_to_same_dom_helper(self):
        source = (
            "function classBlocks(html,cls){return html.indexOf(cls)>=0?[html]:[]} "
            "function classText(html,cls){return classBlocks(html,cls).join(' ')} "
            "async function detail(q){var cards=classBlocks(q.html,'movie-card');"
            "return cards.find(x=>classText(x,'movie-card-title'))||null} "
            "async function resolve(args){return detail({html:String(args&&args[0]||'')})}"
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            observations=[{
                "source":"targeted-regression-current",
                "value":{"structureHints":[
                    "movie:classes=movie-card,movie-card-format,movie-card-content,movie-card-title"
                ]},
            }],
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename":"providers/demo.js",
                "runtimeMutationSource":source,
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer":"provider","confidence":0.96,"strategy_prior":"route"},
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if "function classBlocks(" in str(row.get("source") or "")
        )
        mutation = _compact_edit_to_mutation(
            request,
            {
                "scope":"provider_bloc",
                "family":"exact_class_token_boundary",
                "unit_id":unit["id"],
                "replace":"return html===cls?[html]:[];",
            },
        )
        self.assertIsNotNone(mutation)
        class_blocks = "function classBlocks(html,cls){return html.indexOf(cls)>=0?[html]:[]}"
        resolve = "async function resolve(args){return detail({html:String(args&&args[0]||'')})}"
        self.assertIn(mutation["find"], class_blocks)
        self.assertNotIn(mutation["find"], resolve)
        self.assertNotEqual(mutation["find"], mutation["replace"])

    def test_accepts_bounded_provider_mutation(self):
        response = json.dumps({
            "provider_id": "demo",
            "diagnosis": "terminal extractor changed",
            "strategy": "repair_terminal_extractor",
            "confidence": 0.8,
            "target_layer": "provider",
            "evidence": ["player reached"],
            "mutations": [{
                "scope": "provider_js",
                "operation": "unified_diff",
                "path": "engine_v2/providers/demo.mjs",
                "diff": "--- a/engine_v2/providers/demo.mjs\n+++ b/engine_v2/providers/demo.mjs\n@@\n-old\n+new"
            }],
            "experiment": {"route_policy":"owned_plus_peer","recipe_policy":"current_plus_provider","role_order":["player","source","api"],"terminal_only":True,"response_salvage":True,"max_depth":5,"max_pages":20,"max_embeds":24,"max_recipe_passes":4},
            "tests": ["known positive movie"],
            "abstain": False,
            "abstain_reason": ""
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(
                provider_id="demo",
                failure_class="unknown_provider_gap",
                status="CHAIN REACHED",
                provider_context={"authored_module": "export default {}"},
            )
        )
        self.assertEqual(proposal.strategy, "repair_terminal_extractor")
        self.assertEqual(proposal.target_layer, "provider")
        self.assertEqual(proposal.experiment["route_policy"],"owned_plus_peer")
        self.assertTrue(proposal.experiment["terminal_only"])

    def test_rejects_forbidden_scope(self):
        response = json.dumps({
            "provider_id": "demo",
            "diagnosis": "guess",
            "strategy": "rewrite_core",
            "confidence": 0.9,
            "target_layer": "provider",
            "mutations": [{"scope": "core", "operation": "rewrite"}],
            "tests": ["retest"],
            "abstain": False,
            "abstain_reason": ""
        })
        with self.assertRaises(ValueError):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(provider_id="demo", failure_class="unknown")
            )

    def test_non_provider_layer_is_bounded_abstention(self):
        response = json.dumps({
            "provider_id": "demo",
            "diagnosis": "transport environment differs",
            "strategy": "compare_browser_native_residential_profiles_without_provider_mutation",
            "confidence": 0.9,
            "target_layer": "harness",
            "evidence": ["browser/native differ"],
            "mutations": [],
            "tests": ["native transport replay"],
            "abstain": True,
            "abstain_reason": "provider mutation is not justified"
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(provider_id="demo", failure_class="transport_environment_gap")
        )
        self.assertTrue(proposal.abstain)
        self.assertEqual(proposal.target_layer, "harness")

    def test_compact_force_wire_synthesizes_full_validated_proposal(self):
        response = json.dumps({
            "edit": {
                "scope": "provider_data",
                "operation": "set",
                "path": "notes",
                "value": "current terminal extractor repair",
            },
            "abstain_reason": "",
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(
                provider_id="demo",
                failure_class="chain_terminal_gap",
                status="CHAIN REACHED",
                provider_context={"override": {"notes": "old"}},
            ),
            compact_force=True,
        )
        self.assertEqual(proposal.provider_id, "demo")
        self.assertEqual(proposal.target_layer, "provider")
        self.assertEqual(proposal.strategy, "terminal_media_extractor_with_playback_validation")
        self.assertEqual(len(proposal.mutations), 1)
        self.assertFalse(proposal.abstain)
        self.assertTrue(proposal.tests)

    def test_compact_force_file_edit_compiles_to_validated_unified_diff(self):
        source = "def resolver():\n    return 'old'\n"
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": "    return 'old'",
                "replace": "    return 'new'",
            },
            "abstain_reason": "",
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(
                provider_id="demo",
                failure_class="chain_terminal_gap",
                status="CHAIN REACHED",
                provider_context={
                    "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                    "registered_patch_sources": {
                        "scripts/provider_patches/demo_runtime_v1.py": source,
                    },
                },
            ),
            compact_force=True,
        )
        mutation = proposal.mutations[0]
        self.assertEqual(mutation["scope"], "provider_patch")
        self.assertEqual(mutation["operation"], "unified_diff")
        self.assertIn("--- scripts/provider_patches/demo_runtime_v1.py", mutation["diff"])
        self.assertIn("-    return 'old'", mutation["diff"])
        self.assertIn("+    return 'new'", mutation["diff"])

    def test_compact_force_window_resolves_global_non_unique_anchor(self):
        filler = "/*" + ("x" * 5000) + "*/\n"
        source = (
            "function first(){return null;}\n"
            + filler
            + "function confirmTarget(){return null;}\n"
            + filler
        )
        response = json.dumps({
            "edit": {
                "scope": "provider_js",
                "path": "engine_v2/providers/demo.mjs",
                "window_id": "w1",
                "find": "return null;",
                "replace": "return media;",
            },
            "abstain_reason": "",
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(
                provider_id="demo",
                failure_class="chain_terminal_gap",
                status="CHAIN REACHED",
                provider_context={"authored_module": source},
                allowed_mutations=["provider_js"],
            ),
            compact_force=True,
        )
        mutation = proposal.mutations[0]
        self.assertEqual(mutation["scope"], "provider_js")
        self.assertIn("function confirmTarget(){return media;}", mutation["diff"])
        self.assertNotIn("-function first(){return null;}", mutation["diff"])

    def test_structured_anchor_relocates_exact_find_from_wrong_window(self):
        source = (
            "function confirmTarget(){return null;}\n"
            + "/*" + ("x" * 14000) + "*/\n"
            + "function terminalTarget(){const media='ok';return media;}\n"
        )
        find = "return media;"
        windows = _force_source_windows(source, "chain_terminal_gap")
        self.assertGreaterEqual(len(windows), 2)
        wrong = next(
            row for row in windows
            if find not in str(row.get("source") or "")
        )
        resolved_find, resolved_replace = _resolve_structured_anchor(
            source,
            "chain_terminal_gap",
            str(wrong["id"]),
            find,
            "return resolvedMedia;",
            max_find=320,
            max_replace=1200,
        )
        self.assertIn("return media;", resolved_find)
        self.assertIn("return resolvedMedia;", resolved_replace)

    def test_compact_force_window_focus_resolves_repeated_local_find(self):
        source = (
            "function first(){return null;}\n"
            "function helper(){return null;}\n"
            "function confirmTarget(){return null;}\n"
        )
        response = json.dumps({
            "edit": {
                "scope": "provider_js",
                "path": "engine_v2/providers/demo.mjs",
                "window_id": "w1",
                "find": "return null;",
                "replace": "return media;",
            },
            "abstain_reason": "",
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(
                provider_id="demo",
                failure_class="chain_terminal_gap",
                status="CHAIN REACHED",
                provider_context={"authored_module": source},
                allowed_mutations=["provider_js"],
            ),
            compact_force=True,
        )
        mutation = proposal.mutations[0]
        self.assertIn("function confirmTarget(){return media;}", mutation["diff"])
        self.assertNotIn("-function first(){return null;}", mutation["diff"])
        self.assertNotIn("-function helper(){return null;}", mutation["diff"])

    def test_compact_force_rejects_partial_function_copy_before_minimization(self):
        source = (
            "function resolve(url){const score=55;if(score<55)return null;return url;}\n"
        )
        response = json.dumps({
            "edit": {
                "scope": "provider_js",
                "path": "engine_v2/providers/demo.mjs",
                "window_id": "w1",
                "find": "function resolve(url){const score=55;if(score<55",
                "replace": "function resolve(url){const score=55;if(score<60",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "structurally incomplete"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="route_proven_gap",
                    status="ROUTE PROVEN",
                    provider_context={"authored_module": source},
                    allowed_mutations=["provider_js"],
                ),
                compact_force=True,
            )

    def test_compact_force_function_unit_converts_literal_braces_end_to_end(self):
        for literal in (r'/\{status:/', '"{"', '1/*{*/', '1//{\n'):
            with self.subTest(literal=literal):
                source = 'function eligible(url){const marker=' + literal + ';return Boolean(url);}'
                request = RepairRequest(
                    provider_id="demo", failure_class="route_proven_gap", status="ROUTE PROVEN",
                    allowed_mutations=["provider_bloc"],
                    provider_context={"runtimeMutationSource": source,
                                      "runtimeMutationFilename": "providers/demo.js"},
                )
                payload = build_force_prompt_payload(request)
                unit = next(row for row in payload["new_bloc_target"]["editable_units"]
                            if row.get("kind") == "function_unit")
                replacement = 'const marker=' + literal + ';return Boolean(url)&&url.length>1;'
                mutation = _compact_edit_to_mutation(request, {
                    "scope": "provider_bloc", "family": "route_admission",
                    "unit_id": unit["id"], "replace": replacement,
                })
                updated = source.replace(mutation["find"], mutation["replace"], 1)
                self.assertIn('function eligible(url){', updated)
                self.assertIn('url.length>1', updated)
                self.assertIn(literal, updated)

    def test_compact_force_rejects_partial_anchor_with_balanced_literal_brace(self):
        from niakvio_brain_llm.planner import _reject_partial_function_anchor
        partial = 'function eligible(url){const marker="}";return url;'
        self.assertEqual(partial.count('{'), partial.count('}'))
        with self.assertRaisesRegex(ValueError, "structurally incomplete"):
            _reject_partial_function_anchor(partial, partial + '}')

    def test_compact_force_file_edit_rejects_non_unique_find(self):
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": "return None",
                "replace": "return []",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "exactly once"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="chain_terminal_gap",
                    status="CHAIN REACHED",
                    provider_context={
                        "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                        "registered_patch_sources": {
                            "scripts/provider_patches/demo_runtime_v1.py": "def a():\n    return None\ndef b():\n    return None\n",
                        },
                    },
                ),
                compact_force=True,
            )

    def test_compact_force_file_edit_rejects_truncated_source_fragment(self):
        source = (
            'function A(v){return v;}\n'
            'function H(v){return v;}\n'
            'async function T(v){return fetch(v,{redirect:"follow"});}\n'
        )
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": source.strip(),
                "replace": 'ollow"});',
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "truncated|helper function"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="provider_transport_gap",
                    status="NO PROOF",
                    provider_context={
                        "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                        "registered_patch_sources": {
                            "scripts/provider_patches/demo_runtime_v1.py": source,
                        },
                    },
                    allowed_mutations=["provider_patch"],
                ),
                compact_force=True,
            )

    def test_compact_force_provider_bloc_rejects_partial_function_anchor(self):
        source = "function resolve(url) { const x = normalize(url); return x; }\n"
        response = json.dumps({
            "edit": {
                "scope": "provider_bloc",
                "family": "terminal_resolution",
                "find": "function resolve(url) { const x = normalize(url);",
                "replace": "function resolve(url) { return normalize(url); }",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "syntax validation|structurally incomplete|removes live binding"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="chain_terminal_gap",
                    status="CHAIN REACHED",
                    provider_context={
                        "runtimeMutationFilename": "providers/demo.js",
                        "runtimeMutationSource": source,
                    },
                    allowed_mutations=["provider_bloc"],
                ),
                compact_force=True,
            )

    def test_compact_force_provider_bloc_allows_novel_helper(self):
        source = "var seed=1;\n"
        response = json.dumps({
            "edit": {
                "scope": "provider_bloc",
                "family": "novel_terminal_helper",
                "find": "var seed=1;",
                "replace": "function freshHelper(){return 2;}\nvar seed=freshHelper();",
            },
            "abstain_reason": "",
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(
                provider_id="demo",
                failure_class="chain_terminal_gap",
                status="CHAIN REACHED",
                provider_context={
                    "runtimeMutationFilename": "providers/demo.js",
                    "runtimeMutationSource": source,
                },
                allowed_mutations=["provider_bloc"],
            ),
            compact_force=True,
        )
        self.assertFalse(proposal.abstain)
        self.assertEqual(proposal.mutations[0]["scope"], "provider_bloc")
        self.assertIn("function freshHelper()", proposal.mutations[0]["replace"])

    def test_compact_force_provider_bloc_rejects_helper_collision(self):
        source = "function existing(){return 1;}\nvar seed=1;\n"
        response = json.dumps({
            "edit": {
                "scope": "provider_bloc",
                "family": "novel_terminal_helper",
                "find": "var seed=1;",
                "replace": "function existing(){return 2;}\nvar seed=existing();",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "helper name collides"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="chain_terminal_gap",
                    status="CHAIN REACHED",
                    provider_context={
                        "runtimeMutationFilename": "providers/demo.js",
                        "runtimeMutationSource": source,
                    },
                    allowed_mutations=["provider_bloc"],
                ),
                compact_force=True,
            )

    def test_compact_force_rejects_neighbor_helper_absorption(self):
        source = (
            'async function T(url){return fetch(url);}\n'
            'function Q(a){return a;}\n'
        )
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": "async function T(url){return fetch(url);}",
                "replace": "async async function T(url){return fetch(url);}function Q(a){return a;}",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "neighboring helper|duplicated|structurally incomplete|syntax validation"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="provider_transport_gap",
                    status="NO PROOF",
                    provider_context={
                        "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                        "registered_patch_sources": {
                            "scripts/provider_patches/demo_runtime_v1.py": (
                                "WRAPPER = r'''\\n"
                                + source
                                + "'''\\n"
                            ),
                        },
                    },
                    allowed_mutations=["provider_patch"],
                ),
                compact_force=True,
            )

    def test_compact_force_rejects_boolean_neutral_noop(self):
        source = (
            "WRAPPER = r'''\n"
            "function detail(m){if(!m||m.score<55)return null;return m;}\n"
            "'''\n"
        )
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": "function detail(m){if(!m||m.score<55)return null;return m;}",
                "replace": "function detail(m){if(!m||m.score<55 || 0)return null;return m;}",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "no-op|boolean-neutral"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="chain_terminal_gap",
                    status="CHAIN REACHED",
                    provider_context={
                        "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                        "registered_patch_sources": {
                            "scripts/provider_patches/demo_runtime_v1.py": source,
                        },
                    },
                    allowed_mutations=["provider_patch"],
                ),
                compact_force=True,
            )

    def test_compact_force_file_edit_preserves_single_helper_signature(self):
        source = (
            "WRAPPER = r\'\'\'\n"
            "function T(v){return fetch(v);}\n"
            "\'\'\'\n"
        )
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": "function T(v){return fetch(v);}",
                "replace": "function T(v){return fetch(v,{redirect:'follow'});}",
            },
            "abstain_reason": "",
        })
        proposal = BrainPlanner(StaticBackend(response)).plan(
            RepairRequest(
                provider_id="demo",
                failure_class="provider_transport_gap",
                status="NO PROOF",
                provider_context={
                    "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                    "registered_patch_sources": {
                        "scripts/provider_patches/demo_runtime_v1.py": source,
                    },
                },
                allowed_mutations=["provider_patch"],
            ),
            compact_force=True,
        )
        self.assertEqual(proposal.mutations[0]["scope"], "provider_patch")

    def test_compact_force_file_edit_rejects_boolean_identity_noop(self):
        source = "function detail(best,score,min){if(!best||score<min)return null;return best;}\n"
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": "if(!best||score<min)return null;",
                "replace": "if(!best||score<min || 0)return null;",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "no-op"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="chain_terminal_gap",
                    status="CHAIN REACHED",
                    provider_context={
                        "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                        "registered_patch_sources": {
                            "scripts/provider_patches/demo_runtime_v1.py": source,
                        },
                    },
                    allowed_mutations=["provider_patch"],
                ),
                compact_force=True,
            )

    def test_compact_force_provider_bloc_rejects_boolean_identity_noop(self):
        source = "function ok(v){return v&&true;}\n"
        response = json.dumps({
            "edit": {
                "scope": "provider_bloc",
                "family": "terminal_boolean_guard",
                "find": "return v;",
                "replace": "return v&&true;",
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "no-op"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="chain_terminal_gap",
                    status="CHAIN REACHED",
                    provider_context={
                        "runtimeMutationFilename": "providers/demo.js",
                        "runtimeMutationSource": "function ok(v){return v;}\n",
                    },
                    allowed_mutations=["provider_bloc"],
                ),
                compact_force=True,
            )

    def test_compact_force_file_edit_rejects_oversized_replace(self):
        response = json.dumps({
            "edit": {
                "scope": "provider_patch",
                "path": "scripts/provider_patches/demo_runtime_v1.py",
                "find": "return 'old'",
                "replace": "x" * 641,
            },
            "abstain_reason": "",
        })
        with self.assertRaisesRegex(ValueError, "oversized"):
            BrainPlanner(StaticBackend(response)).plan(
                RepairRequest(
                    provider_id="demo",
                    failure_class="chain_terminal_gap",
                    status="CHAIN REACHED",
                    provider_context={
                        "registered_patch_scripts": ["scripts/provider_patches/demo_runtime_v1.py"],
                        "registered_patch_sources": {
                            "scripts/provider_patches/demo_runtime_v1.py": "def a():\n    return 'old'\n",
                        },
                    },
                ),
                compact_force=True,
            )

    def test_compact_force_function_unit_allows_bounded_large_replacement(self):
        path = "scripts/provider_patches/demo_runtime_v1.py"
        source = 'WRAPPER = """function a(page){var href="/confirm/"+page.id;return href;}"""\n'
        request = RepairRequest(
            provider_id="demo",
            failure_class="chain_terminal_gap",
            status="CHAIN REACHED",
            provider_context={"registered_patch_sources": {path: source}},
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "chain_terminal_extractor_v1"},
            {"allow_mutations": True, "allowed_scopes": ["provider_patch"]},
        )
        unit = next(
            row for row in payload["mutation_target"]["editable_units"]
            if row.get("kind") == "function_unit"
        )
        replacement = (
            'function a(page){/*' + ("x" * 700)
            + '*/var href="/confirm/"+page.id;return href;}'
        )
        self.assertGreater(len(replacement), 640)
        mutation = _compact_edit_to_mutation(
            request,
            {"scope": "provider_patch", "path": path, "unit_id": unit["id"], "replace": replacement},
        )
        self.assertEqual(mutation["scope"], "provider_patch")
        self.assertIn("unified_diff", mutation["operation"])

    def test_compact_force_provider_patch_preserves_function_envelope_for_body_only_rewrite(self):
        path = "scripts/provider_patches/demo_runtime_v1.py"
        old_body = "var x=page.url;" + ("x=x;" * 90) + "return x;"
        source = 'WRAPPER = """function resolve(page){' + old_body + '}"""\n'
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            provider_context={"registered_patch_sources": {path: source}},
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "route"},
            {"allow_mutations": True, "allowed_scopes": ["provider_patch"]},
        )
        unit = next(
            row for row in payload["mutation_target"]["editable_units"]
            if row.get("kind") == "function_unit" and "function resolve(" in row.get("source", "")
        )
        self.assertGreater(len(unit["source"]), 320)
        mutation = _compact_edit_to_mutation(
            request,
            {
                "scope": "provider_patch",
                "path": path,
                "unit_id": unit["id"],
                "replace": "var rows=page.rows||[];return rows.length?rows[0]:page.url;",
            },
        )
        self.assertEqual(mutation["scope"], "provider_patch")
        self.assertIn("function resolve(page)", mutation["diff"])
        self.assertNotIn('WRAPPER = """var rows=', mutation["diff"])

    def test_provider_bloc_validation_uses_preferred_runtime_source(self):
        generic = "function _routeKind(route){return 'ignore';}"
        dedicated = "async function detail(page){return page.cards&&page.cards[0]||null;}"
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename": "providers/demo.js",
                "runtimeMutationSource": generic,
                "preferredRuntimeMutationBlockId": "PROVIDER.DEMO.RUNTIME.V1",
                "preferredRuntimeMutationSource": dedicated,
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "route"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if row.get("kind") == "function_unit" and "function detail(" in row.get("source", "")
        )
        mutation = _compact_edit_to_mutation(
            request,
            {
                "scope": "provider_bloc",
                "family": "search_result_selection",
                "unit_id": unit["id"],
                "replace": "const cards=page.cards||[];return cards.find(Boolean)||null;",
            },
        )
        self.assertIn("page.cards", mutation["find"])
        self.assertIn("cards.find(Boolean)", mutation["replace"])
        self.assertNotIn("_routeKind", mutation["find"])
        self.assertNotIn("return 'ignore'", mutation["find"])

    def test_compact_force_provider_bloc_allows_bounded_full_function_invention(self):
        source = "function resolve(page){return page.url;}"
        request = RepairRequest(
            provider_id="demo",
            failure_class="chain_terminal_gap",
            status="CHAIN REACHED",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "runtimeMutationFilename": "providers/demo.js",
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "chain_terminal_extractor_v1"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if row.get("kind") == "function_unit"
        )
        replacement = "function resolve(page){/*" + ("x" * 1250) + "*/return page.url;}"
        self.assertGreater(len(replacement), 1200)
        self.assertLessEqual(len(replacement), 1800)
        mutation = _compact_edit_to_mutation(
            request,
            {
                "scope": "provider_bloc",
                "family": "terminal_resolution",
                "unit_id": unit["id"],
                "replace": replacement,
            },
        )
        self.assertEqual(mutation["scope"], "provider_bloc")
        self.assertEqual(mutation["operation"], "upsert")
        self.assertIn("function resolve(page)", mutation["replace"])

    def test_compact_force_provider_bloc_preserves_selected_function_envelope_for_body_only_rewrite(self):
        source = "async function resolve(page){return page.url;}"
        request = RepairRequest(
            provider_id="demo",
            failure_class="chain_terminal_gap",
            status="CHAIN REACHED",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "runtimeMutationFilename": "providers/demo.js",
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "chain_terminal_extractor_v1"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if row.get("kind") == "function_unit"
        )
        mutation = _compact_edit_to_mutation(
            request,
            {
                "scope": "provider_bloc",
                "family": "terminal_resolution",
                "unit_id": unit["id"],
                "replace": "const finalUrl=page.finalUrl||page.url;return finalUrl;",
            },
        )
        updated = source.replace(mutation["find"], mutation["replace"], 1)
        self.assertNotEqual(updated, source)
        self.assertTrue(updated.startswith("async function resolve(page){"))
        self.assertIn("const finalUrl=page.finalUrl||page.url;return finalUrl;", updated)
        self.assertTrue(updated.rstrip().endswith("}"))

    def test_compact_force_provider_bloc_rejects_network_return_collapse(self):
        source = (
            "async function request(url, options){"
            "const response=await fetch(url,options||{});"
            "if(!response.ok)throw new Error('http');"
            "return response;}"
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="provider_transport_gap",
            status="NO PROOF",
            allowed_mutations=["provider_bloc"],
            provider_context={"runtimeMutationSource": source, "runtimeMutationFilename": "providers/demo.js"},
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "transport"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if row.get("kind") == "function_unit" and "function request(" in row.get("source", "")
        )
        with self.assertRaisesRegex(ValueError, "discard request return semantics"):
            _compact_edit_to_mutation(
                request,
                {
                    "scope": "provider_bloc",
                    "family": "transport_response",
                    "unit_id": unit["id"],
                    "replace": "if(row.referer&&!headers.Referer)headers.Referer=recipe.referer;",
                },
            )

    def test_compact_force_provider_patch_rejects_async_signature_drift(self):
        source = (
            "function req(a){return {tmdbId:String(a&&a[0]||'')}} "
            "async function resolve(a){var q=req(a);return q.tmdbId?[]:[];}"
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            allowed_mutations=["provider_patch"],
            provider_context={
                "registered_patch_sources": {
                    "scripts/provider_patches/demo_runtime_v1.py": source,
                },
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "route"},
            {"allow_mutations": True, "allowed_scopes": ["provider_patch"]},
        )
        unit = next(
            row for row in payload["mutation_target"]["editable_units"]
            if row.get("kind") == "function_unit" and "function req(" in row.get("source", "")
        )
        with self.assertRaisesRegex(ValueError, "declaration/signature changed"):
            _compact_edit_to_mutation(
                request,
                {
                    "scope": "provider_patch",
                    "path": "scripts/provider_patches/demo_runtime_v1.py",
                    "unit_id": unit["id"],
                    "replace": "async function req(a){return {tmdbId:String(a&&a[0]||'')}}",
                },
            )

    def test_compact_force_provider_bloc_rejects_explicit_sibling_helper_wrapper(self):
        source = (
            "function _routeKind(route){return route&&route.kind||'detail';} "
            "function _extractUrls(text){const out=[text];return out.filter(Boolean);}"
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            status="ROUTE PROVEN",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "runtimeMutationFilename": "providers/demo.js",
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "route"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if row.get("kind") == "function_unit" and "_routeKind" in row.get("source", "")
        )
        with self.assertRaisesRegex(ValueError, "declaration/signature changed"):
            _compact_edit_to_mutation(
                request,
                {
                    "scope": "provider_bloc",
                    "family": "route_proven_gap",
                    "unit_id": unit["id"],
                    "replace": "function _extractUrls(text){const out=[text,text];return out.filter(Boolean);}",
                },
            )

    def test_compact_force_provider_bloc_rejects_raw_sibling_helper_body_transplant(self):
        source = (
            "function aliases(meta){var md=meta&&meta.raw;if(!md)return[];"
            "var out=[md.name,md.title,md.original_name,md.original_title];"
            "return out.filter(Boolean).slice(0,7)} "
            "function episodeCandidates(q,meta){var out=[q.episode],offset=0,ok=true;"
            "for(var sn=1;sn<q.season;sn++){var count=Number(meta&&meta.seasonCounts&&meta.seasonCounts[sn]);"
            "if(!count){ok=false;break}offset+=count}"
            "if(ok&&offset+q.episode!==q.episode)out.push(offset+q.episode);return out}"
        )
        request = RepairRequest(
            provider_id="sekai",
            failure_class="route_proven_gap",
            status="REGRESSION PROVIDER",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "runtimeMutationFilename": "providers/sekai.js",
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "route"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if "episodeCandidates" in str(row.get("source") or "")
        )
        alias_body = (
            "var md=meta&&meta.raw;if(!md)return[];"
            "var out=[md.name,md.title,md.original_name,md.original_title];"
            "return out.filter(Boolean).slice(0,7)"
        )
        with self.assertRaisesRegex(ValueError, "different current helper body"):
            _compact_edit_to_mutation(
                request,
                {
                    "scope": "provider_bloc",
                    "family": "slug_saga_inline_media",
                    "unit_id": unit["id"],
                    "replace": alias_body,
                },
            )

    def test_compact_force_provider_bloc_allows_long_exact_function_anchor(self):
        old_body = "a" * 900
        new_body = "b" * 900
        source = 'function resolve(page){const marker="' + old_body + '";return page.url;}'
        replacement = 'function resolve(page){const marker="' + new_body + '";return page.finalUrl||page.url;}'
        self.assertGreater(len(source), 320)
        self.assertLessEqual(len(source), 1800)
        request = RepairRequest(
            provider_id="demo",
            failure_class="chain_terminal_gap",
            status="CHAIN REACHED",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationSource": source,
                "runtimeMutationFilename": "providers/demo.js",
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96, "strategy_prior": "chain_terminal_extractor_v1"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        unit = next(
            row for row in payload["new_bloc_target"]["editable_units"]
            if row.get("kind") == "function_unit"
        )
        mutation = _compact_edit_to_mutation(
            request,
            {
                "scope": "provider_bloc",
                "family": "terminal_resolution",
                "unit_id": unit["id"],
                "replace": replacement,
            },
        )
        self.assertEqual(mutation["scope"], "provider_bloc")
        self.assertGreater(len(mutation["find"]), 320)
        self.assertLessEqual(len(mutation["find"]), 1800)
        self.assertLessEqual(len(mutation["replace"]), 1800)

    def test_private_chat_document_reaches_planner_prompt(self):
        planner = BrainPlanner(
            StaticBackend("{}"),
            documents=DocumentStore([{
                "kind": "document",
                "document_id": "private-1",
                "source": "niakvio-private-chat",
                "private_memory": True,
                "proof_authority": False,
                "path": "conversations/c1/index.json",
                "heading": "architecture",
                "role": "private_chat_signal",
                "authority": 55,
                "text": "Movix api discovery gap current route and provider repair strategy",
            }]),
        )
        _, documents, _, _, user = planner._prepare(
            RepairRequest(
                provider_id="movix",
                failure_class="api_discovery_gap",
                status="CHAIN REACHED",
            )
        )
        self.assertTrue(documents)
        self.assertEqual(documents[0]["source"], "niakvio-private-chat")
        self.assertIn("niakvio-private-chat", user)
        self.assertIn("Movix api discovery gap", user)

    def test_raw_proposal_skips_production_post_validation(self):
        response = json.dumps({
            "provider_id": "wrong-id",
            "diagnosis": "raw benchmark answer",
            "strategy": "wrong_strategy",
            "confidence": 0.5,
            "target_layer": "core",
            "evidence": [],
            "mutations": [],
            "tests": [],
            "abstain": False,
            "abstain_reason": ""
        })
        proposal = BrainPlanner(StaticBackend(response)).propose_raw(
            RepairRequest(provider_id="demo", failure_class="api_discovery_gap")
        )
        self.assertEqual(proposal.provider_id, "wrong-id")
        self.assertEqual(proposal.strategy, "wrong_strategy")

class PlannerGuardTests(unittest.TestCase):
    def test_force_rejects_removed_live_binding_and_pure_traversal_deletion(self):
        source = "function scan(text){const out=[];const normalized=_embeddedText(text);if(normalized)out.push(normalized);return out;}"
        request = RepairRequest(
            provider_id="demo",
            failure_class="route_proven_gap",
            provider_context={"runtimeMutationSource": source},
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer":"provider","confidence":0.96,"strategy_prior":"search_detail_player_terminal_traversal"},
            {"allow_mutations":True,"allowed_scopes":["provider_bloc"]},
        )
        units = payload["new_bloc_target"]["editable_units"]
        target = next(row for row in units if "normalized=_embeddedText" in row["source"] and "const out" in row["source"])
        with self.assertRaisesRegex(ValueError, "removes live binding|pure deletion|helper function declaration"):
            _compact_edit_to_mutation(
                request,
                {"scope":"provider_bloc","family":"url_extractor","unit_id":target["id"],"replace":"const out=[];"},
            )



    def test_media_extraction_gap_prioritizes_terminal_extractor_units(self):
        source = (
            "async function searchCatalog(q){return fetch('/search/'+q);}\n"
            + "/*" + ("x" * 7000) + "*/\n"
            + "async function extractPlayers(html){const out=[];"
              "const m=/https?:\\/\\/[^\\\"']+\\.(?:m3u8|mp4)/gi;"
              "let x;while((x=m.exec(html))!==null)out.push(x[0]);return out;}\n"
            + "async function resolvePlayer(url){return extractPlayers(await (await fetch(url)).text());}\n"
        )
        windows = _force_source_windows(source, "media_extraction_gap")
        self.assertTrue(windows)
        self.assertEqual(windows[0]["reason"], "extract")
        self.assertIn("extractPlayers", windows[0]["source"])
        self.assertNotIn("searchCatalog", windows[0]["source"])

        request = RepairRequest(
            provider_id="demo",
            failure_class="media_extraction_gap",
            status="NO PROOF",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "runtimeMutationFilename": "providers/demo.js",
                "runtimeMutationSource": source,
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.96,
             "strategy_prior": "proven_request_program_and_terminal_extraction"},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        units = payload["new_bloc_target"]["editable_units"]
        self.assertTrue(any(
            row.get("kind") == "function_unit"
            and "extractPlayers" in str(row.get("source") or "")
            for row in units
        ))


    def test_force_block_unit_materializes_exact_current_conditional(self):
        source = (
            "async function crawlDirectMedia(query){\n"
            + "".join(f"const observed{i}=query;\n" for i in range(125))
            + "if (query && String(query).includes(')')) {\n"
            + "const mediaSources = oldExtractor(query);\n"
            + "return mediaSources.slice(0, 1);\n"
            + "}\nreturn [];\n}\n"
        )
        request = RepairRequest(
            provider_id="demo",
            failure_class="media_extraction_gap",
            allowed_mutations=["provider_bloc"],
            provider_context={
                "preferredRuntimeMutationSource": source,
                "runtimeMutationSource": source,
            },
        )
        payload = build_force_prompt_payload(
            request,
            {"target_layer": "provider", "confidence": 0.95},
            {"allow_mutations": True, "allowed_scopes": ["provider_bloc"]},
        )
        candidates = [
            unit for unit in payload["new_bloc_target"]["editable_units"]
            if unit.get("kind") == "block_unit"
        ]
        self.assertTrue(candidates, "missing exact if block unit")
        unit = candidates[0]
        edit = {
            "scope": "provider_bloc",
            "family": "media_source_chain",
            "unit_id": unit["id"],
            "replace": (
                "const mediaSources = extractPlayers(query);\n"
                "return mediaSources.filter(Boolean);"
            ),
        }
        mutation = _compact_edit_to_mutation(request, edit)
        self.assertEqual(mutation["scope"], "provider_bloc")
        self.assertEqual(mutation["find"], unit["source"])
        self.assertTrue(mutation["replace"].startswith(
            "if (query && String(query).includes(')')) {"
        ))
        self.assertIn("mediaSources.filter(Boolean)", mutation["replace"])
        self.assertNotIn("oldExtractor", mutation["replace"])
        with self.assertRaises(ValueError):
            _compact_edit_to_mutation(
                request,
                {**edit, "replace": "return )"},
            )


    def test_block_unit_replayed_wrapper_is_normalized_not_nested(self):
        from niakvio_brain_llm.planner import _preserve_selected_block_envelope

        current = (
            'if (formRequest && requests < requestBudget) {'
            'const media = oldExtractor(query); return media;}'
        )
        replacement = (
            'const media = newExtractor(query); return media;'
        )
        candidate = _preserve_selected_block_envelope(current, replacement)
        self.assertEqual(candidate.count('if (formRequest'), 1)
        self.assertIn('newExtractor(query)', candidate)
        wrapped = _preserve_selected_block_envelope(
            current, 'if (formRequest && requests < requestBudget) {' + replacement + '}'
        )
        self.assertEqual(wrapped, candidate)
        # This exact no-op wrapper was emitted in live FORCE 44327993359.
        with self.assertRaisesRegex(ValueError, "repeats current body"):
            _preserve_selected_block_envelope(current, current)
        with self.assertRaisesRegex(ValueError, "condition changed"):
            _preserve_selected_block_envelope(
                current, 'if (formRequest || requests < requestBudget) {' + replacement + '}'
            )
        with self.assertRaisesRegex(ValueError, "repeats current body"):
            _preserve_selected_block_envelope(
                current, 'const media = oldExtractor(query); return media;'
            )


    def test_node_syntax_feedback_does_not_leak_source_and_classifies_illegal_continue(self):
        from niakvio_brain_llm.planner import _node_check_javascript
        import shutil
        if shutil.which("node") is None:
            self.skipTest("Node required for actual JS syntax verification")
        secret = "SENSITIVE_PROVIDER_OWNED_VALUE"
        invalid = (
            'function resolve(){const ' + secret + ' = true;'
            'if (' + secret + ') {continue;}return [];}\n'
        )
        with self.assertRaisesRegex(
            ValueError, "illegal_continue_outside_loop"
        ) as caught:
            _node_check_javascript(invalid)
        self.assertNotIn(secret, str(caught.exception))
        self.assertNotIn("/tmp/", str(caught.exception))
        with self.assertRaisesRegex(
            ValueError, "unexpected_token"
        ):
            _node_check_javascript("const x = ;")
        _node_check_javascript(
            "function legal(items){for(const item of items){if(item)continue;}return [];}"
        )



    def test_terminal_gap_rejects_presentation_only_reformat_but_keeps_causal_changes(self):
        from niakvio_brain_llm.planner import (
            _reject_causally_irrelevant_stream_metadata_edit,
        )

        current = (
            'ref){ps=ps.slice().sort(function(a,b){return rank(a)-rank(b)});'
            'var out=[],seen={};for(var i=0;i<ps.length&&i<8&&out.length<8;i++){'
            'try{var playerUrl=ps[i],player="Lecteur "+(i+1);'
            'try{player=new URL(playerUrl).hostname||player}catch(_e){}'
            'var rows=await crawl([playerUrl],ref,2);'
            'if(!Array.isArray(rows))continue;for(var j=0;j<rows.length;j++){'
            'var x=rows[j];if(!x||!x.url||seen[x.url])continue;seen[x.url]=1;'
            'x.name=x.name||"Demo";x.title=x.title||"Demo VF";'
            'x.language=x.language||"VF";x.provider=x.provider||"demo";'
            'x.player=x.player||player;x.sourceLabel=x.sourceLabel||player;'
            'x.sourceName=x.sourceName||("Demo · "+player);out.push(x)}}'
            'catch(_e){}}return out'
        )
        cosmetic = (
            " ref) { ps = ps.slice().sort(function (a, b) { return rank(a) - rank(b); });"
            " var out = [], seen = {}; for (var i = 0; i < ps.length && i < 8 && out.length < 8; i++) {"
            " try { var playerUrl = ps[i], player = 'Lecteur ' + (i + 1);"
            " try { player = new URL(playerUrl).hostname || player; } catch (_) {}"
            " var rows = await crawl([playerUrl], ref, 2);"
            " if (!Array.isArray(rows)) continue; for (var j = 0; j < rows.length; j++) {"
            " var x = rows[j]; if (!x || !x.url || seen[x.url]) continue; seen[x.url] = 1;"
            " x.name = x.name || 'Demo'; x.title = x.title || 'Demo VF';"
            " x.language = x.language || 'VF'; x.provider = x.provider || 'demo';"
            " x.player = x.player || player; x.sourceLabel = x.sourceLabel || player;"
            " x.sourceName = x.sourceName || ('Demo ' + player); out.push(x); } }"
            " catch (_) {} } return out; "
        )
        with self.assertRaisesRegex(ValueError, "causally irrelevant no-op"):
            _reject_causally_irrelevant_stream_metadata_edit(
                "chain_terminal_gap", current, cosmetic
            )

        # A different request/traversal operation must remain eligible.
        causal = cosmetic.replace(
            "await crawl([playerUrl], ref, 2)",
            "await crawl([playerUrl], ref, 3)",
            1,
        )
        _reject_causally_irrelevant_stream_metadata_edit(
            "chain_terminal_gap", current, causal
        )

        # Metadata may itself be the target of a different future failure class.
        _reject_causally_irrelevant_stream_metadata_edit(
            "language_metadata_gap", current, cosmetic
        )


if __name__ == "__main__":
    unittest.main()

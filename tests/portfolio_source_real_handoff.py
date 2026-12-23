#!/usr/bin/env python3
"""Real 52-provider independent source ledger -> external Brain planning context.

No current Android TV execution: only source diagnostics with historical
provenance and no bytes to promote, mutate, replay or certify.
"""
from __future__ import annotations
import json
import sys
from pathlib import Path
from niakvio_brain_llm.niakvio_adapter import (
    _provider_portfolio_authority_observation, request_from_checkout,
)
from niakvio_brain_llm.prompting import _portfolio_source_prompt_witness, build_prompt_payload

SOURCE_SHA = "b4cf10b7e9cb939a6a91a388e45ee55349947599"
SOURCE_RUN = "48190374911"

def main() -> None:
    if len(sys.argv)!=2:
        raise SystemExit("usage: portfolio_source_real_handoff.py <source-pinned-checkout>")
    root=Path(sys.argv[1]).resolve()
    src=root/"automation/brain-portfolio-authority-observations.json"
    d=json.loads(src.read_text(encoding="utf-8"))
    assert d["providerCount"]==52 and len(d["rows"])==52
    assert d["sourceNiakvioSha"]==SOURCE_SHA
    assert d["sourceRunId"]==SOURCE_RUN
    assert d["sourceCensusRunId"]=="48078572978"
    counts={}
    for row in d["rows"]:
        counts[row["state"]]=counts.get(row["state"],0)+1
        obs=_provider_portfolio_authority_observation(d,row["provider"])
        assert obs["sourceNiakvioSha"]==SOURCE_SHA
        assert obs["sourceRunId"]==SOURCE_RUN
        assert obs["state"]==row["state"]
        assert obs["provider"]==row["provider"]
        assert all(obs[key] is False for key in (
            "proofAuthority","publicationAuthority","providerMutationAuthority",
            "nativePlaybackAuthority","officialClientVerified",
        ))
        assert "http://" not in repr(obs) and "https://" not in repr(obs)
    assert counts=={"site_validated":28,"direct_unresolved":24},counts
    # Representative distinct archetypes: production catalogue still has
    # both entries enabled. The source website itself may still be unplayable.
    for provider,kind,action in [
        ("anidb","site_validated","independently_verify_player_extraction_and_native_media"),
        ("aniflix-uno","direct_unresolved","reconcile_domain_authority_or_network_environment"),
    ]:
        request=request_from_checkout(root,provider)
        evidence=[
            item["value"] for item in request.observations
            if isinstance(item,dict) and item.get("source")=="independent-portfolio-source-probe"
        ]
        assert len(evidence)==1,(provider,len(evidence))
        assert evidence[0]["provider"]==provider and evidence[0]["state"]==kind
        assert evidence[0]["sourceNiakvioSha"]==SOURCE_SHA
        witness=_portfolio_source_prompt_witness(request)
        assert witness["sourceAction"]==action
        assert witness["historicalOnly"] is True
        assert witness["mutationAuthority"] is False
        assert witness["nativePlaybackAuthority"] is False
        request.advisor_only=True
        payload=build_prompt_payload(request,[],mutation_policy={
            "allow_mutations":False,"allowed_scopes":[],
        })
        assert payload["portfolio_source_witness"]==witness
        assert payload["mutation_policy"]["allow_mutations"] is False
        assert "siteCandidateObserved" not in repr(payload["portfolio_source_witness"])
    print("FIELD_BRAIN_LLM_REAL_PORTFOLIO_SOURCE source_run=48190374911 "
          "total=52 reachable=28 unresolved=24 full_request_handoff=2 "
          "source_sha_pinned=true backend=none media_certified=0 "
          "provider_mutations=0 publication=false")

if __name__=="__main__":
    main()

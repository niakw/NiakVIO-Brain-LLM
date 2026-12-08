#!/usr/bin/env python3
"""Actual persisted source-pinned NiakVIO movie identity memory -> Brain route.

No native replay, mutation or media proof. This checks an historical Android
TV diagnostic which used to be lost before reaching the external Brain.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from niakvio_brain_llm.niakvio_adapter import request_from_checkout
from niakvio_brain_llm.routing import route_request

def main() -> None:
    if len(sys.argv)!=2:
        raise SystemExit("usage: test_real_movie_memory_handoff.py <source-pinned-niakvio-checkout>")
    root=Path(sys.argv[1]).resolve()
    source=root/"automation"/"brain-android-tv-emulator-history.json"
    ledger=json.loads(source.read_text(encoding="utf-8"))
    exact=[row for row in ledger.get("rows",[])
        if row.get("provider")=="purstream" and row.get("fixture")=="interstellar-2014"
        and row.get("nativeRunId")=="48172573874"]
    assert len(exact)==1, "original certified run provenance not unique"
    record=exact[0]
    assert record["readerEvidenceComplete"] is False
    assert record["nativeExtractionPositiveObserved"] is True
    assert any(t["nextEvidenceTool"]=="provider_owned_movie_title_and_runtime"
        and t["blockedStage"]=="stream_identity_unverified"
        and t["publicationAuthority"] is False
        for t in record.get("nativeProofDebtTasks",[]))
    request=request_from_checkout(root,"purstream")
    native=[o.get("value",{}) for o in request.observations
        if isinstance(o,dict) and o.get("source")=="official-android-tv-emulator"]
    source_scoped=[o for o in native
        if o.get("fixture")=="interstellar-2014" and o.get("sourceRunId")=="48172573874"]
    assert len(source_scoped)==1, "Brain adapter lost the exact source-pinned Purstream identity witness"
    witness=source_scoped[0]
    assert witness["nativeMovieTitleDebt"]["nextEvidenceTool"]=="provider_owned_movie_title_and_runtime"
    assert witness["providerArtifactSha256"]==record["providerArtifactSha256"]
    assert witness["nativeMovieTitleDebt"]["publicationAuthority"] is False
    assert witness["nativeMovieTitleDebt"]["providerMutationAuthority"] is False
    decision=route_request(request)
    assert decision.allowed_mutations==[] and decision.requires_llm is False,decision
    assert decision.strategy=="verify_provider_owned_movie_title_runtime_provenance",decision
    assert decision.mode=="probe" and decision.target_layer=="unknown",decision
    print("FIELD_BRAIN_LLM_REAL_MOVIE_PROOF_DEBT source_run=48172573874 source=exact_historical_niakvio_ledger provider=purstream loss_recovered=true strategy=movie_source_title_and_runtime mutation=false publication=false native_playback=false certified_repairs=0")


if __name__ == "__main__":
    main()

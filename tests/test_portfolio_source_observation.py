import unittest
"""Independent fleet source evidence stays source-pinned, private and nonpromoting."""
from niakvio_brain_llm.contracts import RepairRequest
from niakvio_brain_llm.niakvio_adapter import _provider_portfolio_authority_observation
from niakvio_brain_llm.prompting import _portfolio_source_prompt_witness, build_prompt_payload

def ledger(state="site_validated",provider="anidb"):
    row = {
        "provider":provider,"state":state,"sourceKind":"curated_direct",
        "candidateCount":2,"siteCandidateObserved":True,
        "officialClientVerified":False,"proofAuthority":False,
        "publicationAuthority":False,"providerMutationAuthority":False,
        "nativePlaybackAuthority":False,"rawAddressRetained":False,
        "rawUrl":"https://SECRET.invalid/?token=PRIVATE",
    }
    return {
        "schemaVersion":1,"authority":"independent-github-source-diagnostic-only",
        "sourceNiakvioSha":"a"*40,"sourceRunId":"48190374911",
        "sourceCensusRunId":"48078572978","providerCount":1,
        "proofAuthority":False,"publicationAuthority":False,
        "providerMutationAuthority":False,"nativePlaybackAuthority":False,
        "rows":[row],
    }

class PortfolioSourceObservationTests(unittest.TestCase):
    def test_portfolio_source_observation_per_provider_and_domain_family(self):
        for state,tool in (
            ("site_validated","independently_verify_player_extraction_and_native_media"),
            ("direct_unresolved","reconcile_domain_authority_or_network_environment"),
        ):
            data=ledger(state)
            value=_provider_portfolio_authority_observation(data,"anidb")
            assert value["state"]==state
            assert value["historicalOnly"] is True
            assert value["providerMutationAuthority"] is False
            assert "SECRET" not in repr(value)
            request=RepairRequest(
                provider_id="anidb",failure_class="media_extraction_gap",
                advisor_only=True,allowed_mutations=[],
                observations=[{"source":"independent-portfolio-source-probe","value":value}],
            )
            witness=_portfolio_source_prompt_witness(request)
            assert witness["sourceAction"]==tool
            assert witness["mutationAuthority"] is False
            assert "PRIVATE" not in repr(witness)
            payload=build_prompt_payload(request,[],mutation_policy={
                "allow_mutations":False,"allowed_scopes":[],
            })
            assert payload["portfolio_source_witness"]==witness
            assert payload["portfolio_source_witness"]["nativePlaybackAuthority"] is False

    def test_adversarial_source_evidence_never_escapes_current_safe_context(self):
        base=ledger()
        assert _provider_portfolio_authority_observation(base,"other")=={}
        for scope,val in (
            ("proofAuthority",True),("providerMutationAuthority",True),
            ("nativePlaybackAuthority",True),("publicationAuthority",True),
            ("sourceNiakvioSha","not-a-sha"),("sourceRunId","not-run"),
            ("providerCount",True),("sourceCensusRunId","not valid!"),
        ):
            bad=ledger()
            bad[scope]=val
            assert _provider_portfolio_authority_observation(bad,"anidb")=={},scope
        for scope,val in (
            ("state","https://private.example"),("sourceKind","private.example"),
            ("candidateCount",True),("candidateCount",-1),
            ("siteCandidateObserved","true"),("officialClientVerified",True),
            ("rawAddressRetained",True),("publicationAuthority",True),
        ):
            bad=ledger()
            bad["rows"][0][scope]=val
            assert _provider_portfolio_authority_observation(bad,"anidb")=={},scope
        bad=ledger()
        bad["rows"].append(dict(bad["rows"][0]))
        bad["providerCount"]=2
        assert _provider_portfolio_authority_observation(bad,"anidb")=={}

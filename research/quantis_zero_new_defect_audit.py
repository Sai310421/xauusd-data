"""Universal Zero-New-Defect Ralph Phase 1-8 contract audit.
This is a verification gate, not a self-awarded accuracy score.
Every missing result remains FAIL/HOLD and cannot be declared COMPLETE.
"""
from __future__ import annotations
import argparse,hashlib,json
from pathlib import Path
from verify_master_catalog import tree_digest
SOURCE_SHA="54a0c8fa8c32f97c5b01886bb7b1da4264575d8c375b35f84d7d37eb85122081"
def sha(path:Path):
    h=hashlib.sha256()
    with path.open("rb") as r:
        for b in iter(lambda:r.read(1<<20),b""):h.update(b)
    return h.hexdigest()
def inspect(root:Path):
    stages={}
    failures=[]
    def phase(name,passed,evidence,reason=None):
        stages[name]={"status":"PASS" if passed else "FAIL","evidence":evidence,
                      "reason":None if passed else reason}
        if not passed:failures.append(f"{name}:{reason}")
    def read(name):
        p=root/name
        if not p.is_file():return None
        return json.loads(p.read_text())
    run=read("final/evaluation.json")
    cat=read("current_catalog_manifest.json")
    for name in ("source_sha256","strategy_ir_sha256","generated_strategy_sha256"):
        if run is None or not run.get(name):failures.append("REQUIRED_PROVENANCE_MISSING:"+name)
    phase("P1_MASTER_CATALOG_METADATA",cat is not None and cat.get("total_ticks",0)>0 and len(cat.get("parts",{}))==4,
          "catalog_manifest_count/sha", "catalog_identity_missing")
    phase("P2_RAW_BIDASK_FIDELITY",bool(cat) and cat.get("schema_version")==3 and
          not (run or {}).get("raw_data_fidelity_blockers"),
          "primary_archive_only;third_party_requires_external_certification","mirror_source_not_originally_certified")
    audit=(run or {}).get("runtime_audit",{})
    phase("P3_NAUTILUS_STREAMING",bool(run) and run.get("raw_event_count",0)>=30_000_000 and
          "max_tick_dd" in audit and "last_tick_equity" in audit,
          "raw_quote_count/exact_tick_dd/terminal_mtm","missing_streamed_tick_execution_evidence")
    # Compiler-stage evidence must NOT depend on external MT5 reconciliation.
    # MT5 is the *last* acceptance operation, after all internal gates.
    phase("P4_MQL_SEMANTIC_COMPILER",bool(run) and run.get("source_sha256")==SOURCE_SHA and
          bool(run.get("strategy_ir_sha256")) and bool(run.get("generated_strategy_sha256")) and
          bool(run.get("conversion_fidelity")) and not run.get("conversion_blockers"),
          "source_and_IR_SHA;generated_strategy_SHA;compiler_blockers",
          "internal_semantic_compiler_evidence_missing")
    fast=read("fast_regression_pass.json")
    test_path=Path("research/test_quantis_evidence_contracts.py")
    phase("P5_REGRESSION",bool(fast) and test_path.is_file() and
          fast.get("test_source_sha256")==sha(test_path) and
          fast.get("suite_result")=="PASS" and
          fast.get("source_sha256")==SOURCE_SHA,
          "same_checkout_test_source_SHA_and_canonical_source","same_commit_regression_not_proven")
    phase("P6_PRIMARY_BT_COSTS",bool(run) and run.get("status")=="NAUTILUS_RAW_BIDASK_EXECUTED" and
          run.get("swap_gate",{}).get("ready") is True and
          run.get("trade_count",0)>0 and
          run.get("execution_assumptions",{}).get("high_margin_requirements_modelled") is True,
          "primary_Nautilus_trades_and_actual_contract_costs","swap_broker_margin_execution_unverified")
    phase("P7_WFA_OOS_MC",bool(run) and
          all((run.get(k) or {}).get("status")=="COMPLETE" for k in ("wfa","oos","monte_carlo")),
          "out_of_sample_hashes_selection_and_bootstrap","incomplete_WFA_OOS_MC")
    dashboard=root/"final/dashboard.png"
    run_dashboard=(run or {}).get("dashboard",{})
    phase("P8_FINAL_DASHBOARD_AND_FULL_AUDIT",bool(run) and dashboard.is_file() and
          sha(dashboard)==run_dashboard.get("sha256") and
          (run.get("evaluation") or {}).get("decision")=="PASS" and not failures,
          "dashboard_SHA_and_evaluation_PASS","final_verified_goal_not_achieved")
    # Final step: independently captured MT5 Strategy Tester trade-by-trade
    # reconciliation. A mere boolean in execution_assumptions is insufficient.
    mt5=read("final/mt5_reconciliation.json")
    mt5_ok=(isinstance(mt5,dict) and bool(run) and mt5.get("status")=="VERIFIED" and
            mt5.get("source_sha256")==run.get("source_sha256") and
            mt5.get("generated_strategy_sha256")==run.get("generated_strategy_sha256") and
            isinstance(mt5.get("trade_count"),int) and mt5["trade_count"]>0 and
            mt5.get("trade_count")==run.get("trade_count") and
            mt5.get("matched_trade_count")==mt5["trade_count"] and
            mt5.get("unmatched_trades")==[] and mt5.get("out_of_tolerance_trades")==[] and
            bool(mt5.get("mt5_tester_report_sha256")) and
            bool(mt5.get("nautilus_trade_ledger_sha256")) and
            bool(mt5.get("comparison_spec_sha256")))
    phase("P9_FINAL_MT5_TRADE_RECONCILIATION",mt5_ok,
          "final/mt5_reconciliation.json;independent_MT5_trade_ledger",
          "final_mt5_trade_by_trade_comparison_missing_or_invalid")
    return {"protocol":"Universal Zero-New-Defect Ralph Protocol",
            "completion":"EVIDENCE_COMPLETE" if not failures else "INCOMPLETE",
            "new_defects_zero_verified":not failures,
            "stages":stages,"blocking_reasons":failures,
            "execution_hash":sha(root/"final/evaluation.json") if (root/"final/evaluation.json").is_file() else None}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    output=inspect(a.root)
    path=a.root/"ralph_final_audit.json"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(output,indent=2,ensure_ascii=False))
    print(json.dumps({"completion":output["completion"],"blocking_reasons":output["blocking_reasons"]},indent=2))
    if output["completion"]!="EVIDENCE_COMPLETE":raise SystemExit(3)

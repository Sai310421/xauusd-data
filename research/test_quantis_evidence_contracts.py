"""Fast fail-closed source, WFA/OOS and catalog-contract regressions."""
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from quantis_e2e import wfa,independent_oos,metrics,fill_entry_frequency
from verify_master_catalog import tree_digest
from exness_rollover import crossed_metal_rollovers
from reconcile_mirror_holidays import reconcile,HOLIDAYS
from quantis_full_e2e import _can_reuse
from plan_raw_bidask_delta import plan

def sha(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True).encode()).hexdigest()

def test_evidence():
    p={"method":"EXPANDING_WINDOW_NAUTILUS_PARAMETER_SELECTION","candidate_count":3,
       "selected_params":{"Inp_RsiBuyLevel":24},
       "train_windows":[[10,40],[10,60]],
       "validation_windows":[[40,60],[60,80]],
       "fold_results":[
           {"train":[10,40],"validation":[40,60],"selected_params":{"Inp_RsiBuyLevel":22},"train_trades":4,"validation_trades":2,"train_cost_status":"NAUTILUS_RAW_BIDASK_EXECUTED","validation_cost_status":"NAUTILUS_RAW_BIDASK_EXECUTED","validation_mode":"CONTINUOUS_HISTORICAL_REPLAY","validation_initial_equity":1000.0,"validation_terminal_equity":1002.0,"validation_net":2.0},
           {"train":[10,60],"validation":[60,80],"selected_params":{"Inp_RsiBuyLevel":24},"train_trades":6,"validation_trades":3,"train_cost_status":"NAUTILUS_RAW_BIDASK_EXECUTED","validation_cost_status":"NAUTILUS_RAW_BIDASK_EXECUTED","validation_mode":"CONTINUOUS_HISTORICAL_REPLAY","validation_initial_equity":1000.0,"validation_terminal_equity":1002.0,"validation_net":2.0}]}
    p["evidence_sha256"]=sha(p)
    assert wfa([],selection_provenance=p)["status"]=="COMPLETE"
    broken=json.loads(json.dumps(p))
    broken["selected_params"]["Inp_RsiBuyLevel"]=99
    assert wfa([],selection_provenance=broken)["status"]=="BLOCKED"
    cold=json.loads(json.dumps(p))
    cold["fold_results"][0]["validation_mode"]="COLD_START_RESET"
    cold["evidence_sha256"]=sha(cold)
    assert wfa([],selection_provenance=cold)["status"]=="BLOCKED"
    lock={"locked_before_selection":True,"cutoff":"1970-01-01 00:00:00.000000080+00:00"}
    lock["evidence_sha256"]=sha(lock)
    payload={"status":"NAUTILUS_RAW_BIDASK_EXECUTED","params":{"Inp_RsiBuyLevel":24},
             "trades":2,"raw_event_count":200,"strategy_sha256":"generated","engine_version":"1.230.0",
             "covered_interval":{"first_ts_ns":10,"last_ts_ns":90},"net":2.0,
             "mode":"CONTINUOUS_HISTORICAL_REPLAY","inherited_state":True,"oos_cut_ns":80,
             "equity_at_cut":1000.0,"terminal_equity":1002.0}
    run={"selection_provenance":p,"oos_lock_manifest":lock,"oos_selected_result":payload,
         "generated_strategy_sha256":"generated","engine_version":"1.230.0"}
    assert independent_oos(run)["status"]=="COMPLETE"
    payload["params"]={"Inp_RsiBuyLevel":99}
    assert independent_oos(run)["status"]=="BLOCKED"
    payload["params"]={"Inp_RsiBuyLevel":24}
    payload["mode"]="COLD_START_RESET"
    assert independent_oos(run)["status"]=="BLOCKED"
    payload["mode"]="CONTINUOUS_HISTORICAL_REPLAY"
    payload["status"]="BLOCKED_SWAP_SCHEDULE_REQUIRED"
    assert independent_oos(run)["status"]=="COST_INCOMPLETE"

def test_no_oos_lookahead_and_final_selected_identity():
    import ast
    source=Path("research/quantis_full_e2e.py").read_text()
    root=ast.parse(source)
    main=next(x for x in root.body if isinstance(x,ast.FunctionDef) and x.name=="main")
    calls=list(ast.walk(main))
    runs=[x.lineno for x in calls if isinstance(x,ast.Call) and
          isinstance(x.func,ast.Name) and x.func.id=="run"]
    locks=[x.lineno for x in calls if isinstance(x,ast.Call) and
           isinstance(x.func,ast.Attribute) and x.func.attr=="write_text" and
           "oos_lock_before_selection.json" in (ast.get_source_segment(source,x) or "")]
    assert runs and locks and max(locks)<min(runs)
    assert "baseline=run(" not in source
    assert "runrec=oos_replay" in source
    assert "CONTINUOUS_HISTORICAL_REPLAY" in source
    assert "equity_at_cut" in source

def test_incremental_master_plan():
    idx=json.loads(Path("research/master_catalog_index_v4.json").read_text())
    weeks=[{"file":"XAUUSD_2026_w27.csv.gz","date_from":"2026-07-02","date_to_exclusive":"2026-07-09"},
           {"file":"XAUUSD_2026_w28.csv.gz","date_from":"2026-07-09","date_to_exclusive":"2026-07-16"}]
    source={"coverage":{"to_exclusive":"2026-07-16"},"files":weeks}
    result=plan(idx,source)
    assert result["previous_master_end_exclusive"]=="2026-07-03"
    assert result["partition_count"]==1
    assert result["partitions"][0]["start"]=="2026-07-03"
    assert result["partitions"][0]["days"]==13
    assert result["overwrite_existing"] is False
    missing=json.loads(json.dumps(source));missing["files"]=weeks[1:]
    try:plan(idx,missing)
    except ValueError:pass
    else:raise AssertionError("gap was accepted")
    try:plan(idx,source,source_pin="untrusted-head")
    except ValueError:pass
    else:raise AssertionError("unpinned source accepted")

def test_checkpoint_contract():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        from test_quantis_bundle_integrity import fixture
        from quantis_bundle_integrity import verify_bundle
        bundle=fixture(root)
        identity=verify_bundle(bundle)
        market=root/"market";market.mkdir()
        (market/"catalog_manifest.json").write_text(json.dumps({"catalog_sha256":"def"}))
        out=root/"baseline.json"
        base={"strategy_sha256":identity["generated_strategy_sha256"],
              "generated_strategy_sha256":identity["generated_strategy_sha256"],
              "strategy_ir_sha256":identity["strategy_ir_sha256"],
              "source_sha256":identity["source_sha256"],
              "bundle_integrity_status":identity["status"],
              "semantic_equivalence":identity["semantic_equivalence"],
              "catalog_identity":["def"],"params":{},
              "requested_interval_ns":{"start":None,"end":None},
              "observed_utc_trading_days":95,"raw_event_count":2500000,
              "engine_version":"1.230.0","status":"NAUTILUS_RAW_BIDASK_EXECUTED"}
        out.write_text(json.dumps(base))
        assert _can_reuse(out,bundle,[market],None,None,None,90) is not None
        # A valid runtime checkpoint may not survive source/IR provenance drift.
        original=(bundle/"source_original.bin").read_bytes()
        (bundle/"source_original.bin").write_bytes(b"modified source")
        assert _can_reuse(out,bundle,[market],None,None,None,90) is None
        (bundle/"source_original.bin").write_bytes(original)
        assert _can_reuse(out,bundle,[market],None,None,None,90) is not None
        altered=json.loads(out.read_text())
        altered["strategy_ir_sha256"]="0"*64
        out.write_text(json.dumps(altered))
        assert _can_reuse(out,bundle,[market],None,None,None,90) is None
        out.write_text(json.dumps(base))
        assert _can_reuse(out,bundle,[market],{"Inp_RsiBuyLevel":22},None,None,90) is None
        assert _can_reuse(out,bundle,[market],None,3,4,1) is None
        (market/"catalog_manifest.json").write_text(json.dumps({"catalog_sha256":"tampered"}))
        assert _can_reuse(out,bundle,[market],None,None,None,90) is None

def test_mirror_holiday_attribution():
    expected=[hour for notice in HOLIDAYS.values() for hour in notice["hours"]]
    assert len(expected)==29 and len(set(expected))==29
    tagged={"open_hour_gaps":{"a":[],"b":expected[:23],
                             "c":expected[23:25],"d":expected[25:]}}
    passed=reconcile(tagged)
    assert passed["status"]=="HOLIDAY_PERIODS_MATCH"
    assert passed["all_open_hours_reviewed"]==29
    tagged["open_hour_gaps"]["d"][-1]="2026-06-18T20:00:00+00:00"
    assert reconcile(tagged)["status"]=="UNRECONCILED_GAPS"

def test_exness_swap_rollover():
    from datetime import datetime, timezone
    def ns(stamp):
        return int(datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp()*1e9)
    # Winter: Exness rollover 22:00 UTC. Same UTC date still incurs a swap.
    assert crossed_metal_rollovers(ns("2026-02-25T21:30:00"),ns("2026-02-25T22:30:00"))
    # Summer: Exness rollover 21:00 UTC. Same UTC date incurs a swap.
    assert crossed_metal_rollovers(ns("2026-06-01T20:30:00"),ns("2026-06-01T21:30:00"))
    # Midnight UTC alone must not be mistaken for the Exness rollover.
    assert not crossed_metal_rollovers(ns("2026-06-01T23:00:00"),ns("2026-06-02T00:30:00"))
    try:
        crossed_metal_rollovers(ns("2026-06-02T00:30:00"),ns("2026-06-01T23:00:00"))
    except ValueError:
        pass
    else:
        raise AssertionError("reverse timestamp did not fail")

def test_mt5_reconciliation_is_final_only():
    import tempfile
    from quantis_e2e import finalize
    with tempfile.TemporaryDirectory() as d:
        run={"symbol":"XAUUSD","trades":[],"entry_events":[],
             "equity":[{"time":1771977600000000000,"equity":1000.0},
                       {"time":1771977601000000000,"equity":1000.0}],
             "execution_assumptions":{"execution_equivalence_to_mt5":False},
             "runtime_audit":{"last_tick_equity":1000.0,"max_tick_dd":0.0}}
        evaluated=finalize(run,d)
        assert evaluated["mt5_reconciliation"]=={
            "status":"DEFERRED_FINAL_ONLY","production_fidelity_approved":False}
        assert "mt5_trade_by_trade_parity_missing" not in evaluated["evaluation"]["reasons"]
        assert evaluated["evaluation"]["decision"]=="HOLD"


def test_source_first_profile_requires_canonical_identity():
    import tempfile
    from unittest.mock import patch
    compiler_dir=str(Path("research/quantis_compiler").resolve())
    if compiler_dir not in sys.path:sys.path.insert(0,compiler_dir)
    import source_pipeline as pipeline
    with tempfile.TemporaryDirectory() as temp:
        fake=Path(temp)/"tampered.mq5"
        fake.write_text("void OnTick(){ trade.Buy(1); }",encoding="utf-8")
        with patch.object(pipeline,"build_nautilus_strategy",
                          return_value={"profile":"GOLD_DIP_HARVEST_V1","source":"# fixture"}):
            result=pipeline.source_pipeline(str(fake),compile_runtime=True)
        assert result["status"]=="RUNTIME_BLOCKED"
        assert result["blocker"].startswith("CANONICAL_SOURCE_SHA_MISMATCH:")
        assert result["runtime_contract"] is None


def test_quantis_existing_four_chunk_runtime_workflow():
    workflow=Path(".github/workflows/quantis-raw-bidask-runtime.yml").read_text()
    assert "research/quantis_bundle_runner.py" in workflow
    assert "research/verify_master_catalog.py --version 4" in workflow
    assert "quantis-bt-env" in workflow
    assert "source_run_id" in workflow and "catalog_builder_run_id" in workflow
    assert "raw-bidask-duka-6sym-2026-07-27-30d-v2" not in workflow
    assert "--min-observed-days 90" in workflow
    assert all(f"catalog/xauusd-mirror-v4-{part}" in workflow for part in "abcd")
    assert 'run["acceptance_status"]="HOLD"' in workflow
    assert 'run["production_fidelity_approved"]=False' in workflow
    assert "DEFERRED_TO_FINAL_STEP" in workflow


def test_source():
    import base64
    p=Path("bt_sources/GoldDipHarvest.mq5.b64")
    source=base64.b64decode(p.read_text())
    assert len(source)==13022
    assert hashlib.sha256(source).hexdigest()=="54a0c8fa8c32f97c5b01886bb7b1da4264575d8c375b35f84d7d37eb85122081"


def test_mt5_reconciliation_is_only_final_gate():
    """Compiler phase must not depend on MT5; final completion must."""
    import tempfile
    from quantis_zero_new_defect_audit import inspect, SOURCE_SHA
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        (root/"final").mkdir()
        record={"source_sha256":SOURCE_SHA,"strategy_ir_sha256":"ir",
                "generated_strategy_sha256":"generated","conversion_fidelity":1.0,
                "conversion_blockers":[],"trade_count":2,
                "execution_assumptions":{"execution_equivalence_to_mt5":False}}
        (root/"final/evaluation.json").write_text(json.dumps(record))
        result=inspect(root)
        assert result["stages"]["P4_MQL_SEMANTIC_COMPILER"]["status"]=="PASS"
        assert result["stages"]["P9_FINAL_MT5_TRADE_RECONCILIATION"]["status"]=="FAIL"
        assert result["completion"]=="INCOMPLETE"
        # A self-declared boolean must not satisfy independent trade reconciliation.
        record["execution_assumptions"]["execution_equivalence_to_mt5"]=True
        (root/"final/evaluation.json").write_text(json.dumps(record))
        assert inspect(root)["stages"]["P9_FINAL_MT5_TRADE_RECONCILIATION"]["status"]=="FAIL"
        # An invalid reconciliation ledger is also rejected.
        (root/"final/mt5_reconciliation.json").write_text(json.dumps({
            "status":"VERIFIED","source_sha256":SOURCE_SHA,"generated_strategy_sha256":"generated",
            "trade_count":2,"matched_trade_count":1,"unmatched_trades":[],
            "out_of_tolerance_trades":[],"mt5_tester_report_sha256":"a",
            "nautilus_trade_ledger_sha256":"b","comparison_spec_sha256":"c"}))
        assert inspect(root)["stages"]["P9_FINAL_MT5_TRADE_RECONCILIATION"]["status"]=="FAIL"

def test_hash_identity():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        (root/"data.bin").write_bytes(b"original")
        first=tree_digest(root)
        (root/"catalog_manifest.json").write_text("{}")
        assert tree_digest(root)==first
        (root/"data.bin").write_bytes(b"modified")
        assert tree_digest(root)!=first

if __name__=="__main__":
    test_source_first_profile_requires_canonical_identity()
    test_quantis_existing_four_chunk_runtime_workflow()
    test_source()
    test_hash_identity()
    test_mt5_reconciliation_is_only_final_gate()
    test_evidence()
    test_exness_swap_rollover()
    test_mirror_holiday_attribution()
    test_checkpoint_contract()
    test_incremental_master_plan()
    test_no_oos_lookahead_and_final_selected_identity()
    test_mt5_reconciliation_is_final_only()
    empty=metrics([],[{"time":1,"equity":1000.0},{"time":2,"equity":900.0}])
    assert empty["total_trades"]==0 and abs(empty["max_dd"]-0.1)<1e-12
    from datetime import datetime,timezone
    def stamp(value):return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()*1e9)
    fills=[{"time":stamp("2026-03-30T10:00:00"),"qty_lots":0.01},
           {"time":stamp("2026-03-31T10:00:00"),"qty_lots":0.02},
           {"time":stamp("2026-03-31T11:00:00"),"qty_lots":0.01}]
    stats=fill_entry_frequency(fills)
    assert stats["entry_count"]==3
    assert abs(stats["daily_entries"]-1.5)<1e-12
    assert abs(stats["avg_lots"]-(0.04/3))<1e-12
    assert fill_entry_frequency(None)["entry_count"] is None
    assert metrics([],[{"time":1,"equity":1000.0}],entries=fills)["entry_count"]==3
    print("QUANTIS_FAST_REGRESSION_PASS")

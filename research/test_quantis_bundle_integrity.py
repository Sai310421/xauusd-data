"""Tamper-detection tests; no Nautilus installation or live market access required."""
import hashlib
import json
import tempfile
from pathlib import Path

from quantis_bundle_integrity import BundleIntegrityError, verify_bundle


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fixture(root: Path) -> Path:
    b = root / "bundle"
    b.mkdir(parents=True)
    source = 'void OnTick(){ trade.Buy(1); }'
    ir = {"raw_source": source, "source_type": "mql5", "schema_version": "0.4"}
    (b / "source_original.bin").write_bytes(source.encode("utf-8"))
    (b / "strategy_ir.json").write_text(json.dumps(ir), encoding="utf-8")
    (b / "generated_strategy.py").write_text("# synthetic generated fixture\n", encoding="utf-8")
    generated = _sha((b / "generated_strategy.py").read_bytes())
    evidence = {
        "source_sha256": _sha(source.encode("utf-8")),
        "strategy_ir_sha256": _sha((b / "strategy_ir.json").read_bytes()),
        "generated_strategy_sha256": generated,
        "compiler_profile": "DIRECT_INTENT_V1",
        "conversion_fidelity": None,
        "conversion_fidelity_basis": "SEMANTIC_EQUIVALENCE_UNVERIFIED",
        "conversion_blockers": ["semantic_parity_not_independently_verified"],
    }
    contract = {
        "status": "READY_FOR_RAW_BIDASK_RUNTIME",
        "strategy_sha256": generated,
        "compiler_profile": "DIRECT_INTENT_V1",
        "data": {"kind": "RAW_BIDASK", "ohlc_fallback": False},
    }
    (b / "compile_evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    (b / "runtime_contract.json").write_text(json.dumps(contract), encoding="utf-8")
    return b


def _reject(b: Path, expected: str):
    try:
        verify_bundle(b)
    except BundleIntegrityError as exc:
        assert str(exc) == expected, (str(exc), expected)
    else:
        raise AssertionError("tampered QUANTIS bundle incorrectly accepted")


def test_valid_and_mutated_bundle():
    with tempfile.TemporaryDirectory() as directory:
        b = fixture(Path(directory))
        result = verify_bundle(b)
        assert result["semantic_equivalence"] == "UNVERIFIED"
        assert result["status"] == "VERIFIED_DIAGNOSTIC_BUNDLE_NOT_ACCEPTANCE"
        assert result["source_sha256"] == _sha(b'void OnTick(){ trade.Buy(1); }')

        generated = b / "generated_strategy.py"
        generated.write_text("# attacker changed executed strategy\n", encoding="utf-8")
        _reject(b, "BUNDLE_DIGEST_MISMATCH:generated_strategy_sha256")

        b = fixture(Path(directory) / "case2")
        ir = b / "strategy_ir.json"
        ir.write_text(json.dumps({"raw_source": "void OnTick(){}"}), encoding="utf-8")
        _reject(b, "BUNDLE_DIGEST_MISMATCH:strategy_ir_sha256")

        b = fixture(Path(directory) / "case3")
        data = json.loads((b / "strategy_ir.json").read_text())
        data["raw_source"] = "void OnTick(){}"
        (b / "strategy_ir.json").write_text(json.dumps(data))
        meta = json.loads((b / "compile_evidence.json").read_text())
        meta["strategy_ir_sha256"] = _sha((b / "strategy_ir.json").read_bytes())
        (b / "compile_evidence.json").write_text(json.dumps(meta))
        _reject(b, "BUNDLE_SOURCE_IR_TEXT_MISMATCH")

        b = fixture(Path(directory) / "case4")
        meta = json.loads((b / "compile_evidence.json").read_text())
        meta["conversion_fidelity"] = 1.0
        meta["conversion_blockers"] = []
        (b / "compile_evidence.json").write_text(json.dumps(meta))
        _reject(b, "BUNDLE_SEMANTIC_PROVENANCE_INVALID")

        b = fixture(Path(directory) / "case_crlf")
        original=b"void OnTick(){\r\n trade.Buy(1);\r\n}"
        (b / "source_original.bin").write_bytes(original)
        data=json.loads((b / "strategy_ir.json").read_text())
        data["raw_source"] = original.decode("utf-8").replace("\r\n", "\n")
        (b / "strategy_ir.json").write_text(json.dumps(data))
        evidence=json.loads((b / "compile_evidence.json").read_text())
        evidence["source_sha256"]=_sha(original)
        evidence["strategy_ir_sha256"]=_sha((b / "strategy_ir.json").read_bytes())
        (b / "compile_evidence.json").write_text(json.dumps(evidence))
        assert verify_bundle(b)["source_sha256"]==_sha(original)

        b = fixture(Path(directory) / "case_original_tamper")
        (b / "source_original.bin").write_bytes(b"void OnTick(){}")
        _reject(b, "BUNDLE_ORIGINAL_SOURCE_HASH_MISMATCH")

        b = fixture(Path(directory) / "case5")
        contract = json.loads((b / "runtime_contract.json").read_text())
        contract["data"]["ohlc_fallback"] = True
        (b / "runtime_contract.json").write_text(json.dumps(contract))
        _reject(b, "BUNDLE_RAW_BIDASK_REQUIRED")


if __name__ == "__main__":
    test_valid_and_mutated_bundle()
    print("QUANTIS_BUNDLE_INTEGRITY_REGRESSION_PASS")

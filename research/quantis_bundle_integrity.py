"""Independent, dependency-free validation of QUANTIS source -> IR -> Nautilus bundle.

A GitHub Actions artifact is a transport, not proof of source identity or fidelity.
Fail closed before Nautilus is instantiated. This verifies internal consistency;
independent source authentication and broker/MT5 parity remain separate gates.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SHA256 = re.compile(r"^[0-9a-f]{64}$")


class BundleIntegrityError(ValueError):
    pass


def _json(path: Path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleIntegrityError("BUNDLE_INVALID_JSON:" + path.name) from exc
    if not isinstance(value, dict):
        raise BundleIntegrityError("BUNDLE_EXPECTED_OBJECT:" + path.name)
    return value


def _hash(path: Path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise BundleIntegrityError("BUNDLE_FILE_MISSING:" + path.name) from exc


def verify_bundle(root: str | Path) -> dict:
    root = Path(root)
    evidence = _json(root / "compile_evidence.json")
    contract = _json(root / "runtime_contract.json")
    ir = _json(root / "strategy_ir.json")
    expected = {
        "generated_strategy_sha256": _hash(root / "generated_strategy.py"),
        "strategy_ir_sha256": _hash(root / "strategy_ir.json"),
    }
    for field, actual in expected.items():
        pinned = evidence.get(field)
        if not isinstance(pinned, str) or not SHA256.fullmatch(pinned) or pinned != actual:
            raise BundleIntegrityError("BUNDLE_DIGEST_MISMATCH:" + field)
    raw = ir.get("raw_source")
    if not isinstance(raw, str) or not raw:
        raise BundleIntegrityError("BUNDLE_SOURCE_TEXT_MISSING")
    source_path = root / "source_original.bin"
    try:
        original_bytes = source_path.read_bytes()
    except OSError as exc:
        raise BundleIntegrityError("BUNDLE_ORIGINAL_SOURCE_MISSING") from exc
    actual_original = hashlib.sha256(original_bytes).hexdigest()
    if evidence.get("source_sha256") != actual_original:
        raise BundleIntegrityError("BUNDLE_ORIGINAL_SOURCE_HASH_MISMATCH")
    # Python Path.read_text uses universal newlines; the parser also ignores
    # undecodable bytes. Verify that the typed IR was built from these bytes,
    # without equating normalized text bytes with the original file digest.
    decoded = original_bytes.decode("utf-8", errors="ignore")
    normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
    if raw != normalized:
        raise BundleIntegrityError("BUNDLE_SOURCE_IR_TEXT_MISMATCH")
    if contract.get("strategy_sha256") != expected["generated_strategy_sha256"]:
        raise BundleIntegrityError("BUNDLE_CONTRACT_STRATEGY_HASH_MISMATCH")
    if contract.get("compiler_profile") != evidence.get("compiler_profile"):
        raise BundleIntegrityError("BUNDLE_PROFILE_MISMATCH")
    if contract.get("status") != "READY_FOR_RAW_BIDASK_RUNTIME":
        raise BundleIntegrityError("BUNDLE_RUNTIME_NOT_READY")
    if contract.get("data", {}).get("kind") != "RAW_BIDASK" or contract.get("data", {}).get("ohlc_fallback") is not False:
        raise BundleIntegrityError("BUNDLE_RAW_BIDASK_REQUIRED")
    # A diagnostic compile must never be promoted to semantic equivalence by
    # changing metadata after the bundle was exported.
    if evidence.get("conversion_fidelity") is not None or evidence.get("conversion_fidelity_basis") != "SEMANTIC_EQUIVALENCE_UNVERIFIED":
        raise BundleIntegrityError("BUNDLE_SEMANTIC_PROVENANCE_INVALID")
    blockers = evidence.get("conversion_blockers")
    if not isinstance(blockers, list) or "semantic_parity_not_independently_verified" not in blockers:
        raise BundleIntegrityError("BUNDLE_SEMANTIC_BLOCKER_MISSING")
    return {
        "source_sha256": actual_original,
        "strategy_ir_sha256": expected["strategy_ir_sha256"],
        "generated_strategy_sha256": expected["generated_strategy_sha256"],
        "compiler_profile": evidence["compiler_profile"],
        "semantic_equivalence": "UNVERIFIED",
        "status": "VERIFIED_DIAGNOSTIC_BUNDLE_NOT_ACCEPTANCE",
    }

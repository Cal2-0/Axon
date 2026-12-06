from core.address_utils import escape_xml, normalize_address, safe_explorer_url, tron_hex_to_base58
from core.scoring import apply_demo_override_if_enabled, compute_report_hash, risk_label
from modules.coin_identifier import analyze_address_format
from modules.cross_chain import detect_address_type


def test_normalize_address_preserves_base58_and_lowercases_evm():
    sol_addr = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
    tron_addr = "TXLAQ63Xg1N4ZckPuKMvzW7C5EmLKEqcdj"
    evm_addr = "0xdAC17F958D2ee523a2206206994597C13D831ec7"
    bech32_addr = "BC1QXY2KGDYGJRSQTZQ2N0YRF2493P83KKFJHX0WLH"

    assert normalize_address(sol_addr, "SOL") == sol_addr
    assert normalize_address(tron_addr, "TRON") == tron_addr
    assert normalize_address(evm_addr, "ETH") == evm_addr.lower()
    assert normalize_address(bech32_addr, "BTC") == bech32_addr.lower()


def test_tron_hex_to_base58_conversion():
    # Known TRON USDT contract hex: 41a614f803b6fd780986a42c78ec9c7f77e6ded13c -> TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t
    converted = tron_hex_to_base58("41a614f803b6fd780986a42c78ec9c7f77e6ded13c")
    assert converted == "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
    assert tron_hex_to_base58("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t") == "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"


def test_escape_xml_and_safe_explorer_url():
    dirty = '<script>alert("xss")</script> & 5 < 10 > 2\x00'
    escaped = escape_xml(dirty)
    assert "<script>" not in escaped
    assert "&lt;script&gt;" in escaped
    assert "&amp;" in escaped
    assert "\x00" not in escaped

    assert safe_explorer_url("https://etherscan.io/address/0x123") == "https://etherscan.io/address/0x123"
    assert safe_explorer_url("javascript:alert(1)") == ""
    assert safe_explorer_url("file:///etc/passwd") == ""


def test_demo_override_strictly_gated_by_env(monkeypatch):
    ronin = "0xc8a65fadf0e0ddaf421f28feab69bf6e2e589963"

    monkeypatch.setenv("AXON_DEMO_MODE", "false")
    score, cls, factors = apply_demo_override_if_enabled(ronin, 10, "Normal EOA", [])
    assert score == 10
    assert cls == "Normal EOA"
    assert factors == []

    monkeypatch.setenv("AXON_DEMO_MODE", "true")
    score_demo, cls_demo, factors_demo = apply_demo_override_if_enabled(ronin, 10, "Normal EOA", [])
    assert score_demo >= 80
    assert "Poly Network" in cls_demo
    assert len(factors_demo) == 1


def test_risk_label_and_canonical_hash():
    assert risk_label(90) == "CRITICAL"
    assert risk_label(65) == "HIGH"
    assert risk_label(45) == "MEDIUM"
    assert risk_label(25) == "LOW"
    assert risk_label(5) == "MINIMAL"

    h1 = compute_report_hash({"b": 2, "a": 1})
    h2 = compute_report_hash({"a": 1, "b": 2})
    assert h1 == h2
    assert len(h1) == 64


def test_coin_identifier_and_cross_chain_routing():
    # Cardano Shelley address must NOT be misclassified as Solana or marked supported=True
    ada = "addr1qx2fxv2umyhttkxyxp8x0dlpdt3k6cung5pxj3jh6ydzer"
    ada_fmt = analyze_address_format(ada)
    if ada_fmt.get("valid"):
        assert ada_fmt["supported"] is False
    cross = detect_address_type(ada)
    assert cross["type"] != "SOLANA"

    # BTC SegWit / Legacy / SOL / TRON / EVM
    assert detect_address_type("bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh")["type"] == "BTC"
    assert detect_address_type("5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1")["type"] == "SOLANA"
    assert detect_address_type("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t")["type"] == "TRON"
    assert detect_address_type("0xdAC17F958D2ee523a2206206994597C13D831ec7")["type"] == "EVM"

import asyncio
from unittest.mock import AsyncMock

from database.models import InvestigationLog, MaliciousWallet, VerificationReport
from modules import btc_scorer, contract_scanner, defi_decoder, sol_scorer, tron_scorer, wallet_scorer


def test_wallet_scorer_separates_erc20_from_native_eth_and_avoids_auto_poisoning(db_session, monkeypatch):
    target = "0x1111111111111111111111111111111111111111"

    fake_etherscan = {
        "eth_balance": "1.5000",
        "tx_count": 2,
        "wallet_type": "EOA",
        "balance_wei": "1500000000000000000",
        "tx_count_sample": 2,
        "first_tx_date": "2024-01-01 00:00:00",
        "last_tx_date": "2025-01-01 00:00:00",
        "stablecoin_flows": {"usdt_in": 50000.0, "usdt_out": 0.0, "usdc_in": 0.0, "usdc_out": 0.0, "total_usd_volume": 50000.0},
        "transactions": [
            {
                "hash": "0xnative1",
                "from": "0x2222222222222222222222222222222222222222",
                "to": target,
                "value": "1000000000000000000",  # 1.0 ETH
                "timeStamp": "1704067200",
                "input": "0x",
            },
            {
                "hash": "0xtoken1",
                "from": "0x3333333333333333333333333333333333333333",
                "to": target,
                "value": "50000000000",  # 50,000 USDT (6 decimals) - must NOT pollute ETH sum!
                "timeStamp": "1735689600",
                "input": "0xa9059cbb",
                "token_symbol": "USDT",
                "token_value_formatted": 50000.0,
                "is_erc20": True,
                "is_erc20_only": True,
            },
        ],
    }

    monkeypatch.setattr(wallet_scorer, "fetch_all_etherscan_data", AsyncMock(return_value=fake_etherscan))
    monkeypatch.setattr(wallet_scorer, "fetch_alchemy_tokens", AsyncMock(return_value=[]))
    monkeypatch.setattr(wallet_scorer, "fetch_forta_alerts", AsyncMock(return_value=0))
    monkeypatch.setattr(wallet_scorer, "fetch_eth_price", AsyncMock(return_value=3000.0))
    monkeypatch.setattr(
        wallet_scorer,
        "run_osint_scan",
        AsyncMock(return_value={"summary": {"ens_name": None, "reddit_mentions": 0, "github_mentions": 0, "twitter_mentions": 0, "web_mentions": 0}, "details": {"github": [], "reddit": []}}),
    )
    monkeypatch.setattr(
        wallet_scorer,
        "analyze_entity",
        AsyncMock(return_value={"hypothesis": "Normal test wallet", "mitre_tag": "N/A", "verdict": "LOW RISK"}),
    )
    monkeypatch.setattr(wallet_scorer, "decode_defi_interactions", AsyncMock(return_value=[]))

    res = asyncio.run(wallet_scorer.scan_wallet(target, db_session, depth="quick"))

    assert res["identity"]["totalReceived"] == "1.0000 ETH"
    assert res["identity"]["walletAgeDays"] == "366 days"
    assert res["report_metadata"]["report_id"].startswith("AXON-W-")
    # Confirm unreviewed scan did not poison MaliciousWallet
    assert db_session.query(MaliciousWallet).filter(MaliciousWallet.address == target).first() is None
    # Confirm InvestigationLog + VerificationReport persisted cleanly
    assert db_session.query(InvestigationLog).filter(InvestigationLog.entity_address == target).count() == 1
    assert db_session.query(VerificationReport).filter(VerificationReport.entity_address == target).count() == 1


def test_contract_scanner_usdt_verified_regression(db_session, monkeypatch):
    usdt = "0xdAC17F958D2ee523a2206206994597C13D831ec7"

    monkeypatch.setattr(
        contract_scanner,
        "fetch_etherscan_source",
        AsyncMock(
            return_value={
                "source": "pragma solidity ^0.4.17; contract TetherToken {}",
                "abi": '[{"type":"function","name":"transfer"}]',
                "name": "TetherToken",
                "compiler": "v0.4.18+commit.9cf6e910",
                "proxy": False,
                "license": "MIT",
                "verified": True,
            }
        ),
    )
    monkeypatch.setattr(
        contract_scanner,
        "fetch_goplus_security",
        AsyncMock(return_value={"token_name": "Tether USD", "token_symbol": "USDT", "is_honeypot": "0", "is_blacklisted": "1"}),
    )
    monkeypatch.setattr(contract_scanner, "fetch_forta_alerts", AsyncMock(return_value=0))
    monkeypatch.setattr(
        contract_scanner,
        "fetch_all_etherscan_data",
        AsyncMock(return_value={"tx_count": 100, "tx_count_sample": 1, "transactions": [], "wallet_type": "Contract", "balance_wei": "0"}),
    )
    monkeypatch.setattr(
        contract_scanner,
        "analyze_entity",
        AsyncMock(return_value={"hypothesis": "Verified USDT stablecoin.", "mitre_tag": "N/A", "verdict": "LOW RISK"}),
    )
    monkeypatch.setattr(contract_scanner, "decode_defi_interactions", AsyncMock(return_value=[]))

    res = asyncio.run(contract_scanner.scan_contract(usdt, db_session, depth="quick"))

    assert res["identity"]["verified"] is True
    assert res["info"]["verified"] is True
    assert res["info"]["compiler"] == "v0.4.18+commit.9cf6e910"
    assert len(res["goplus"]["checks"]) >= 6


def test_non_evm_scorers_preserve_case_and_normalize_fields(db_session, monkeypatch):
    btc_addr = "34xp4vRoCGJym3xR7yCVPFHoCNxv4twseo"
    sol_addr = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
    tron_addr = "TXLAQ63Xg1N4ZckPuKMvzW7C5EmLKEqcdj"

    monkeypatch.setattr(
        btc_scorer,
        "fetch_btc_data",
        AsyncMock(
            return_value=(
                {
                    "final_balance": 250000000,
                    "n_tx": 12,
                    "txs": [
                        {
                            "hash": "btchash1",
                            "time": 1700000000,
                            "block_height": 800000,
                            "fee": 1200,
                            "inputs": [{"prev_out": {"addr": "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", "value": 300000000}}],
                            "out": [{"addr": btc_addr, "value": 250000000}],
                        }
                    ],
                },
                "Blockstream",
            )
        ),
    )
    monkeypatch.setattr(btc_scorer, "get_token_usd_price", AsyncMock(return_value=(80000.0, "defillama")))
    monkeypatch.setattr(btc_scorer, "run_osint_scan", AsyncMock(return_value={"summary": {}, "details": {}}))
    monkeypatch.setattr(btc_scorer, "analyze_entity", AsyncMock(return_value={"hypothesis": "Cold storage", "verdict": "LOW RISK", "mitre_tag": "N/A"}))

    btc_res = asyncio.run(btc_scorer.scan_btc_wallet(btc_addr, db_session, depth="quick"))
    assert btc_res["identity"]["address"] == btc_addr
    assert btc_res["identity"]["txCount"] == 12
    assert btc_res["identity"]["nativeSymbol"] == "BTC"
    assert btc_res["identity"]["first_tx_date"] != "Unavailable"
    assert db_session.query(InvestigationLog).filter(InvestigationLog.entity_address == btc_addr).count() == 1

    # Solana: verify Base58 case preserved + 0-tx reports 0 (not 1)
    monkeypatch.setattr(sol_scorer, "fetch_sol_balance", AsyncMock(return_value=10.5))
    monkeypatch.setattr(sol_scorer, "fetch_ata_balance", AsyncMock(return_value=0.0))
    monkeypatch.setattr(sol_scorer, "fetch_sol_txs", AsyncMock(return_value=([], "Helius Enhanced API")))
    monkeypatch.setattr(sol_scorer, "get_token_usd_price", AsyncMock(return_value=(150.0, "defillama")))
    monkeypatch.setattr(sol_scorer, "check_account_info", AsyncMock(return_value=None))
    monkeypatch.setattr(sol_scorer, "run_osint_scan", AsyncMock(return_value={"summary": {}, "details": {}}))
    monkeypatch.setattr(sol_scorer, "analyze_entity", AsyncMock(return_value={"hypothesis": "Empty SOL account", "verdict": "LOW RISK", "mitre_tag": "N/A"}))

    sol_res = asyncio.run(sol_scorer.scan_sol_wallet(sol_addr, db_session, depth="quick"))
    assert sol_res["identity"]["address"] == sol_addr
    assert sol_res["identity"]["txCount"] == 0
    assert sol_res["identity"]["entityClass"] == "Solana Address — No On-Chain Activity"

    # TRON: verify 41... hex converted to T... Base58Check + TRC-20 included
    monkeypatch.setattr(tron_scorer, "fetch_tron_balance", AsyncMock(return_value={"trx": 500.0, "usdt": 1000.0, "frozen_energy": False}))
    monkeypatch.setattr(
        tron_scorer,
        "fetch_tron_txs",
        AsyncMock(
            return_value=[
                {
                    "txID": "trx1",
                    "block_timestamp": 1700000000000,
                    "raw_data": {
                        "contract": [
                            {
                                "parameter": {
                                    "value": {
                                        "owner_address": "41a614f803b6fd780986a42c78ec9c7f77e6ded13c",
                                        "to_address": tron_addr,
                                        "amount": 1000000,
                                    }
                                }
                            }
                        ]
                    },
                }
            ]
        ),
    )
    monkeypatch.setattr(tron_scorer, "fetch_tron_usdt_transfers", AsyncMock(return_value=[]))
    monkeypatch.setattr(tron_scorer, "get_token_usd_price", AsyncMock(return_value=(0.25, "defillama")))
    monkeypatch.setattr(tron_scorer, "run_osint_scan", AsyncMock(return_value={"summary": {}, "details": {}}))
    monkeypatch.setattr(tron_scorer, "analyze_entity", AsyncMock(return_value={"hypothesis": "TRON activity", "verdict": "LOW RISK", "mitre_tag": "N/A"}))

    tron_res = asyncio.run(tron_scorer.scan_tron_wallet(tron_addr, db_session, depth="quick"))
    assert tron_res["identity"]["address"] == tron_addr
    assert tron_res["transactions"][0]["from"] == "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
    assert tron_res["identity"]["txCount"] == 1


def test_defi_decoder_signatures_and_bad_timestamp():
    txs = [
        {"hash": "0x1", "timeStamp": "1700000000", "to": "0x7a250d5630b4cf539739df2c5dacb4c659f2488d", "value": "0", "input": "0x18cbafe50000"},
        {"hash": "0x2", "timeStamp": "", "to": "0x7a250d5630b4cf539739df2c5dacb4c659f2488d", "value": "0", "input": "0x38ed17390000"},
    ]
    decoded = asyncio.run(defi_decoder.decode_defi_interactions(txs))
    assert len(decoded) == 2
    assert decoded[0]["simple_name"] == "swapExactTokensForETH"
    assert decoded[1]["simple_name"] == "swapExactTokensForTokens"

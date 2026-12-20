"""Wallet (core/wallet.py): encrypted secrets, .env migration, {{wallet:NAME}} fill and masking."""
import os

import pytest


@pytest.fixture()
def wallet(tmp_path, monkeypatch):
    monkeypatch.setenv("CANTOWORK_WALLET_PATH", str(tmp_path / "wallet.json"))
    from core import wallet as w
    yield w
    for n in ("CW_TEST_APP_KEY", "OPENAI_API_KEY_TEST"):
        os.environ.pop(n, None)


def test_put_get_never_plaintext(wallet, tmp_path):
    wallet.put("STRIPE_TEST_KEY", "sk_test_1234567890abcd", note="shop")
    assert wallet.get("STRIPE_TEST_KEY") == "sk_test_1234567890abcd"
    raw = (tmp_path / "wallet.json").read_text(encoding="utf-8")
    assert "sk_test_1234567890abcd" not in raw
    item = wallet.list_items()[0]
    assert item["hint"] == "••••abcd" and "value" not in item


def test_bad_names_and_empty_values(wallet):
    with pytest.raises(wallet.WalletError):
        wallet.put("1BAD", "x")
    with pytest.raises(wallet.WalletError):
        wallet.put("GOOD", "   ")


def test_app_secrets_reach_environment(wallet):
    wallet.put("CW_TEST_APP_KEY", "abc123secret", kind="app")
    assert os.environ["CW_TEST_APP_KEY"] == "abc123secret"
    os.environ.pop("CW_TEST_APP_KEY")
    assert wallet.load_into_env() >= 1
    assert os.environ["CW_TEST_APP_KEY"] == "abc123secret"
    wallet.delete("CW_TEST_APP_KEY")
    assert "CW_TEST_APP_KEY" not in os.environ


def test_migrate_env(wallet, tmp_path):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY_TEST=sk-live-123456\nSEARXNG_URL=https://x\nEMPTY_KEY=\n", encoding="utf-8")
    moved = wallet.migrate_env(str(env))
    assert moved == ["OPENAI_API_KEY_TEST"]
    text = env.read_text(encoding="utf-8")
    assert "sk-live-123456" not in text and "SEARXNG_URL=https://x" in text and "EMPTY_KEY=" in text
    assert wallet.get("OPENAI_API_KEY_TEST") == "sk-live-123456"


def test_fill_and_mask(wallet):
    wallet.put("DB_PASSWORD", "hunter2-very-secret")
    args = {"command": "echo {{wallet:DB_PASSWORD}}", "nested": ["{{ wallet:DB_PASSWORD }}"]}
    assert wallet.deep_placeholders(args) == ["DB_PASSWORD"]
    filled = wallet.deep_fill(args)
    assert filled["command"] == "echo hunter2-very-secret" and filled["nested"] == ["hunter2-very-secret"]
    assert args["command"].startswith("echo {{")                # original left untouched
    assert wallet.mask("out: hunter2-very-secret") == "out: [wallet:DB_PASSWORD]"
    with pytest.raises(wallet.WalletError):
        wallet.fill("{{wallet:NOPE}}")


def test_approval_card_and_agent_note(wallet):
    wallet.put("GH_DEPLOY_TOKEN", "ghp_abcdefghijklmnop")
    hit = wallet.approval_hit(["GH_DEPLOY_TOKEN", "MISSING"], "run_command")
    assert hit["hard"] and "MISSING" in hit["reason"]
    assert "{{wallet:GH_DEPLOY_TOKEN}}" in wallet.agent_note()


def test_permissions_gate_flags_wallet_use(wallet):
    from core import permissions
    wallet.put("API_TOKEN_X", "tok-1234567890")
    hit = permissions.classify("write_file", {"path": ".env", "content": "X={{wallet:API_TOKEN_X}}"})
    assert hit and "Wallet" in hit["label"]

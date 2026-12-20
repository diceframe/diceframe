"""Tests for strict loopback first-run password onboarding and custom/GitHub model mirrors."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.memory.model_catalog import LocalModelManager, ModelCatalogError, _trusted_download_host
from src.tts.local_models import (
    LocalTtsModelError,
    _trusted_model_source,
    validate_custom_kokoro_source,
)
from src.webui.access_password import hash_access_password, verify_access_password
from src.webui.first_run_setup import FirstRunSetupService, is_strict_loopback_request


def _fake_request(
    *,
    remote: str = "127.0.0.1",
    host: str = "127.0.0.1:18000",
    headers: dict[str, str] | None = None,
) -> Any:
    hdrs = {"Host": host, **(headers or {})}
    return SimpleNamespace(remote=remote, host=host, headers=hdrs)


class TestStrictLoopbackFirstRunSetup:
    def test_accepts_direct_loopback_and_rejects_remote_proxy_and_dns_rebinding(self) -> None:
        assert is_strict_loopback_request(_fake_request(remote="127.0.0.1", host="127.0.0.1:18000")) is True
        assert is_strict_loopback_request(_fake_request(remote="::1", host="localhost:18000")) is True
        assert is_strict_loopback_request(_fake_request(remote="::1", host="[::1]:18000")) is True

        # Non-loopback IP rejected
        assert is_strict_loopback_request(_fake_request(remote="192.168.1.25", host="127.0.0.1:18000")) is False
        # Reverse-proxy / tunnel forwarding headers rejected even when TCP remote is 127.0.0.1
        for header in ("X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP", "X-Forwarded-Host"):
            assert is_strict_loopback_request(
                _fake_request(remote="127.0.0.1", host="127.0.0.1:18000", headers={header: "203.0.113.5"})
            ) is False
        # DNS rebinding Host header rejected
        assert is_strict_loopback_request(_fake_request(remote="127.0.0.1", host="evil.example.com:18000")) is False

    def test_setup_completes_once_updates_hash_and_deletes_token_file(self, tmp_path: Path) -> None:
        initial = "initial-auto-secret-123"
        token_file = tmp_path / "access_token.txt"
        token_file.write_text(initial + "\n", encoding="utf-8")
        state: dict[str, Any] = {"access_token": hash_access_password(initial)}
        saved = {"count": 0}
        svc = FirstRunSetupService(
            config_state=state,
            save_config=lambda: saved.__setitem__("count", saved["count"] + 1),
            data_dir=tmp_path,
            environ={},
        )
        req = _fake_request()
        assert svc.is_eligible(req) is True

        # Short password rejected without completing setup
        ok, code = svc.complete_setup(req, "123")
        assert ok is False
        assert code == "password_too_short"
        assert svc.is_eligible(req) is True

        # Valid password completes setup once and deletes initial token file
        ok, code = svc.complete_setup(req, "my-new-pass-2026")
        assert ok is True
        assert code == ""
        assert saved["count"] == 1
        assert state["first_run_setup_completed"] is True
        assert verify_access_password("my-new-pass-2026", state["access_token"]) is True
        assert not token_file.exists()
        assert svc.is_eligible(req) is False

        # Second attempt is rejected
        ok2, code2 = svc.complete_setup(req, "hijack-pass-999")
        assert ok2 is False
        assert code2 == "first_run_setup_unavailable"

    def test_ineligible_when_env_password_or_providers_already_exist(self, tmp_path: Path) -> None:
        initial = "initial-auto-secret-123"
        (tmp_path / "access_token.txt").write_text(initial + "\n", encoding="utf-8")
        req = _fake_request()

        svc_env = FirstRunSetupService(
            config_state={"access_token": hash_access_password(initial)},
            save_config=lambda: None,
            data_dir=tmp_path,
            environ={"TRPG_ACCESS_TOKEN": "env-password"},
        )
        assert svc_env.is_eligible(req) is False

        svc_configured = FirstRunSetupService(
            config_state={"access_token": hash_access_password(initial), "ai_providers": [{"id": "deepseek"}]},
            save_config=lambda: None,
            data_dir=tmp_path,
            environ={},
        )
        assert svc_configured.is_eligible(req) is False


class TestModelMirrorsAndCustomSources:
    def test_trusted_hosts_include_github_releases(self) -> None:
        assert _trusted_download_host("github.com") is True
        assert _trusted_download_host("objects.githubusercontent.com") is True
        assert _trusted_model_source("github.com") is True
        assert _trusted_model_source("release-assets.githubusercontent.com") is True

    def test_embedding_manager_prepends_custom_mirror_and_expands_github_mirrors(self, tmp_path: Path) -> None:
        class FakeMirrorManager:
            def enabled(self) -> list[dict[str, Any]]:
                return [{"id": "ghproxy", "raw_prefix": "https://mirror.test/", "clone_prefix": "https://mirror.test/"}]

            def mirror_github_url(self, url: str, mirror: dict[str, Any]) -> str:
                return f"{mirror['clone_prefix']}{url}"

        mgr = LocalModelManager(
            tmp_path / "models",
            mirror_manager=FakeMirrorManager(),
        )
        item = {
            "path": "model.onnx",
            "url": "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/main/onnx/model_quantized.onnx",
            "mirrors": [
                "https://github.com/diceframe/diceframe-models/releases/download/models-v1/model.onnx",
            ],
        }
        sources = mgr._candidate_sources(item, "https://my-hf.example.com")
        urls = [u for u, _ in sources]
        assert urls[0] == "https://my-hf.example.com/Xenova/bge-small-zh-v1.5/resolve/main/onnx/model_quantized.onnx"
        assert urls[1] == "https://my-hf.example.com/model.onnx"
        assert "https://mirror.test/https://github.com/diceframe/diceframe-models/releases/download/models-v1/model.onnx" in urls

    def test_custom_mirror_validation_rejects_non_https_public_hosts(self, tmp_path: Path) -> None:
        assert validate_custom_kokoro_source("https://mirror.example.com/kokoro/") == "https://mirror.example.com/kokoro"
        assert validate_custom_kokoro_source("http://127.0.0.1:8080/kokoro") == "http://127.0.0.1:8080/kokoro"
        with pytest.raises(LocalTtsModelError):
            validate_custom_kokoro_source("http://public-unencrypted.example.com/kokoro")
        with pytest.raises(LocalTtsModelError):
            validate_custom_kokoro_source("file:///etc/passwd")

        mgr = LocalModelManager(tmp_path / "models")
        with pytest.raises(ModelCatalogError):
            # Trigger validation synchronously through helper via install on unknown/custom check
            from src.memory.model_catalog import _validate_custom_mirror_url
            _validate_custom_mirror_url("http://evil.example.com/mirror")

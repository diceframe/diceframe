"""Runtime configuration precedence and persistence contracts."""

from __future__ import annotations

import json

from src.ai_providers import provider_secret_key
from src.assistant_agent_limits import DEFAULT_ASSISTANT_AGENT_MAX_TOKENS
from src.webui.runtime_config import ConfigStore, RuntimePaths


def _store(tmp_path, environ=None):
    environment = dict(environ or {})
    paths = RuntimePaths.from_root(tmp_path, environment)
    return ConfigStore(paths, environment), paths


def test_agent_token_budget_is_independent_and_roundtrips(tmp_path):
    from src.webui.config_update import prepare_config_update

    store, _ = _store(tmp_path)
    initial = store.load()
    assert initial.state["text_gen_max_tokens"] == 16384
    assert initial.state["assistant_agent_max_tokens"] == DEFAULT_ASSISTANT_AGENT_MAX_TOKENS
    prepared = prepare_config_update(initial.state, {
        "text_gen_max_tokens": 2048, "assistant_agent_max_tokens": 12288,
    })
    assert not prepared.error
    store.save(prepared.state)
    restored = store.load()
    assert restored.state["text_gen_max_tokens"] == 2048
    assert restored.state["assistant_agent_max_tokens"] == 12288
    assert store.public_view(restored)["assistant_agent_max_tokens"] == 12288


def test_legacy_text_budget_migrates_once_and_remains_editable(tmp_path):
    from src.webui.config_update import prepare_config_update

    store, paths = _store(tmp_path)
    paths.data_dir.mkdir(parents=True)
    paths.config_file.write_text(
        json.dumps({"text_gen_max_tokens": 2048, "generation_defaults_version": 6}), encoding="utf-8",
    )

    runtime = store.load()

    assert runtime.state["text_gen_max_tokens"] == 16384
    assert store.public_view(runtime)["text_gen_max_tokens"] == 16384
    assert runtime.generation_defaults_migrated is True
    # Startup persists the migrated state before constructing model services.
    store.save(runtime.state)
    persisted = json.loads(paths.config_file.read_text(encoding="utf-8"))
    assert persisted["text_gen_max_tokens"] == 16384
    assert persisted["generation_defaults_version"] == 8
    assert store.load().generation_defaults_migrated is False

    prepared = prepare_config_update(runtime.state, {"text_gen_max_tokens": 8192})
    assert not prepared.error
    store.save(prepared.state)
    assert store.load().state["text_gen_max_tokens"] == 8192


def test_legacy_text_budget_upgrade_preserves_explicit_environment_override(tmp_path):
    store, paths = _store(tmp_path, {"TRPG_TEXT_GEN_MAX_TOKENS": "8192"})
    paths.data_dir.mkdir(parents=True)
    paths.config_file.write_text(
        json.dumps({"text_gen_max_tokens": 2048, "generation_defaults_version": 6}), encoding="utf-8",
    )

    runtime = store.load()

    assert runtime.generation_defaults_migrated is True
    assert runtime.state["generation_defaults_version"] == 8
    assert runtime.state["text_gen_max_tokens"] == 8192
    store.save(runtime.state)
    assert store.load().state["text_gen_max_tokens"] == 8192


def test_legacy_agent_reply_budget_migrates_once_without_touching_explicit_choices(tmp_path):
    """旧默认 4096 只够 reasoning，必须升一次；用户选过的其它档位不得被覆盖。"""
    from src.assistant_agent_limits import DEFAULT_ASSISTANT_AGENT_MAX_TOKENS

    legacy_store, legacy_paths = _store(tmp_path / "legacy")
    legacy_paths.data_dir.mkdir(parents=True)
    legacy_paths.config_file.write_text(json.dumps({
        "assistant_agent_max_tokens": 4096, "generation_defaults_version": 7,
    }), encoding="utf-8")
    runtime = legacy_store.load()
    assert runtime.state["assistant_agent_max_tokens"] == DEFAULT_ASSISTANT_AGENT_MAX_TOKENS
    legacy_store.save(runtime.state)
    persisted = json.loads(legacy_paths.config_file.read_text(encoding="utf-8"))
    assert persisted["assistant_agent_max_tokens"] == DEFAULT_ASSISTANT_AGENT_MAX_TOKENS
    assert persisted["generation_defaults_version"] == 8

    # 版本已记录后不再改动：这只会发生一次。
    persisted["assistant_agent_max_tokens"] = 4096
    legacy_paths.config_file.write_text(json.dumps(persisted), encoding="utf-8")
    assert legacy_store.load().state["assistant_agent_max_tokens"] == 4096

    explicit_store, explicit_paths = _store(tmp_path / "explicit")
    explicit_paths.data_dir.mkdir(parents=True)
    explicit_paths.config_file.write_text(json.dumps({
        "assistant_agent_max_tokens": 2048, "generation_defaults_version": 7,
    }), encoding="utf-8")
    assert explicit_store.load().state["assistant_agent_max_tokens"] == 2048

    # 从未写过该键：不往配置里新写字段，读取时直接拿到新默认。
    fresh_store, fresh_paths = _store(tmp_path / "fresh")
    assert fresh_store.load().state["assistant_agent_max_tokens"] == DEFAULT_ASSISTANT_AGENT_MAX_TOKENS
    assert not fresh_paths.config_file.exists() or \
        "assistant_agent_max_tokens" not in json.loads(
            fresh_paths.config_file.read_text(encoding="utf-8"))


def test_image_prompt_reuse_defaults_on_but_preserves_explicit_off(tmp_path):
    default_store, _ = _store(tmp_path / "default")
    assert default_store.load().state["imagegen_auto_use_manual_prompt"] is True

    explicit_store, explicit_paths = _store(tmp_path / "explicit")
    explicit_paths.data_dir.mkdir(parents=True)
    explicit_paths.config_file.write_text(
        json.dumps({"imagegen_auto_use_manual_prompt": False}), encoding="utf-8",
    )
    assert explicit_store.load().state["imagegen_auto_use_manual_prompt"] is False


def test_web_listen_topology_reads_env_and_config(tmp_path):
    """多地址与附加 HTTP/HTTPS 端口：env 优先，且不改变 TRPG_WEB_HOST 语义。"""

    store, paths = _store(
        tmp_path,
        {
            "TRPG_WEB_PORT": "19001",
            "TRPG_WEB_HOST": "0.0.0.0",
            "TRPG_WEB_HOSTS": "::,127.0.0.1,",
            "TRPG_WEB_HTTP_PORT": "19080",
            "TRPG_WEB_HTTPS_PORT": "not-a-port",
        },
    )
    paths.data_dir.mkdir(parents=True)
    paths.config_file.write_text(
        json.dumps({"web_hosts": "10.0.0.9", "web_http_port": 9000, "web_https_port": 9443}),
        encoding="utf-8",
    )

    runtime = store.load()

    # env 覆盖配置：hosts 为主地址 + 追加地址；非法 https 端口被忽略。
    assert runtime.host == "0.0.0.0"
    assert runtime.hosts == ("0.0.0.0", "::", "127.0.0.1")
    assert runtime.http_port == 19080
    assert runtime.https_port is None
    assert runtime.state["web_hosts"] == "0.0.0.0,::,127.0.0.1"
    assert runtime.state["web_http_port"] == 19080
    assert runtime.state["web_https_port"] == ""


def test_web_listen_topology_falls_back_to_saved_config(tmp_path):
    store, paths = _store(tmp_path)
    paths.data_dir.mkdir(parents=True)
    paths.config_file.write_text(
        json.dumps(
            {
                "web_host": "127.0.0.1",
                "web_hosts": "10.0.0.9",
                "web_http_port": 9000,
                "web_https_port": 9443,
            }
        ),
        encoding="utf-8",
    )

    runtime = store.load()

    assert runtime.hosts == ("127.0.0.1", "10.0.0.9")
    assert runtime.http_port == 9000
    assert runtime.https_port == 9443


def test_invalid_extra_ports_warn_instead_of_disappearing(tmp_path, caplog):
    """非法端口必须在读取配置时就告警：planner 只拿到 None，看不到原始值。"""

    store, _paths = _store(
        tmp_path, {"TRPG_WEB_HTTP_PORT": "abc", "TRPG_WEB_HTTPS_PORT": "70000"}
    )

    with caplog.at_level("WARNING"):
        runtime = store.load()

    assert runtime.http_port is None
    assert runtime.https_port is None
    messages = [record.getMessage() for record in caplog.records]
    assert any("TRPG_WEB_HTTP_PORT='abc'" in message for message in messages)
    assert any("TRPG_WEB_HTTPS_PORT='70000'" in message for message in messages)


def test_internal_loopback_follows_ipv6_only_listen_addresses(tmp_path):
    """纯 IPv6 监听时插件 API 基址要指向 [::1]，否则插件连不上。"""

    ipv4_store, _paths = _store(tmp_path / "v4", {"TRPG_WEB_HOST": "0.0.0.0"})
    assert ipv4_store.load().transport.endpoint.url() == "http://127.0.0.1:18000"

    ipv6_store, _paths = _store(
        tmp_path / "v6", {"TRPG_WEB_HOST": "::", "TRPG_WEB_PORT": "19001"}
    )
    assert ipv6_store.load().transport.endpoint.url() == "http://[::1]:19001"


def test_legacy_ai_environment_and_files_are_ignored_but_web_env_has_priority(tmp_path):
    store, paths = _store(
        tmp_path,
        {
            "TRPG_DATA_DIR": str(tmp_path / "runtime-data"),
            "TRPG_LLM_API_KEY": "env-key",
            "TRPG_LLM_BASE_URL": "https://env.example/v1",
            "TRPG_WEB_PORT": "19001",
            "TRPG_WEB_CORS_ORIGINS": "https://ui.example",
        },
    )
    paths.data_dir.mkdir(parents=True)
    paths.config_file.write_text(
        json.dumps(
            {
                "base_url": "https://config.example/v1",
                "web_port": 18000,
                "web_cors_origins": "https://ignored.example",
            }
        ),
        encoding="utf-8",
    )
    paths.secrets_file.write_text(
        json.dumps({"api_key": "secret-key"}),
        encoding="utf-8",
    )

    runtime = store.load()

    assert "api_key" not in runtime.state
    assert "base_url" not in runtime.state
    assert runtime.state["ai_providers"] == []
    assert json.loads(paths.secrets_file.read_text(encoding="utf-8"))["api_key"] == "secret-key"
    assert runtime.port == 19001
    assert runtime.state["web_port"] == 19001
    assert runtime.cors_origins == frozenset({"https://ui.example"})
    assert runtime.state["web_cors_origins"] == "https://ui.example"


def test_save_splits_public_and_provider_secrets(tmp_path):
    store, paths = _store(tmp_path)
    runtime = store.load()
    secret_key = provider_secret_key("custom")
    runtime.state.update(
        {
            "model": "example-model",
            "api_key": "sk-main",
            secret_key: "sk-provider",
            "qq_bot_running": True,
        }
    )

    store.save(runtime.state)

    public = json.loads(paths.config_file.read_text(encoding="utf-8"))
    secrets = json.loads(paths.secrets_file.read_text(encoding="utf-8"))
    assert public["model"] == "example-model"
    assert "api_key" not in public
    assert secret_key not in public
    assert "qq_bot_running" not in public
    assert "api_key" not in secrets
    assert secrets[secret_key] == "sk-provider"


def test_environment_access_password_is_not_persisted(tmp_path):
    store, paths = _store(tmp_path, {"TRPG_ACCESS_TOKEN": "owner-password"})
    runtime = store.load()

    store.save(runtime.state)

    if paths.secrets_file.exists():
        secrets = json.loads(paths.secrets_file.read_text(encoding="utf-8"))
        assert "access_token" not in secrets


def test_invalid_json_is_quarantined(tmp_path):
    store, paths = _store(tmp_path)
    paths.data_dir.mkdir(parents=True)
    paths.config_file.write_text("{invalid", encoding="utf-8")

    runtime = store.load()

    assert runtime.saved["generation_defaults_version"] >= 1
    assert not paths.config_file.exists()
    backups = list(paths.data_dir.glob("config.corrupt-*.json"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{invalid"


def test_public_view_masks_secrets_and_reports_sources(tmp_path):
    store, _paths = _store(
        tmp_path,
        {
            "TRPG_BOT_TOKEN": "bot-secret",
            "HTTPS_PROXY": "http://user:password@proxy.example:8080",
        },
    )
    runtime = store.load()
    runtime.state["ai_providers"] = [{"id": "local", "name": "Local", "base_url": "http://localhost:8000/v1"}]
    runtime.state[provider_secret_key("local")] = "sk-12345678"
    runtime.state["api_key"] = "unsupported-secret"

    public = store.public_view(runtime)

    assert "api_key" not in public
    assert public["ai_providers"][0]["api_key"] == {"configured": True, "masked": "***5678"}
    assert public["bot_token_source"] == "env"
    assert public["proxy_source"] == "env"
    assert "password" not in public["proxy_url"]

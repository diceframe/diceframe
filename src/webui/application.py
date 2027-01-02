"""aiohttp application factory and route composition."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
import secrets
from typing import Any

from aiohttp import web

from src.content.prompt_overrides import configure_prompt_override_dir
from src.mcp.tokens import McpTokenStore
from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
from src.version import __version__
from src.web_transport import ServerTransport
from src.webui.abuse_guard import (
    ABUSE_GUARD_KEY,
    AbuseGuard,
    abuse_guard_middleware,
    write_per_ip_limit_from_env,
)
from src.webui.connection_pool import ConnectionPool
from src.webui.cors import cors_middleware, cors_response_prepare
from src.webui.errors import error_code_middleware
from src.webui.request_language import request_language_middleware
from src.webui.access_control import MCP_TOKENS_KEY
from src.webui.device_tokens import DEVICE_TOKENS_KEY, DeviceTokenStore
from src.webui.first_run_setup import FIRST_RUN_SETUP_KEY, FirstRunSetupService
from src.webui.login_audit import LOGIN_AUDIT_KEY, LoginAuditStore
from src.webui.pairing import PairingService
from src.webui.server_identity import SERVER_IDENTITY_KEY, ServerIdentityStore
from src.webui.routes.adventures import register_adventures
from src.webui.routes.announcements import register_announcements
from src.webui.routes.asr import register_asr
from src.webui.routes.assistant import register_assistant
from src.webui.routes.auth import register_auth
from src.webui.routes.avatars import register_avatars
from src.webui.routes.social_phone import register_social_phone_routes
from src.webui.routes.stage_assets import register_stage_assets_routes
from src.webui.routes.bot import register_bot
from src.webui.routes.character_cards import register_character_cards
from src.webui.routes.content import register_content
from src.webui.routes.handoff import RESTORE_CONFIG_RELOADER_KEY, register_handoff
from src.webui.restore_admission import RESTORE_DATA_DIR_KEY, restore_admission_middleware
from src.webui.routes.content_review import register as register_content_review
from src.webui.routes.creator import register_creator
from src.webui.routes.foundry import register_foundry
from src.webui.routes.mcp import register_mcp
from src.webui.routes.games import register_games
from src.webui.routes.guest_relay import register_guest_relay
from src.webui.routes.generated_images import register_generated_images
from src.webui.routes.embedding_models import register_embedding_models
from src.webui.routes.generation import register_generation
from src.webui.routes.honors import HONORS_SERVICE_KEY, register_honors
from src.webui.routes.hub import register_hub
from src.webui.routes.importer import register_importer
from src.webui.routes.workbench import register_workbench
from src.webui.routes.launcher import LAUNCHER_DATA_DIR_KEY, register_launcher
from src.webui.routes.legal import register_legal
from src.webui.routes.lorebooks import register_lorebooks
from src.webui.routes.maps import register_maps
from src.webui.routes.memory import register_memory
from src.webui.routes.modules import register_modules
from src.webui.routes.pages import add_response_security_headers, register_pages
from src.webui.routes.pairing import PAIRING_SERVICE_KEY, register_pairing
from src.webui.routes.plugins import register_plugins
from src.webui.routes.rules import register_rules
from src.webui.routes.ruleset_workbench import register_ruleset_workbench
from src.webui.routes.tactical_scene import register_tactical_scene
from src.webui.routes.scene_images import register_scene_images
from src.webui.routes.security import register_security
from src.webui.routes.speech import register_speech
from src.webui.routes.sse import register_sse
from src.webui.routes.system import register_system
from src.town.service import TOWN_SERVICE_KEY, TownService
from src.webui.routes.town import register_town
from src.webui.routes.tunnel import register_tunnel
from src.webui.routes.updater import register_updater
from src.webui.routes.ui_bundles import UI_BUNDLE_MANAGER_KEY, UI_BUNDLE_REMOTE_KEY, register_ui_bundles
from src.webui.routes.ui_actions import register_ui_actions
from src.webui.services.system import NoReleaseError, fetch_ui_release_with_mirrors, is_newer_version
from src.webui.services.ui_bundles import MAX_UI_BUNDLE_BYTES, UiBundleManager, UiBundleRemoteUpdater
from src.webui.routes.worlds import register_worlds
from src.webui.services.honors import HonorsService
from src.webui.services.security import SecurityTransportService
from src.webui.session import SessionManager, session_middleware
from src.webui.update_admission import update_admission
from src.webui.run_write_admission import run_write_admission
from src.webui.sse_ticket import SseTicketStore


Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
LifecycleHandler = Callable[[web.Application], Awaitable[None]]


@dataclass(frozen=True)
class ApplicationDependencies:
    data_dir: Path
    static_v2_dir: Path
    cors_origins: frozenset[str]
    transport: ServerTransport
    config_state: dict[str, Any]
    save_config: Callable[[], None]
    on_startup: LifecycleHandler
    on_cleanup: LifecycleHandler
    auth_middleware: Any
    config_get: Handler
    config_post: Handler
    bot_token_post: Handler
    provider_models_post: Handler
    test_connection: Handler
    test_embedding: Handler
    activate_local_embedding: Handler
    test_proxy: Handler
    host_data_dir: Path | None = None
    reload_config: Callable[[], None] | None = None


def create_app(dependencies: ApplicationDependencies) -> web.Application:
    """Construct a complete WebUI application without starting a listener."""
    application = web.Application(
        client_max_size=max(MAX_PLUGIN_PACKAGE_BYTES, MAX_UI_BUNDLE_BYTES) + 1024 * 1024
    )
    application.on_startup.append(dependencies.on_startup)
    application.on_cleanup.append(dependencies.on_cleanup)
    application.middlewares.append(cors_middleware)
    # 最外层之一：让内层所有处理（含错误出口）都能读到请求语言。
    application.middlewares.append(request_language_middleware)
    application.middlewares.append(update_admission)
    application.on_response_prepare.append(cors_response_prepare)
    application.middlewares.append(session_middleware)
    application.middlewares.append(abuse_guard_middleware)
    application.middlewares.append(dependencies.auth_middleware)
    application.middlewares.append(error_code_middleware)
    application.middlewares.append(restore_admission_middleware)
    application.middlewares.append(run_write_admission)
    application.on_response_prepare.append(add_response_security_headers)
    application["_config_reload_lock"] = asyncio.Lock()
    host_data = dependencies.host_data_dir or dependencies.data_dir
    application["session_manager"] = SessionManager(host_data)
    application[ABUSE_GUARD_KEY] = AbuseGuard(write_per_ip_limit=write_per_ip_limit_from_env())
    application[LOGIN_AUDIT_KEY] = LoginAuditStore(host_data)
    application[DEVICE_TOKENS_KEY] = DeviceTokenStore(host_data)
    application[MCP_TOKENS_KEY] = McpTokenStore(host_data)
    application[SERVER_IDENTITY_KEY] = ServerIdentityStore(host_data)
    application[PAIRING_SERVICE_KEY] = PairingService(
        application[DEVICE_TOKENS_KEY],
        audit=application[LOGIN_AUDIT_KEY],
    )
    application["connection_pool"] = ConnectionPool()
    application["sse_tickets"] = SseTicketStore()
    application["static_v2_dir"] = dependencies.static_v2_dir
    application["cors_origins"] = dependencies.cors_origins
    application["runtime_control"] = {
        "boot_id": secrets.token_hex(8),
        "restart_requested": False,
        # 便携版启动器经握手要求停止（更新切换前）：清理之后不再 execv。
        "stop_requested": False,
        "restart_task": None,
    }
    application[LAUNCHER_DATA_DIR_KEY] = Path(host_data)
    application[RESTORE_DATA_DIR_KEY] = Path(dependencies.data_dir)
    if dependencies.reload_config is not None:
        application[RESTORE_CONFIG_RELOADER_KEY] = dependencies.reload_config
    configure_prompt_override_dir(Path(dependencies.data_dir) / "prompts_override")
    application["web_transport"] = dependencies.transport
    application["config_state"] = dependencies.config_state
    application[FIRST_RUN_SETUP_KEY] = FirstRunSetupService(
        config_state=dependencies.config_state,
        save_config=dependencies.save_config,
        data_dir=Path(host_data),
    )
    application["security_transport"] = SecurityTransportService(
        dependencies.config_state,
        dependencies.save_config,
        host_data,
        dependencies.transport,
    )
    application[HONORS_SERVICE_KEY] = HonorsService(host_data)
    application[TOWN_SERVICE_KEY] = TownService(dependencies.data_dir, dependencies.config_state)
    ui_bundle_manager = UiBundleManager(
        Path(host_data),
        Path(dependencies.static_v2_dir).parent / "static-v3",
        app_version=__version__,
    )
    ui_bundle_manager.reconcile_app_version()
    application[UI_BUNDLE_MANAGER_KEY] = ui_bundle_manager
    application[UI_BUNDLE_REMOTE_KEY] = UiBundleRemoteUpdater(
        ui_bundle_manager,
        config_state=lambda: dependencies.config_state,
        fetch_release=fetch_ui_release_with_mirrors,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
        proxy_url=lambda: str(dependencies.config_state.get("proxy_url") or ""),
    )
    register_routes(application, dependencies)
    return application


def register_routes(
    application: web.Application,
    dependencies: ApplicationDependencies,
) -> None:
    """Register all HTTP routes by owning domain."""
    register_pages(application)
    register_auth(application)
    register_pairing(application)
    register_games(application)
    register_bot(application)
    register_plugins(application)
    register_security(application)
    register_announcements(application)
    register_hub(application)
    register_honors(application)
    register_legal(application)
    register_assistant(application)
    register_tunnel(application)
    register_town(application)
    register_system(application)
    register_updater(application)
    register_ui_bundles(application)
    register_launcher(application)
    register_ui_actions(application)
    register_speech(application)
    register_asr(application)
    register_generated_images(application)
    register_embedding_models(application, dependencies.activate_local_embedding)
    register_worlds(application)
    register_lorebooks(application)
    register_rules(application)
    register_ruleset_workbench(application)
    register_adventures(application)
    register_modules(application)
    register_importer(application, data_dir=dependencies.data_dir)
    register_workbench(application, data_dir=dependencies.data_dir)
    register_character_cards(application)
    register_content(application)
    register_handoff(application, data_dir=dependencies.data_dir)
    register_creator(application)
    register_mcp(application)
    register_content_review(application)
    register_avatars(application)
    register_social_phone_routes(application)
    register_stage_assets_routes(application)
    register_scene_images(application)
    register_maps(application)
    register_tactical_scene(application)
    register_foundry(application)
    application.router.add_get("/api/config", dependencies.config_get)
    application.router.add_post("/api/config", dependencies.config_post)
    application.router.add_post(
        "/api/config/bot-token", dependencies.bot_token_post
    )
    application.router.add_post(
        "/api/config/providers/models", dependencies.provider_models_post
    )
    application.router.add_post(
        "/api/test-connection", dependencies.test_connection
    )
    application.router.add_post("/api/test-embedding", dependencies.test_embedding)
    application.router.add_post("/api/test-proxy", dependencies.test_proxy)
    register_generation(application)
    register_guest_relay(application)
    register_sse(application)
    register_memory(application)

"""WebAPI delegates for avatars, standing portraits and generated images."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class ImageAssetApiMixin:
    def save_avatar_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        return self._avatars.save_upload(file_data, file_name)

    def avatar_file(self, asset_id: str) -> Path | None:
        return self._avatars.file(asset_id)

    def list_user_avatars(self) -> dict[str, Any]:
        return self._avatars.list_user_avatars()

    def delete_avatar(self, asset_id: str) -> dict[str, Any]:
        return self._avatars.delete(asset_id)

    # GAL P8：立绘资产（透明保留、content-addressed，见 standing_portraits）。
    def save_standing_portrait_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        return self._standing_portraits.save_upload(file_data, file_name)

    def standing_portrait_file(self, asset_id: str) -> Path | None:
        return self._standing_portraits.file(asset_id)

    def delete_standing_portrait(self, asset_id: str) -> dict[str, Any]:
        return self._standing_portraits.delete(asset_id)

    async def generate_standing_portrait(
        self,
        *,
        prompt: str,
        owner_id: str = "",
        style: str = "",
        reference_asset_id: str = "",
        emotion: str = "",
        tolerance: int = 42,
        feather: int = 2,
        remove_bg: bool = True,
        preview_only: bool = False,
    ) -> dict[str, Any]:
        return await self._standing_portraits.generate(
            prompt=prompt,
            imagegen=self._imagegen,
            owner_id=owner_id,
            style=style,
            reference_asset_id=reference_asset_id,
            emotion=emotion,
            tolerance=tolerance,
            feather=feather,
            remove_bg=remove_bg,
            preview_only=preview_only,
            extra_reference_lookups=(self.avatar_file, self.generated_image_file),
        )

    def image_generation_status(self) -> dict[str, Any]:
        return self._generated_images.public_config()

    async def optimize_image_prompt(self, **request: Any) -> dict[str, Any]:
        return await self._generated_images.optimize_prompt(**request)

    def storyboard_draft(self, game_key: str, user_id: str, round_number: int = 0) -> dict[str, Any]:
        return self._generated_images.storyboard_draft(game_key, user_id, round_number)

    async def analyze_storyboard(self, game_key: str, user_id: str, round_number: int = 0, panel_count: int | None = None) -> dict[str, Any]:
        return await self._generated_images.analyze_storyboard(game_key, user_id, round_number, panel_count)

    def preview_image_prompt(self, game_key: str, user_id: str, prompt: str, panels: Any = None) -> dict[str, Any]:
        return self._generated_images.preview_prompt(game_key, user_id, prompt, panels)

    async def generate_generated_image(self, **request: Any) -> dict[str, Any]:
        return await self._generated_images.generate_image(**request)

    async def generate_current_round_image(
        self, game_key: str, user_id: str, prompt: str, round_number: int,
        panels: Any = None, use_avatar_references: bool = False,
        panel_count: int | None = None,
        combine_avatar_references: bool = True,
    ) -> dict[str, Any]:
        return await self._generated_images.generate_current_round(
            game_key, user_id, prompt, round_number, panels, use_avatar_references, panel_count,
            combine_avatar_references,
        )

    def list_game_generated_images(
        self, game_key: str, user_id: str, *, purpose: str = "", viewer_is_gm: bool = False,
    ) -> list[dict[str, Any]]:
        return self._generated_images.list_game_images(
            game_key, user_id, purpose=purpose, viewer_is_gm=viewer_is_gm,
        )

    async def use_generated_image_as_map_background(
        self, game_key: str, user_id: str, asset_id: str,
    ) -> dict[str, Any]:
        return await self._generated_images.use_as_map_background(
            game_key, user_id, asset_id,
        )

    def generated_image_file(self, asset_id: str) -> Path | None:
        return self._generated_images.image_file(asset_id)

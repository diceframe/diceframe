"""Cross-Save Personal Asset Library & Community `.zip` Asset Pack Manager for DiceFrame Worlds (/town).

Allows players and creators to expand buildings, props, terrain, and characters once and reuse
them across ALL towns and seeded procedural maps:
- Personal Asset Library: `data/towns/asset_library/library.json` + `items/<id>.png`
- Community Asset Packs (`.zip` with `pack.json`): safely validated, unzipped into
  `data/towns/asset_library/packs/<pack_id>/` with strict path-traversal & size limits
- One-click Export of personal assets into a shareable standard `.zip` pack!

Zero runtime CJK literals: all UI copy lives in frontend copy.ts.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import secrets
import time
from typing import Any
import zipfile

from PIL import Image

from .chromakey import process_single_prop_greenscreen

VALID_LIBRARY_CATEGORIES = frozenset({"building", "prop", "terrain", "character"})
MAX_ZIP_BYTES = 32 * 1024 * 1024
MAX_ZIP_FILES = 64


class TownAssetLibrary:
    """Persistent cross-save asset vault and `.zip` asset pack manager."""

    def __init__(self, data_dir: Path) -> None:
        self.root = Path(data_dir) / "towns" / "asset_library"
        self.items_dir = self.root / "items"
        self.packs_dir = self.root / "packs"
        self.index_file = self.root / "library.json"
        self.items_dir.mkdir(parents=True, exist_ok=True)
        self.packs_dir.mkdir(parents=True, exist_ok=True)

    def _load_index(self) -> dict[str, Any]:
        if not self.index_file.is_file():
            return {"items": [], "packs": []}
        try:
            data = json.loads(self.index_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("items", [])
                data.setdefault("packs", [])
                return data
        except Exception:
            pass
        return {"items": [], "packs": []}

    def _save_index(self, data: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_all(self) -> dict[str, Any]:
        idx = self._load_index()
        return {
            "ok": True,
            "items": list(idx.get("items") or []),
            "packs": list(idx.get("packs") or []),
        }

    def add_item(
        self,
        *,
        category: str,
        name: str,
        raw_bytes: bytes,
        prop_kind: str = "",
        indoor: bool = True,
        is_night_light: bool = False,
        style_tag: str = "",
    ) -> dict[str, Any]:
        clean_cat = str(category or "prop").strip().lower()
        if clean_cat not in VALID_LIBRARY_CATEGORIES:
            return {"ok": False, "code": "invalid_asset_category"}
        if not raw_bytes or len(raw_bytes) > 12 * 1024 * 1024:
            return {"ok": False, "code": "invalid_image_size"}

        try:
            if clean_cat in {"building", "prop"}:
                png_bytes = process_single_prop_greenscreen(raw_bytes, max_side=768)
            else:
                im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
                im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, format="PNG")
                png_bytes = buf.getvalue()
        except Exception:
            return {"ok": False, "code": "invalid_image_data"}

        item_id = f"lib-{clean_cat[:4]}-{secrets.token_hex(5)}"
        out_path = self.items_dir / f"{item_id}.png"
        out_path.write_bytes(png_bytes)

        entry = {
            "id": item_id,
            "category": clean_cat,
            "name": str(name or item_id).strip()[:44],
            "propKind": str(prop_kind or "").strip()[:24],
            "indoor": bool(indoor),
            "isNightLight": bool(is_night_light),
            "styleTag": str(style_tag or "").strip()[:40],
            "imageUrl": f"/api/town/library/files/{item_id}.png",
            "createdAt": int(time.time() * 1000),
        }
        idx = self._load_index()
        idx["items"].insert(0, entry)
        del idx["items"][160:]
        self._save_index(idx)
        return {"ok": True, "item": entry}

    def delete_item(self, item_id: str) -> dict[str, Any]:
        clean_id = "".join(ch for ch in str(item_id or "") if ch.isalnum() or ch in {"-", "_"})
        idx = self._load_index()
        before = len(idx["items"])
        idx["items"] = [it for it in idx["items"] if it.get("id") != clean_id]
        if len(idx["items"]) == before:
            return {"ok": False, "code": "asset_not_found"}
        self._save_index(idx)
        fp = self.items_dir / f"{clean_id}.png"
        if fp.is_file():
            fp.unlink(missing_ok=True)
        return {"ok": True}

    def get_item_file_path(self, filename: str) -> Path | None:
        clean = "".join(ch for ch in str(filename or "") if ch.isalnum() or ch in {"-", "_", "."})
        if not clean or "/" in clean or ".." in clean or not clean.endswith(".png"):
            return None
        path = (self.items_dir / clean).resolve()
        if self.items_dir.resolve() not in path.parents:
            return None
        return path if path.is_file() else None

    def get_building_paths(self) -> list[tuple[str, Path]]:
        idx = self._load_index()
        out: list[tuple[str, Path]] = []
        for it in idx.get("items") or []:
            if it.get("category") == "building" and it.get("id"):
                fp = self.items_dir / f"{it['id']}.png"
                if fp.is_file():
                    out.append((str(it.get("name") or it["id"]), fp))
        return out

    def import_pack_zip(self, zip_bytes: bytes) -> dict[str, Any]:
        """Safely validate & import a community `.zip` asset pack (`pack.json` + PNG folders)."""
        if not zip_bytes or len(zip_bytes) > MAX_ZIP_BYTES:
            return {"ok": False, "code": "invalid_pack_size"}
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except Exception:
            return {"ok": False, "code": "invalid_zip_archive"}

        with zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if not infos or len(infos) > MAX_ZIP_FILES:
                return {"ok": False, "code": "invalid_pack_file_count"}

            pack_meta: dict[str, Any] = {}
            max_meta_bytes = 256 * 1024
            max_entry_bytes = 10 * 1024 * 1024
            max_total_uncompressed = 64 * 1024 * 1024
            total_uncompressed = 0

            def _safe_read_entry(zinfo: zipfile.ZipInfo, limit: int) -> bytes | None:
                nonlocal total_uncompressed
                if zinfo.file_size > limit or (total_uncompressed + zinfo.file_size) > max_total_uncompressed:
                    return None
                with zf.open(zinfo, "r") as stream:
                    chunk = stream.read(limit + 1)
                if len(chunk) > limit or (total_uncompressed + len(chunk)) > max_total_uncompressed:
                    return None
                total_uncompressed += len(chunk)
                return chunk

            for info in infos:
                norm = info.filename.replace("\\", "/").lstrip("/")
                if ".." in norm.split("/"):
                    return {"ok": False, "code": "unsafe_zip_path"}
                if norm == "pack.json" or norm.endswith("/pack.json"):
                    try:
                        meta_raw = _safe_read_entry(info, max_meta_bytes)
                        if meta_raw:
                            parsed = json.loads(meta_raw.decode("utf-8"))
                            if isinstance(parsed, dict):
                                pack_meta = parsed
                    except Exception:
                        pass

            raw_pid = str(pack_meta.get("id") or f"pack-{secrets.token_hex(4)}")
            pack_id = "".join(ch for ch in raw_pid.lower() if ch.isalnum() or ch in {"-", "_"})[:32] or f"pack-{secrets.token_hex(4)}"
            pack_name = str(pack_meta.get("name") or pack_id).strip()[:48]
            pack_author = str(pack_meta.get("author") or "Community").strip()[:36]

            dest_root = (self.packs_dir / pack_id).resolve()
            if self.packs_dir.resolve() not in dest_root.parents:
                return {"ok": False, "code": "invalid_pack_id"}
            dest_root.mkdir(parents=True, exist_ok=True)

            counts = {"terrain": 0, "buildings": 0, "props": 0, "foliage": 0, "characters": 0}
            imported_items: list[dict[str, Any]] = []

            for info in infos:
                norm = info.filename.replace("\\", "/").lstrip("/")
                parts = [p for p in norm.split("/") if p]
                if not parts or not parts[-1].lower().endswith(".png"):
                    continue
                # Find recognized bucket folder anywhere in archive path
                bucket = next((p.lower() for p in parts[:-1] if p.lower() in counts), "")
                if not bucket:
                    continue
                fname = "".join(ch for ch in parts[-1] if ch.isalnum() or ch in {"-", "_", "."})[:64]
                if not fname.endswith(".png"):
                    continue
                raw = _safe_read_entry(info, max_entry_bytes)
                if not raw:
                    continue
                try:
                    im = Image.open(io.BytesIO(raw)).convert("RGBA")
                    buf = io.BytesIO()
                    im.save(buf, format="PNG")
                    clean_png = buf.getvalue()
                except Exception:
                    continue

                out_dir = dest_root / bucket
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / fname).write_bytes(clean_png)
                counts[bucket] += 1

                if bucket in {"buildings", "props"}:
                    added = self.add_item(
                        category="building" if bucket == "buildings" else "prop",
                        name=Path(fname).stem.replace("_", " ").title(),
                        raw_bytes=clean_png,
                        style_tag=pack_name,
                    )
                    if added.get("ok") and added.get("item"):
                        imported_items.append(added["item"])

            if sum(counts.values()) == 0:
                return {"ok": False, "code": "empty_asset_pack"}

            pack_summary = {
                "id": pack_id,
                "name": pack_name,
                "author": pack_author,
                "counts": counts,
                "importedAt": int(time.time() * 1000),
            }
            idx = self._load_index()
            idx["packs"] = [p for p in idx["packs"] if p.get("id") != pack_id]
            idx["packs"].insert(0, pack_summary)
            self._save_index(idx)
            return {"ok": True, "pack": pack_summary, "importedItems": imported_items}

    def export_personal_pack_zip(self, *, pack_name: str = "My Town Pack", author: str = "Creator") -> bytes:
        """Package the user's cross-save personal Asset Library into a shareable standard `.zip`."""
        idx = self._load_index()
        buf = io.BytesIO()
        pack_id = f"custom-{secrets.token_hex(3)}"
        manifest = {
            "id": pack_id,
            "name": str(pack_name or "My Town Pack").strip()[:48],
            "author": str(author or "Creator").strip()[:36],
            "version": "1.0",
        }
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("pack.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            for it in idx.get("items") or []:
                cat = str(it.get("category") or "prop")
                folder = "buildings" if cat == "building" else ("terrain" if cat == "terrain" else ("characters" if cat == "character" else "props"))
                fp = self.items_dir / f"{it.get('id', '')}.png"
                if fp.is_file():
                    safe_name = "".join(ch for ch in str(it.get("name") or it["id"]).lower().replace(" ", "_") if ch.isalnum() or ch in {"_", "-"})[:36] or it["id"]
                    zf.writestr(f"{folder}/{safe_name}.png", fp.read_bytes())
        return buf.getvalue()

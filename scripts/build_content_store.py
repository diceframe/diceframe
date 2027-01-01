"""Reference catalog builder used by DiceFrame integration tests.

For an independent deployment, use https://github.com/diceframe/diceframe-bazaar.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path

from src.plugin_host.host import PluginHost
from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
from src.plugin_host.store_catalog import parse_store, validate_static_pack
from src.plugin_host.store_covers import cover_kind, cover_path, package_cover_thumbnail


def _prepare(host: PluginHost, payload: bytes, convert: bool) -> tuple[dict, bytes, bytes | None]:
    def read(directory, manifest):
        config = directory / (manifest.get("config_schema") or "config.schema.json")
        schema = json.loads(config.read_text(encoding="utf-8"))
        converted = None
        if convert and manifest.get("content_delivery_mode", "legacy_autoimport") == "legacy_autoimport":
            manifest = {**manifest, "content_delivery_mode": "catalog"}
            # Repeatable bytes for repeat builds of the same source.
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as archive:
                for file in sorted(directory.rglob("*")):
                    if file.is_file():
                        name = file.relative_to(directory).as_posix()
                        content = (json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode()
                                   if name == "plugin.json" else file.read_bytes())
                        archive.writestr(zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED)
            converted = output.getvalue()
        validate_static_pack(manifest, schema, directory)
        thumbnail = package_cover_thumbnail(directory, manifest.get("cover")) if converted is None else None
        return manifest, converted, thumbnail

    manifest, converted, thumbnail = host.validate_package(payload, read)
    if converted is not None:
        return _prepare(host, converted, False)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if "plugin.json" not in archive.namelist() and manifest["id"] + "/plugin.json" not in archive.namelist():
            raise ValueError("Unexpected archive root")
    return manifest, payload, thumbnail


def build_store(source: Path, output: Path, name: str, *, convert=False):
    """Only create a fresh directory. Never overwrite a previous publication."""
    if output.exists() or not source.is_dir():
        raise ValueError("Choose an existing input folder and a new output folder")
    entries = []
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)
        host = PluginHost(root / "plugins", root / "data")
        stage = root / "site"
        (stage / "packs").mkdir(parents=True)
        for file in sorted(source.glob("*.dfplugin")):
            if file.is_symlink() or file.stat().st_size > MAX_PLUGIN_PACKAGE_BYTES:
                raise ValueError(file.name)
            manifest, payload, thumbnail = _prepare(host, file.read_bytes(), convert)
            digest = hashlib.sha256(payload).hexdigest()
            path = f"packs/{digest}.dfplugin"
            (stage / path).write_bytes(payload)
            entry = {
                "id": manifest["id"], "version": manifest["version"], "name": manifest["name"],
                "description": manifest.get("description", ""), "status": "active",
                "cover_kind": cover_kind(manifest.get("content_profile"), manifest.get("capabilities")),
                "artifact": {"path": path, "sha256": digest},
            }
            if thumbnail is not None:
                cover = hashlib.sha256(thumbnail).hexdigest()
                target = stage / cover_path(cover)
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(thumbnail)
                entry["cover_sha256"] = cover
            entries.append(entry)
        if not entries:
            raise ValueError("No .dfplugin packages found")
        data = json.dumps({"schema_version": 1, "name": name, "entries": entries},
                          ensure_ascii=False, indent=2).encode()
        parse_store(data)
        (stage / "store.json").write_bytes(data)
        stage.rename(output)
    return len(entries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--convert", action="store_true", help="Repackage legacy data as a read-only catalog copy")
    args = parser.parse_args()
    print(build_store(args.source, args.output, args.name, convert=args.convert), args.output / "store.json")

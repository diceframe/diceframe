"""Isolated local HTTP worker for sherpa-onnx Kokoro TTS synthesis.

Runs only on ``127.0.0.1`` and is spawned on demand by ``LocalKokoroService``.
"""

from __future__ import annotations

import argparse
from array import array
import hmac
import io
import json
import os
import sys
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


class _KokoroEngine:
    def __init__(self, model_dir: Path, num_threads: int = 2) -> None:
        import sherpa_onnx  # Optional dependency loaded only inside the worker.

        tts_config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(model_dir / "model.int8.onnx"),
                    voices=str(model_dir / "voices.bin"),
                    tokens=str(model_dir / "tokens.txt"),
                    data_dir=str(model_dir / "espeak-ng-data"),
                    lexicon=f"{model_dir / 'lexicon-us-en.txt'},{model_dir / 'lexicon-zh.txt'}",
                ),
                provider="cpu",
                debug=False,
                num_threads=max(1, int(num_threads)),
            ),
            max_num_sentences=1,
        )
        self._tts = sherpa_onnx.OfflineTts(tts_config)
        self._lock = threading.Lock()
        self.sample_rate = int(getattr(self._tts, "sample_rate", 24000) or 24000)
        self.num_speakers = int(getattr(self._tts, "num_speakers", 103) or 103)

    def synthesize_wav(self, text: str, sid: int, speed: float) -> bytes:
        with self._lock:
            audio = self._tts.generate(text, sid=int(sid), speed=float(speed))
        samples = getattr(audio, "samples", None) or []
        sample_rate = int(getattr(audio, "sample_rate", self.sample_rate) or self.sample_rate)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            pcm = array(
                "h",
                (
                    int(max(-1.0, min(1.0, float(sample))) * 32767.0)
                    for sample in samples
                ),
            )
            if sys.byteorder != "little":
                pcm.byteswap()
            wav.writeframes(pcm.tobytes())
        return buf.getvalue()


def _make_handler(engine: _KokoroEngine, auth_token: str = ""):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _authorized(self) -> bool:
            if not auth_token:
                return True
            provided = str(self.headers.get("X-Worker-Token") or "")
            return bool(provided) and hmac.compare_digest(provided, auth_token)

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(200, {
                    "ok": True,
                    "sample_rate": engine.sample_rate,
                    "speakers": engine.num_speakers,
                })
                return
            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return
            if self.path == "/shutdown":
                self._send_json(200, {"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if self.path != "/synthesize":
                self._send_json(404, {"ok": False, "error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(min(length, 256 * 1024))
                payload = json.loads(raw.decode("utf-8"))
                text = str(payload.get("text") or "").strip()
                if not text:
                    self._send_json(400, {"ok": False, "error": "text required"})
                    return
                raw_sid = payload.get("sid")
                sid = 57 if raw_sid is None else int(raw_sid)
                if not 0 <= sid < engine.num_speakers:
                    self._send_json(400, {"ok": False, "error": f"sid out of range: {sid}"})
                    return
                raw_speed = payload.get("speed")
                speed = max(0.5, min(float(1.0 if raw_speed is None else raw_speed), 2.0))
                wav_bytes = engine.synthesize_wav(text, sid=sid, speed=speed)
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})
                return
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(wav_bytes)))
            self.end_headers()
            self.wfile.write(wav_bytes)

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DiceFrame local Kokoro TTS worker")
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--threads", type=int, default=max(1, min(4, (os.cpu_count() or 2))))
    args = parser.parse_args(argv)
    auth_token = str(os.environ.get("DICEFRAME_TTS_WORKER_TOKEN") or "").strip()
    engine = _KokoroEngine(Path(args.model_dir), num_threads=args.threads)
    server = ThreadingHTTPServer((args.host, args.port), _make_handler(engine, auth_token=auth_token))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

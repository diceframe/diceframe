"""Zero-dependency connected-edge background removal for standing portraits.

Algorithm mirrors ``ai-virtual-phone/lib/image-background-removal.ts``:
1. If the image already carries meaningful edge alpha transparency, keep it
   untouched so natively transparent portraits never degrade.
2. Sample the four corners to estimate the uniform backdrop color.
3. Run a 4-connected BFS flood-fill starting from all four edges to mark the
   contiguous background region transparent.
4. Smooth the boundary with a ``feather``-pixel soft alpha transition and emit
   RGBA WebP (or PNG).

Uses Pillow + stdlib by default; when NumPy is installed, corner sampling,
color-distance thresholding, and edge feathering run vectorized for speed.
"""

from __future__ import annotations

from collections import deque
import io

from PIL import Image, ImageOps

try:
    import numpy as np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional fast path
    np = None  # type: ignore[assignment]

ALPHA_TRANSPARENT_THRESHOLD = 16
ALPHA_ALREADY_EMPTY = 8


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def has_meaningful_transparency(image: Image.Image) -> bool:
    """Return True when the image border already contains meaningful alpha."""
    if "A" not in image.getbands():
        return False
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    width, height = rgba.size
    if width <= 0 or height <= 0:
        return False

    alpha_band = rgba.getchannel("A")
    sample_size = max(2, min(12, min(width, height) // 10))
    if np is not None:
        arr = np.asarray(alpha_band, dtype=np.uint8)
        top = arr[0, :]
        bottom = arr[height - 1, :]
        left = arr[:, 0]
        right = arr[:, width - 1]
        border = np.concatenate((top, bottom, left, right))
        if border.size and float(np.count_nonzero(border <= ALPHA_TRANSPARENT_THRESHOLD)) / border.size >= 0.10:
            return True
        c_tl = arr[:sample_size, :sample_size].ravel()
        c_tr = arr[:sample_size, width - sample_size :].ravel()
        c_bl = arr[height - sample_size :, :sample_size].ravel()
        c_br = arr[height - sample_size :, width - sample_size :].ravel()
        corners = np.concatenate((c_tl, c_tr, c_bl, c_br))
        return bool(corners.size and float(np.count_nonzero(corners <= ALPHA_TRANSPARENT_THRESHOLD)) / corners.size >= 0.25)

    pixels = alpha_band.load()
    border_total = 0
    border_clear = 0
    for x in range(width):
        border_total += 2
        if pixels[x, 0] <= ALPHA_TRANSPARENT_THRESHOLD:
            border_clear += 1
        if pixels[x, height - 1] <= ALPHA_TRANSPARENT_THRESHOLD:
            border_clear += 1
    for y in range(1, height - 1):
        border_total += 2
        if pixels[0, y] <= ALPHA_TRANSPARENT_THRESHOLD:
            border_clear += 1
        if pixels[width - 1, y] <= ALPHA_TRANSPARENT_THRESHOLD:
            border_clear += 1
    if border_total and (border_clear / border_total) >= 0.10:
        return True

    corner_total = 0
    corner_clear = 0
    for y in range(sample_size):
        for x in range(sample_size):
            for cx, cy in (
                (x, y),
                (width - 1 - x, y),
                (x, height - 1 - y),
                (width - 1 - x, height - 1 - y),
            ):
                corner_total += 1
                if pixels[cx, cy] <= ALPHA_TRANSPARENT_THRESHOLD:
                    corner_clear += 1
    return bool(corner_total and (corner_clear / corner_total) >= 0.25)


def _encode_rgba(image: Image.Image, output_format: str = "WEBP") -> bytes:
    fmt = str(output_format or "WEBP").strip().upper()
    if fmt not in {"WEBP", "PNG"}:
        fmt = "WEBP"
    out = io.BytesIO()
    if fmt == "PNG":
        image.save(out, format="PNG")
    else:
        image.save(out, format="WEBP", quality=90, method=6)
    return out.getvalue()


def _mat_with_numpy(rgba: Image.Image, tolerance: int, feather: int) -> Image.Image:
    arr = np.array(rgba, dtype=np.uint8, copy=True)
    height, width, _ = arr.shape
    sample_size = max(2, min(12, min(width, height) // 10))
    corners = np.concatenate(
        (
            arr[:sample_size, :sample_size, :3].reshape(-1, 3),
            arr[:sample_size, width - sample_size :, :3].reshape(-1, 3),
            arr[height - sample_size :, :sample_size, :3].reshape(-1, 3),
            arr[height - sample_size :, width - sample_size :, :3].reshape(-1, 3),
        ),
        axis=0,
    )
    bg_color = np.rint(corners.mean(axis=0)).astype(np.int16)

    diff = np.abs(arr[:, :, :3].astype(np.int16) - bg_color.reshape(1, 1, 3))
    max_diff = diff.max(axis=2)
    alpha = arr[:, :, 3]
    match = (alpha <= ALPHA_ALREADY_EMPTY) | (max_diff <= tolerance)

    marked = np.zeros((height, width), dtype=bool)
    queue: deque[tuple[int, int]] = deque()

    for x in range(width):
        if match[0, x] and not marked[0, x]:
            marked[0, x] = True
            queue.append((x, 0))
        if match[height - 1, x] and not marked[height - 1, x]:
            marked[height - 1, x] = True
            queue.append((x, height - 1))
    for y in range(1, height - 1):
        if match[y, 0] and not marked[y, 0]:
            marked[y, 0] = True
            queue.append((0, y))
        if match[y, width - 1] and not marked[y, width - 1]:
            marked[y, width - 1] = True
            queue.append((width - 1, y))

    match_list = match.tolist()
    marked_list = marked.tolist()
    while queue:
        x, y = queue.popleft()
        nx = x + 1
        if nx < width and not marked_list[y][nx] and match_list[y][nx]:
            marked_list[y][nx] = True
            queue.append((nx, y))
        nx = x - 1
        if nx >= 0 and not marked_list[y][nx] and match_list[y][nx]:
            marked_list[y][nx] = True
            queue.append((nx, y))
        ny = y + 1
        if ny < height and not marked_list[ny][x] and match_list[ny][x]:
            marked_list[ny][x] = True
            queue.append((x, ny))
        ny = y - 1
        if ny >= 0 and not marked_list[ny][x] and match_list[ny][x]:
            marked_list[ny][x] = True
            queue.append((x, ny))

    marked = np.asarray(marked_list, dtype=bool)
    arr[marked, 3] = 0

    feather_radius = max(0, min(4, int(round(feather))))
    if feather_radius > 0:
        padded = np.pad(marked, feather_radius, mode="constant", constant_values=False)
        touches_bg = np.zeros((height, width), dtype=bool)
        for dy in range(-feather_radius, feather_radius + 1):
            for dx in range(-feather_radius, feather_radius + 1):
                if dx == 0 and dy == 0:
                    continue
                touches_bg |= padded[
                    feather_radius + dy : feather_radius + dy + height,
                    feather_radius + dx : feather_radius + dx + width,
                ]
        feather_tolerance = tolerance + feather_radius * 12
        denom = float(max(1, feather_tolerance - tolerance))
        candidate = (~marked) & touches_bg & (max_diff <= feather_tolerance)
        if np.any(candidate):
            keep_ratio = np.clip((max_diff[candidate].astype(np.float32) - tolerance) / denom, 0.0, 1.0)
            arr[candidate, 3] = np.rint(arr[candidate, 3].astype(np.float32) * keep_ratio).astype(np.uint8)

    return Image.fromarray(arr, mode="RGBA")


def _mat_with_stdlib(rgba: Image.Image, tolerance: int, feather: int) -> Image.Image:
    width, height = rgba.size
    data = bytearray(rgba.tobytes())
    sample_size = max(2, min(12, min(width, height) // 10))
    sum_r = sum_g = sum_b = count = 0
    for y in range(sample_size):
        for x in range(sample_size):
            for cx, cy in (
                (x, y),
                (width - 1 - x, y),
                (x, height - 1 - y),
                (width - 1 - x, height - 1 - y),
            ):
                off = (cy * width + cx) * 4
                sum_r += data[off]
                sum_g += data[off + 1]
                sum_b += data[off + 2]
                count += 1
    bg_r = round(sum_r / count)
    bg_g = round(sum_g / count)
    bg_b = round(sum_b / count)

    total = width * height
    marked = bytearray(total)
    queue: deque[int] = deque()

    def matches(offset: int) -> bool:
        if data[offset + 3] <= ALPHA_ALREADY_EMPTY:
            return True
        return max(
            abs(data[offset] - bg_r),
            abs(data[offset + 1] - bg_g),
            abs(data[offset + 2] - bg_b),
        ) <= tolerance

    def try_enqueue(x: int, y: int) -> None:
        if 0 <= x < width and 0 <= y < height:
            idx = y * width + x
            if not marked[idx] and matches(idx * 4):
                marked[idx] = 1
                queue.append(idx)

    for x in range(width):
        try_enqueue(x, 0)
        try_enqueue(x, height - 1)
    for y in range(1, height - 1):
        try_enqueue(0, y)
        try_enqueue(width - 1, y)

    while queue:
        idx = queue.popleft()
        x = idx % width
        y = idx // width
        try_enqueue(x + 1, y)
        try_enqueue(x - 1, y)
        try_enqueue(x, y + 1)
        try_enqueue(x, y - 1)

    for idx in range(total):
        if marked[idx]:
            data[idx * 4 + 3] = 0

    feather_radius = max(0, min(4, int(round(feather))))
    if feather_radius > 0:
        feather_tolerance = tolerance + feather_radius * 12
        denom = float(max(1, feather_tolerance - tolerance))
        for y in range(height):
            for x in range(width):
                idx = y * width + x
                if marked[idx]:
                    continue
                touches_bg = False
                for dy in range(-feather_radius, feather_radius + 1):
                    ny = y + dy
                    if ny < 0 or ny >= height:
                        continue
                    row_off = ny * width
                    for dx in range(-feather_radius, feather_radius + 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx = x + dx
                        if 0 <= nx < width and marked[row_off + nx]:
                            touches_bg = True
                            break
                    if touches_bg:
                        break
                if not touches_bg:
                    continue
                off = idx * 4
                distance = max(
                    abs(data[off] - bg_r),
                    abs(data[off + 1] - bg_g),
                    abs(data[off + 2] - bg_b),
                )
                if distance > feather_tolerance:
                    continue
                keep_ratio = _clamp((distance - tolerance) / denom, 0.0, 1.0)
                data[off + 3] = round(data[off + 3] * keep_ratio)

    return Image.frombytes("RGBA", (width, height), bytes(data))


def mat_portrait_bytes(
    raw_bytes: bytes,
    *,
    tolerance: int = 42,
    feather: int = 2,
    output_format: str = "WEBP",
) -> tuple[bytes, bool]:
    """Process portrait bytes and return ``(encoded_bytes, was_matted)``."""
    with Image.open(io.BytesIO(raw_bytes)) as source:
        oriented = ImageOps.exif_transpose(source)
        if has_meaningful_transparency(oriented):
            rgba = oriented if oriented.mode == "RGBA" else oriented.convert("RGBA")
            return _encode_rgba(rgba, output_format), False
        rgba = oriented.convert("RGBA")

    clamped_tol = int(round(_clamp(tolerance, 0, 255)))
    clamped_feather = int(round(_clamp(feather, 0, 4)))
    if np is not None:
        result = _mat_with_numpy(rgba, clamped_tol, clamped_feather)
    else:  # pragma: no cover - optional fast path fallback
        result = _mat_with_stdlib(rgba, clamped_tol, clamped_feather)
    return _encode_rgba(result, output_format), True


def remove_connected_edge_background(
    raw_bytes: bytes,
    *,
    tolerance: int = 42,
    feather: int = 2,
    output_format: str = "WEBP",
) -> bytes:
    """Remove contiguous corner-sampled backdrop unless already transparent."""
    payload, _matted = mat_portrait_bytes(
        raw_bytes,
        tolerance=tolerance,
        feather=feather,
        output_format=output_format,
    )
    return payload

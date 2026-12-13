"""Images to show a vision model: stills as they are, videos as keyframes (OpenCV, no ffmpeg)."""

from __future__ import annotations

from pathlib import Path

MAX_IMAGES = 3  # per request limit of the vision model (HTTP 400 above it)
MAX_SOURCES = 12  # cards or frames; more than MAX_IMAGES are tiled into contact sheets


def keyframes(path: Path, at_ms: list[int]) -> list[tuple[int, bytes]]:
    import cv2

    cap = cv2.VideoCapture(str(path))
    out: list[tuple[int, bytes]] = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        total = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        duration = int(1000 * total / fps) if fps else 0
        for ms in sorted(set(at_ms)):
            if duration and ms >= duration:
                continue
            cap.set(cv2.CAP_PROP_POS_MSEC, ms)
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            scale = 768 / max(h, w)
            if scale < 1:
                frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                out.append((ms, buf.tobytes()))
    finally:
        cap.release()
    return out


def contact_sheets(tiles: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes]], list[str]]:
    """Tile cards or frames into at most MAX_IMAGES sheets (2 x 2, reading order), so none is dropped."""
    import cv2
    import numpy as np

    size = 512
    sheets: list[tuple[str, bytes]] = []
    labels: list[str] = []
    per = max(1, -(-len(tiles) // MAX_IMAGES))
    for n in range(0, len(tiles), per):
        group = tiles[n : n + per]
        cols = 1 if len(group) == 1 else 2
        rows = -(-len(group) // cols)
        canvas = np.full((rows * size, cols * size, 3), 255, np.uint8)
        for i, (_label, data) in enumerate(group):
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            h, w = img.shape[:2]
            scale = size / max(h, w)
            img = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))))
            y, x = (i // cols) * size, (i % cols) * size
            canvas[y : y + img.shape[0], x : x + img.shape[1]] = img
        ok, buf = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            sheets.append(("image/jpeg", buf.tobytes()))
            names = ", ".join(label for label, _ in group)
            labels.append(f"sheet {len(sheets)} (left to right, top to bottom): {names}" if len(group) > 1 else names)
    return sheets, labels


def crop_top(data: bytes, fraction: float) -> bytes:
    """Keep the top part of an image, as served by a placement that crops it."""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    ok, buf = cv2.imencode(".jpg", img[: max(1, int(img.shape[0] * fraction))], [cv2.IMWRITE_JPEG_QUALITY, 90])
    return buf.tobytes() if ok else data


def ad_images(dataset_dir: Path, media_paths: tuple[str, ...], segment_starts_ms: list[int],
              crop: float | None = None) -> tuple[list[tuple[str, bytes]], list[str]]:
    """(mime, bytes) list and a label per image (file name, with timestamp for video frames)."""
    tiles: list[tuple[str, bytes]] = []
    mimes: list[str] = []
    root = (dataset_dir / "media").resolve()
    for rel in media_paths:
        path = (dataset_dir / rel).resolve()
        if not path.is_relative_to(root) or not path.is_file() or len(tiles) >= MAX_SOURCES:
            continue
        if path.suffix.lower() == ".mp4":
            for ms, data in keyframes(path, segment_starts_ms or [0, 1000, 3000, 5000, 8000])[: MAX_SOURCES - len(tiles)]:
                tiles.append((f"{path.name} at {ms / 1000:g}s", data))
                mimes.append("image/jpeg")
        else:
            data = path.read_bytes()
            tiles.append((path.name, crop_top(data, crop) if crop else data))
            mimes.append("image/png" if path.suffix.lower() == ".png" and not crop else "image/jpeg")
    if len(tiles) > MAX_IMAGES:
        return contact_sheets(tiles)
    return [(m, data) for m, (_l, data) in zip(mimes, tiles, strict=True)], [label for label, _ in tiles]

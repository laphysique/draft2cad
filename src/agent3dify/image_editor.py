from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Protocol

from PIL import Image as PILImage
from PIL import ImageOps, ImageStat


SUPPORTED_VIEW_NAMES = {"front", "top", "right", "left", "bottom", "rear", "back", "isometric"}


class ViewDetectorBackend(Protocol):
    def detect(self, *, view_name: str, image: PILImage.Image) -> "DetectedView":
        """Return the best detected bounding box for the requested view."""


@dataclass(frozen=True, slots=True)
class DetectedView:
    view_name: str
    box_2d: tuple[int, int, int, int]
    confidence: float | None = None
    reason: str | None = None
    raw_candidate: dict | None = None


def _build_view_prompt(view_name: str) -> str:
    normalized = view_name.strip().lower()
    if normalized not in SUPPORTED_VIEW_NAMES:
        raise ValueError(f"Unsupported view_name: {view_name}")
    return (
        "You are performing object detection on a mechanical drawing with multiple orthographic views. "
        f"Find the bounding box for the {normalized} view only. "
        "Ignore dimension lines, arrows, text, title blocks, callouts, notes, and other annotations. "
        "Return JSON only. "
        "Use the schema {\"candidates\": [{\"label\": string, \"box_2d\": [ymin, xmin, ymax, xmax], \"confidence\": number, \"reason\": string}]}. "
        "Coordinates must be normalized to 0-1000. "
        "If the requested view is not present, return {\"candidates\": []}."
    )


def _strip_markdown_fences(text: str) -> str:
    candidate = text.strip()
    if candidate.startswith("```"):
        lines = candidate.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        candidate = "\n".join(lines).strip()
    return candidate


def _extract_json_substring(text: str) -> str:
    cleaned = _strip_markdown_fences(text)
    if not cleaned:
        raise RuntimeError("View detector returned an empty response.")

    starts = [index for index in (cleaned.find("{"), cleaned.find("[")) if index != -1]
    if not starts:
        return cleaned

    start = min(starts)
    opening = cleaned[start]
    closing = "}" if opening == "{" else "]"
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(cleaned)):
        char = cleaned[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == "\"":
                in_string = False
            continue

        if char == "\"":
            in_string = True
        elif char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return cleaned[start : index + 1]

    return cleaned


def _normalize_box_2d(value: object) -> tuple[int, int, int, int] | None:
    if not isinstance(value, list | tuple) or len(value) != 4:
        return None
    try:
        y0, x0, y1, x1 = (int(float(item)) for item in value)
    except (TypeError, ValueError):
        return None
    if min(y0, x0, y1, x1) < 0 or max(y0, x0, y1, x1) > 1000:
        return None
    if y0 >= y1 or x0 >= x1:
        return None
    return (y0, x0, y1, x1)


def _candidate_confidence(candidate: dict) -> float:
    value = candidate.get("confidence")
    if isinstance(value, int | float):
        return float(value)
    return 0.0


def _candidate_matches_view(candidate: dict, view_name: str) -> bool:
    label = str(candidate.get("label", "")).strip().lower()
    normalized = view_name.strip().lower()
    aliases = {normalized}
    if normalized == "back":
        aliases.add("rear")
    if normalized == "rear":
        aliases.add("back")
    return label in aliases


def parse_detection_response(response_text: str, *, view_name: str) -> DetectedView:
    cleaned = _extract_json_substring(response_text)
    payload = json.loads(cleaned)

    candidates: list[dict]
    if isinstance(payload, dict) and isinstance(payload.get("candidates"), list):
        candidates = [item for item in payload["candidates"] if isinstance(item, dict)]
    elif isinstance(payload, dict):
        candidates = [payload]
    elif isinstance(payload, list):
        candidates = [item for item in payload if isinstance(item, dict)]
    else:
        raise RuntimeError("View detector returned JSON in an unexpected shape.")

    validated: list[dict] = []
    for candidate in candidates:
        box_2d = _normalize_box_2d(candidate.get("box_2d"))
        if box_2d is None:
            continue
        normalized_candidate = dict(candidate)
        normalized_candidate["box_2d"] = box_2d
        validated.append(normalized_candidate)

    if not validated:
        raise RuntimeError(f"View detector did not return a valid bounding box for view '{view_name}'.")

    preferred = [item for item in validated if _candidate_matches_view(item, view_name)]
    pool = preferred or validated
    best = max(pool, key=_candidate_confidence)
    confidence = best.get("confidence")
    return DetectedView(
        view_name=view_name,
        box_2d=best["box_2d"],
        confidence=float(confidence) if isinstance(confidence, int | float) else None,
        reason=str(best.get("reason")) if best.get("reason") is not None else None,
        raw_candidate=best,
    )


class ChatModelViewDetector:
    """Find a view's bounding box with any LangChain chat model that accepts images."""

    def __init__(self, *, model: str) -> None:
        self.model = model
        self._chat_model = None

    def detect(self, *, view_name: str, image: PILImage.Image) -> DetectedView:
        from langchain.chat_models import init_chat_model
        from langchain_core.messages import HumanMessage

        from .config import model_settings

        if self._chat_model is None:
            self._chat_model = init_chat_model(self.model, **model_settings(self.model))

        encoded = base64.b64encode(image_to_png_bytes(image)).decode("ascii")
        message = HumanMessage(
            content=[
                {"type": "text", "text": _build_view_prompt(view_name)},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
            ]
        )
        response = self._chat_model.invoke([message])
        content = response.content
        if isinstance(content, list):
            content = "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)
        response_text = str(content)
        if not response_text.strip():
            raise RuntimeError("View detector returned an empty response.")
        try:
            return parse_detection_response(response_text, view_name=view_name)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"View detector did not return valid JSON: {exc}") from exc


def extract_outline(image: PILImage.Image, *, threshold: int = 208) -> PILImage.Image:
    """Turn a drawing into pure black lines on white with a fixed brightness threshold.

    This removes grey shading, scan noise and coloured backgrounds. It does not
    remove dimension lines or text, which are drawn in the same ink as the part.
    """
    grayscale = ImageOps.autocontrast(image.convert("L"))
    return grayscale.point(lambda pixel: 0 if pixel < threshold else 255, mode="L")


def load_editor_input_images(paths: list[Path]) -> list[PILImage.Image]:
    images: list[PILImage.Image] = []
    for path in paths:
        image = PILImage.open(path)
        images.append(image.convert("RGBA"))
    return images


def validate_generated_image(image: PILImage.Image) -> None:
    if image.width < 16 or image.height < 16:
        raise RuntimeError("image_editor returned an unexpectedly small image.")

    grayscale = image.convert("L")
    stat = ImageStat.Stat(grayscale)
    if not stat.stddev or stat.stddev[0] < 1.0:
        raise RuntimeError("image_editor returned an almost uniform image.")


def crop_detected_view(
    image: PILImage.Image,
    detection: DetectedView,
    *,
    padding_ratio: float = 0.04,
) -> tuple[PILImage.Image, tuple[int, int, int, int]]:
    width, height = image.size
    y0, x0, y1, x1 = detection.box_2d
    abs_y0 = int(y0 / 1000 * height)
    abs_x0 = int(x0 / 1000 * width)
    abs_y1 = int(y1 / 1000 * height)
    abs_x1 = int(x1 / 1000 * width)

    box_width = max(1, abs_x1 - abs_x0)
    box_height = max(1, abs_y1 - abs_y0)
    pad_x = max(2, int(box_width * padding_ratio))
    pad_y = max(2, int(box_height * padding_ratio))

    left = max(0, abs_x0 - pad_x)
    top = max(0, abs_y0 - pad_y)
    right = min(width, abs_x1 + pad_x)
    bottom = min(height, abs_y1 + pad_y)
    if left >= right or top >= bottom:
        raise RuntimeError(f"Invalid crop box produced for view '{detection.view_name}'.")

    cropped = image.crop((left, top, right, bottom)).convert("RGBA")
    return cropped, (left, top, right, bottom)


def save_generated_image(image: PILImage.Image, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG")


def image_to_png_bytes(image: PILImage.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()

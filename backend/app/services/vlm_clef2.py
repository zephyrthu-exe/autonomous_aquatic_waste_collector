"""Async Cloudflare `clef-2` decision VLM client via Ollama Cloud `/v1/systemone`.

Visual prompting rules:
- Sends the FULL camera frame (e.g., 640x480) for surrounding context.
- Draws a SINGLE thin bright red rectangle (2-3 px) around the YOLO-detected object
  with NO text label or confidence score overlaid.
- Encodes JPEG (quality 80) to RAW base64 (NO `data:image/jpeg;base64,` prefix!).
- Evaluates `is_real_trash`, `fits_basket`, `trash_category`, and
  `water_surface_condition` (feeding the combined water quality grading engine).
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import logging
import time
from typing import Any

import cv2
import httpx
import numpy as np

from app import config
from app.services.water_quality import WATER_SURFACE_CONDITIONS

logger = logging.getLogger("catamaran.clef2")

SYSTEMONE_STATE = (
    "Forward camera view from an autonomous water-surface trash-collecting catamaran "
    "with a 25 cm wide intake basket. Inspect ONLY the object inside the red bounding box "
    "for trash questions, and observe the surrounding water surface for water condition."
)

TRASH_CATEGORIES: tuple[str, ...] = (
    "plastic_bottle",
    "plastic_bag",
    "leaf",
    "cup_container",
    "can",
    "styrofoam",
    "chips_bag",
    "generic_debris",
)

SYSTEMONE_QUESTIONS: dict[str, Any] = {
    "is_real_trash": {
        "type": "noul",
        "instructions": (
            "Is the object inside the red box an actual physical piece of litter/debris "
            "rather than sunlight glare, reflection, shadow, or empty water?"
        ),
        "criteria": {
            "true": "A real physical object or piece of litter is inside the red box.",
            "false": "It is glare, a water reflection, shadow, or false alarm.",
        },
    },
    "fits_basket": {
        "type": "noul",
        "instructions": (
            "Is this object small enough to fit into a 25 cm wide catamaran intake basket "
            "without jamming?"
        ),
        "criteria": {
            "true": "Small to medium litter (bottle, bag, cup, can, wrapper, leaf, foam) that fits inside 25 cm.",
            "false": "Too large, heavy, or rigid (such as a large log, branch, person, or wall) to fit.",
        },
    },
    "trash_category": {
        "type": "choice",
        "instructions": "Which 3D model trash category best matches the object inside the red box?",
        "criteria": {
            "plastic_bottle": "A plastic water, soda, or beverage bottle (clear or colored, intact or crushed).",
            "plastic_bag": "A thin plastic shopping bag, carrier bag, or translucent plastic film.",
            "leaf": "A natural leaf, plant matter, or small floating foliage.",
            "cup_container": "A disposable plastic/paper cup, takeout food box, bowl, or tub container.",
            "can": "A metal aluminum soda, beer, or tin beverage can.",
            "styrofoam": "White expanded polystyrene foam, styrofoam piece, or foam cup/box fragment.",
            "chips_bag": "A foil or glossy snack bag, crisp packet, candy wrapper, or food pouch.",
            "generic_debris": "Any other collectible small floating trash that does not clearly fit the above.",
        },
    },
    "water_surface_condition": {
        "type": "choice",
        "instructions": "What is the visual condition of the surrounding water surface in the frame?",
        "criteria": {
            "clear": "Clean, calm, transparent or normal water without visible pollution slicks.",
            "murky": "Muddy, turbid, brown, or cloudy water with poor clarity.",
            "algae_bloom": "Greenish algae film, scum, or heavy algal growth on the surface.",
            "oil_sheen": "Rainbow sheen, oily slick, or petroleum film on the water.",
            "foam": "Persistent white or discolored chemical/organic foam patches.",
            "debris_heavy": "Water heavily cluttered with dense floating trash or debris.",
            "unknown": "Water surface is not clearly visible (e.g., desk test or occluded view).",
        },
    },
}

MAX_IMAGE_BYTES = 4 * 1024 * 1024  # 4 MiB Ollama System One image limit


@dataclass(frozen=True, slots=True)
class Clef2Result:
    """Structured decision parsed from `/v1/systemone`."""

    track_id: str
    decision: str  # "collect" | "ignore"
    category: str  # one of TRASH_CATEGORIES
    is_real_trash: bool
    is_real_trash_prob: float
    fits_basket: bool
    fits_basket_prob: float
    category_confidence: float
    water_surface_condition: str = "unknown"
    water_surface_confidence: float = 0.0
    category_probabilities: dict[str, float] = field(default_factory=dict)
    latency_ms: float = 0.0
    reason: str = ""
    source: str = "clef-2"  # "clef-2" | "fallback"

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "decision": self.decision,
            "category": self.category,
            "is_real_trash": self.is_real_trash,
            "is_real_trash_prob": round(self.is_real_trash_prob, 4),
            "fits_basket": self.fits_basket,
            "fits_basket_prob": round(self.fits_basket_prob, 4),
            "category_confidence": round(self.category_confidence, 4),
            "water_surface_condition": self.water_surface_condition,
            "water_surface_confidence": round(self.water_surface_confidence, 4),
            "latency_ms": round(self.latency_ms, 1),
            "reason": self.reason,
            "source": self.source,
        }


def prepare_red_box_base64(
    frame_bgr: np.ndarray,
    bbox_px: tuple[int, int, int, int],
    jpeg_quality: int = config.CLEF_JPEG_QUALITY,
    box_thickness: int = 2,
) -> str:
    """Draw a single thin bright red rectangle (no text) and return raw base64 JPEG."""
    annotated = frame_bgr.copy()
    h, w = annotated.shape[:2]
    x1, y1, x2, y2 = bbox_px
    x1 = max(0, min(w - 1, int(x1)))
    y1 = max(0, min(h - 1, int(y1)))
    x2 = max(x1 + 1, min(w - 1, int(x2)))
    y2 = max(y1 + 1, min(h - 1, int(y2)))

    thickness = max(2, min(3, int(box_thickness)))
    cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 0, 255), thickness, cv2.LINE_AA)

    quality = int(jpeg_quality)
    ok, encoded = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("Failed to JPEG-encode frame for clef-2.")

    raw_bytes = encoded.tobytes()
    while len(raw_bytes) >= MAX_IMAGE_BYTES and quality > 40:
        quality -= 10
        ok, encoded = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise RuntimeError("Failed to re-encode JPEG frame under 4 MiB limit.")
        raw_bytes = encoded.tobytes()

    return base64.b64encode(raw_bytes).decode("ascii")


def build_systemone_payload(raw_base64_jpeg: str, model: str = config.CLEF_MODEL) -> dict[str, Any]:
    """Construct the exact `/v1/systemone` JSON payload."""
    return {
        "model": model,
        "state": SYSTEMONE_STATE,
        "images": [raw_base64_jpeg],
        "questions": SYSTEMONE_QUESTIONS,
    }


def _extract_noul_prob(answer: Any, default: float = 1.0) -> float:
    if isinstance(answer, (int, float)):
        return float(max(0.0, min(1.0, answer)))
    if isinstance(answer, bool):
        return 1.0 if answer else 0.0
    if isinstance(answer, dict):
        for key in ("noul", "probability", "prob", "score", "value"):
            if key in answer:
                val = answer[key]
                if isinstance(val, bool):
                    return 1.0 if val else 0.0
                if isinstance(val, (int, float)):
                    return float(max(0.0, min(1.0, val)))
        probs = answer.get("probabilities")
        if isinstance(probs, dict) and "true" in probs:
            try:
                return float(max(0.0, min(1.0, float(probs["true"]))))
            except (TypeError, ValueError):
                pass
    return default


def _parse_choice(
    answer: Any,
    valid_choices: tuple[str, ...],
    default_choice: str,
) -> tuple[str, float, dict[str, float]]:
    raw_choice = default_choice
    conf = 0.0
    probs: dict[str, float] = {}
    if isinstance(answer, dict):
        if isinstance(answer.get("choice"), str):
            raw_choice = answer["choice"].strip()
        if isinstance(answer.get("confidence"), (int, float)):
            conf = float(answer["confidence"])
        if isinstance(answer.get("probabilities"), dict):
            probs = {
                str(k): float(v)
                for k, v in answer["probabilities"].items()
                if isinstance(v, (int, float))
            }
            if conf == 0.0 and raw_choice in probs:
                conf = probs[raw_choice]
    elif isinstance(answer, str):
        raw_choice = answer.strip()
    choice = raw_choice if raw_choice in valid_choices else default_choice
    return choice, conf, probs


def parse_systemone_response(
    track_id: str,
    data: dict[str, Any],
    *,
    latency_ms: float = 0.0,
    real_trash_threshold: float = config.CLEF_REAL_TRASH_THRESHOLD,
    fits_basket_threshold: float = config.CLEF_FITS_BASKET_THRESHOLD,
) -> Clef2Result:
    """Parse `/v1/systemone` JSON answers into a strongly typed Clef2Result."""
    answers = data.get("answers", data) if isinstance(data, dict) else {}
    if not isinstance(answers, dict):
        answers = {}

    real_prob = _extract_noul_prob(answers.get("is_real_trash"), default=1.0)
    fits_prob = _extract_noul_prob(answers.get("fits_basket"), default=1.0)
    is_real = real_prob >= real_trash_threshold
    fits = fits_prob >= fits_basket_threshold

    category, cat_conf, cat_probs = _parse_choice(
        answers.get("trash_category"), TRASH_CATEGORIES, "generic_debris"
    )
    surface, surface_conf, _ = _parse_choice(
        answers.get("water_surface_condition"), WATER_SURFACE_CONDITIONS, "unknown"
    )

    if not is_real:
        decision = "ignore"
        reason = f"not_real_trash ({real_prob:.2f})"
    elif not fits:
        decision = "ignore"
        reason = f"too_large_for_basket ({fits_prob:.2f})"
    else:
        decision = "collect"
        reason = f"ok ({category}, surface={surface}, p_real={real_prob:.2f}, p_fit={fits_prob:.2f})"

    return Clef2Result(
        track_id=track_id,
        decision=decision,
        category=category,
        is_real_trash=is_real,
        is_real_trash_prob=real_prob,
        fits_basket=fits,
        fits_basket_prob=fits_prob,
        category_confidence=cat_conf,
        water_surface_condition=surface,
        water_surface_confidence=surface_conf,
        category_probabilities=cat_probs,
        latency_ms=latency_ms,
        reason=reason,
        source="clef-2",
    )


class Clef2Verifier:
    """Non-blocking async client for Cloudflare `clef-2` on Ollama Cloud `/v1/systemone`."""

    def __init__(
        self,
        *,
        api_key: str = config.OLLAMA_API_KEY,
        base_url: str = config.OLLAMA_BASE_URL,
        model: str = config.CLEF_MODEL,
        use_vlm: bool = config.USE_VLM,
        timeout_sec: float = config.CLEF_TIMEOUT_SEC,
        real_trash_threshold: float = config.CLEF_REAL_TRASH_THRESHOLD,
        fits_basket_threshold: float = config.CLEF_FITS_BASKET_THRESHOLD,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url.strip().rstrip("/")
        self.endpoint = f"{self.base_url}/v1/systemone"
        self.model = model.strip() or "clef-2"
        self.use_vlm = bool(use_vlm)
        self.timeout_sec = float(timeout_sec)
        self.real_trash_threshold = float(real_trash_threshold)
        self.fits_basket_threshold = float(fits_basket_threshold)

        self.configured = config.is_ollama_key_configured(self.api_key)
        self.enabled = bool(self.use_vlm and self.configured)
        if self.use_vlm and not self.configured:
            logger.warning(
                "Clef2Verifier: USE_VLM=true but OLLAMA_API_KEY is missing or placeholder. "
                "Falling back cleanly to category='generic_debris'."
            )

        self._client = client
        self._owns_client = client is None
        self._in_flight = False
        self._lock = asyncio.Lock()
        self._total_calls = 0
        self._total_errors = 0
        self._last_latency_ms = 0.0
        self._last_error: str | None = None

    @property
    def is_busy(self) -> bool:
        return self._in_flight

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "use_vlm": self.use_vlm,
            "configured": self.configured,
            "model": self.model,
            "endpoint": self.endpoint,
            "in_flight": self._in_flight,
            "calls": self._total_calls,
            "errors": self._total_errors,
            "last_latency_ms": round(self._last_latency_ms, 1),
            "last_error": self._last_error,
        }

    def fallback_result(
        self, track_id: str, reason: str = "fallback_generic_debris"
    ) -> Clef2Result:
        return Clef2Result(
            track_id=track_id,
            decision="collect",
            category="generic_debris",
            is_real_trash=True,
            is_real_trash_prob=1.0,
            fits_basket=True,
            fits_basket_prob=1.0,
            category_confidence=0.0,
            water_surface_condition="unknown",
            water_surface_confidence=0.0,
            reason=reason,
            source="fallback",
        )

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout_sec),
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
            )
        return self._client

    async def verify_frame(
        self,
        track_id: str,
        frame_bgr: np.ndarray,
        bbox_px: tuple[int, int, int, int],
    ) -> Clef2Result | None:
        """Verify a single YOLO detection and surrounding water condition via `/v1/systemone`."""
        if not self.enabled:
            reason = "vlm_disabled" if not self.use_vlm else "missing_ollama_api_key"
            return self.fallback_result(track_id, reason=reason)

        async with self._lock:
            if self._in_flight:
                return None
            self._in_flight = True

        t0 = time.perf_counter()
        try:
            raw_b64 = await asyncio.to_thread(prepare_red_box_base64, frame_bgr, bbox_px)
            payload = build_systemone_payload(raw_b64, model=self.model)
            client = await self._ensure_client()
            resp = await client.post(
                self.endpoint,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=self.timeout_sec,
            )
            resp.raise_for_status()
            data = resp.json()
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self._total_calls += 1
            self._last_latency_ms = latency_ms
            self._last_error = None
            result = parse_systemone_response(
                track_id,
                data,
                latency_ms=latency_ms,
                real_trash_threshold=self.real_trash_threshold,
                fits_basket_threshold=self.fits_basket_threshold,
            )
            logger.info(
                "clef-2 [%s]: decision=%s category=%s surface=%s (real=%.2f fit=%.2f) %.0fms",
                track_id,
                result.decision,
                result.category,
                result.water_surface_condition,
                result.is_real_trash_prob,
                result.fits_basket_prob,
                latency_ms,
            )
            return result
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self._total_errors += 1
            self._last_latency_ms = latency_ms
            self._last_error = str(exc)
            logger.warning(
                "clef-2 error for %s (falling back to generic_debris): %s", track_id, exc
            )
            return self.fallback_result(track_id, reason=f"clef2_error: {exc}")
        finally:
            async with self._lock:
                self._in_flight = False

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

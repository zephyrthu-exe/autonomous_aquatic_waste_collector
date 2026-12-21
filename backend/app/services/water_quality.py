"""Combined water quality grading engine.

Merges:
- TDS Meter v1.0 (`tds_ppm`)
- DS18B20 water temperature (`temperature_c`)
- Optional pH (`ph`) & turbidity (`turbidity_ntu`) probes if installed
- VLM visual `water_surface_condition` (from `clef-2`)
- Detected floating trash count / density
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import time
from typing import Any

WATER_SURFACE_CONDITIONS: tuple[str, ...] = (
    "clear",
    "murky",
    "algae_bloom",
    "oil_sheen",
    "foam",
    "debris_heavy",
    "unknown",
)

# Visual surface condition scores (0..100)
_SURFACE_SCORES: dict[str, float] = {
    "clear": 95.0,
    "murky": 58.0,
    "foam": 42.0,
    "algae_bloom": 35.0,
    "debris_heavy": 25.0,
    "oil_sheen": 15.0,
}

# Weights across available dimensions (automatically renormalized when sensors are omitted)
_WEIGHTS: dict[str, float] = {
    "tds": 0.40,
    "temperature": 0.15,
    "surface": 0.20,
    "trash": 0.15,
    "ph": 0.05,
    "turbidity": 0.05,
}


@dataclass(frozen=True, slots=True)
class WaterQualityAssessment:
    """Unified water quality grade produced by combining sensor & vision signals."""

    score: float
    grade: str
    rating: str
    source: str
    tds_ppm: float | None
    temperature_c: float | None
    ph: float | None
    turbidity_ntu: float | None
    water_surface_condition: str
    trash_count: int
    summary: str
    factors: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 1),
            "grade": self.grade,
            "rating": self.rating,
            "source": self.source,
            "tds_ppm": None if self.tds_ppm is None else round(self.tds_ppm, 1),
            "temperature_c": None if self.temperature_c is None else round(self.temperature_c, 1),
            "temp_c": None if self.temperature_c is None else round(self.temperature_c, 1),
            "ph": None if self.ph is None else round(self.ph, 2),
            "turbidity_ntu": None if self.turbidity_ntu is None else round(self.turbidity_ntu, 1),
            "water_surface_condition": self.water_surface_condition,
            "trash_count": self.trash_count,
            "summary": self.summary,
            "factors": self.factors,
        }


def _score_tds(tds_ppm: float) -> float:
    """Score TDS Meter v1.0 reading (ppm) on a 0..100 scale."""
    tds = max(0.0, float(tds_ppm))
    if tds <= 150.0:
        return 100.0
    if tds <= 250.0:
        return 100.0 - (tds - 150.0) * 0.15  # 100 -> 85
    if tds <= 350.0:
        return 85.0 - (tds - 250.0) * 0.25   # 85 -> 60
    if tds <= 500.0:
        return 60.0 - (tds - 350.0) * 0.20   # 60 -> 30
    return max(5.0, 30.0 - (tds - 500.0) * 0.05)


def _score_temperature(temp_c: float) -> float:
    """Score DS18B20 surface water temperature (°C) on a 0..100 scale."""
    t = float(temp_c)
    if 20.0 <= t <= 28.0:
        return 95.0
    if 16.0 <= t < 20.0:
        return 95.0 - (20.0 - t) * 7.5       # 95 -> 65
    if 28.0 < t <= 32.0:
        return 95.0 - (t - 28.0) * 7.5       # 95 -> 65
    if 32.0 < t <= 38.0:
        return 65.0 - (t - 32.0) * 8.0       # 65 -> 17
    if 10.0 <= t < 16.0:
        return 65.0 - (16.0 - t) * 6.0       # 65 -> 29
    return 15.0


def _score_ph(ph: float) -> float:
    """Score optional pH probe reading (0..14) on a 0..100 scale."""
    val = float(ph)
    if 6.5 <= val <= 8.5:
        return 95.0
    dist = min(abs(val - 6.5), abs(val - 8.5))
    return max(5.0, 95.0 - dist * 25.0)


def _score_turbidity(ntu: float) -> float:
    """Score optional turbidity probe reading (NTU) on a 0..100 scale."""
    val = max(0.0, float(ntu))
    if val <= 5.0:
        return 95.0
    if val <= 25.0:
        return 95.0 - (val - 5.0) * 1.5      # 95 -> 65
    if val <= 100.0:
        return 65.0 - (val - 25.0) * 0.5     # 65 -> 27.5
    return max(5.0, 27.5 - (val - 100.0) * 0.1)


def _score_trash_count(trash_count: int) -> float:
    """Score visible floating trash load (number of confirmed/collected pieces)."""
    count = max(0, int(trash_count))
    if count == 0:
        return 100.0
    if count == 1:
        return 80.0
    if count == 2:
        return 64.0
    if count <= 4:
        return 48.0
    if count <= 7:
        return 30.0
    return 15.0


def grade_from_score(score: float) -> tuple[str, str]:
    """Convert numeric 0..100 score into letter grade and bilingual Burmese/English rating."""
    s = max(0.0, min(100.0, float(score)))
    if s >= 85.0:
        return "A", "ကောင်းမွန် (Excellent)"
    if s >= 70.0:
        return "B", "ကောင်းမွန် (Good)"
    if s >= 50.0:
        return "C", "အလယ်အလတ် (Moderate)"
    if s >= 30.0:
        return "D", "ညစ်ညမ်း (Poor)"
    return "F", "အလွန်ညစ်ညမ်း (Critical)"


def normalize_surface_condition(condition: str | None) -> str:
    if not condition:
        return "unknown"
    cleaned = str(condition).strip().lower()
    return cleaned if cleaned in WATER_SURFACE_CONDITIONS else "unknown"


def assess_water_quality(
    *,
    tds_ppm: float | None = None,
    temperature_c: float | None = None,
    ph: float | None = None,
    turbidity_ntu: float | None = None,
    water_surface_condition: str | None = None,
    trash_count: int = 0,
    data_source: str = "hardware",
) -> WaterQualityAssessment:
    """Compute a weighted combined water quality assessment across all available inputs."""
    surface = normalize_surface_condition(water_surface_condition)
    count = max(0, int(trash_count or 0))

    weighted_sum = 0.0
    total_weight = 0.0
    factors: dict[str, Any] = {}

    if tds_ppm is not None:
        s = _score_tds(tds_ppm)
        weighted_sum += s * _WEIGHTS["tds"]
        total_weight += _WEIGHTS["tds"]
        factors["tds"] = {"value_ppm": round(float(tds_ppm), 1), "score": round(s, 1)}

    if temperature_c is not None:
        s = _score_temperature(temperature_c)
        weighted_sum += s * _WEIGHTS["temperature"]
        total_weight += _WEIGHTS["temperature"]
        factors["temperature"] = {"value_c": round(float(temperature_c), 1), "score": round(s, 1)}

    has_vlm_surface = surface in _SURFACE_SCORES
    if has_vlm_surface:
        s = _SURFACE_SCORES[surface]
        weighted_sum += s * _WEIGHTS["surface"]
        total_weight += _WEIGHTS["surface"]
        factors["surface"] = {"condition": surface, "score": round(s, 1)}

    if ph is not None:
        s = _score_ph(ph)
        weighted_sum += s * _WEIGHTS["ph"]
        total_weight += _WEIGHTS["ph"]
        factors["ph"] = {"value": round(float(ph), 2), "score": round(s, 1)}

    if turbidity_ntu is not None:
        s = _score_turbidity(turbidity_ntu)
        weighted_sum += s * _WEIGHTS["turbidity"]
        total_weight += _WEIGHTS["turbidity"]
        factors["turbidity"] = {"value_ntu": round(float(turbidity_ntu), 1), "score": round(s, 1)}

    trash_score = _score_trash_count(count)
    weighted_sum += trash_score * _WEIGHTS["trash"]
    total_weight += _WEIGHTS["trash"]
    factors["trash"] = {"count": count, "score": round(trash_score, 1)}

    score = weighted_sum / total_weight if total_weight > 0 else 50.0
    grade, rating = grade_from_score(score)

    effective_source = f"{data_source}+vlm" if has_vlm_surface else data_source

    parts: list[str] = []
    if tds_ppm is not None:
        parts.append(f"TDS {float(tds_ppm):.0f} ppm")
    if temperature_c is not None:
        parts.append(f"Temp {float(temperature_c):.1f}°C")
    if ph is not None:
        parts.append(f"pH {float(ph):.1f}")
    if turbidity_ntu is not None:
        parts.append(f"Turbidity {float(turbidity_ntu):.1f} NTU")
    if has_vlm_surface:
        parts.append(f"Surface {surface}")
    if count > 0:
        parts.append(f"Trash {count}")

    metrics_str = ", ".join(parts) if parts else "No sensor data"
    summary = f"{metrics_str} | Grade {grade} ({score:.0f}/100 - {rating})"

    return WaterQualityAssessment(
        score=score,
        grade=grade,
        rating=rating,
        source=effective_source,
        tds_ppm=None if tds_ppm is None else float(tds_ppm),
        temperature_c=None if temperature_c is None else float(temperature_c),
        ph=None if ph is None else float(ph),
        turbidity_ntu=None if turbidity_ntu is None else float(turbidity_ntu),
        water_surface_condition=surface,
        trash_count=count,
        summary=summary,
        factors=factors,
    )


def simulate_water_quality(
    boat_x: float,
    boat_z: float,
    time_sec: float | None = None,
    *,
    water_surface_condition: str | None = None,
    trash_count: int = 0,
) -> dict[str, Any]:
    """Simulate spatial canal water quality for --mock fallback mode.

    Aligned with digital-twin-sim/src/adapters/SimulationAdapter.ts.
    """
    t = time.time() % 3600.0 if time_sec is None else float(time_sec)
    drain1 = math.exp(-((boat_x + 6.0) ** 2 + (boat_z + 4.8) ** 2) / 14.0) * 145.0
    drain2 = math.exp(-((boat_x - 5.2) ** 2 + (boat_z - 4.7) ** 2) / 16.0) * 120.0
    mid_plume = math.exp(-((boat_x - 1.2) ** 2 + boat_z ** 2) / 22.0) * 58.0
    ambient = math.sin(boat_x * 0.25 + t * 0.12) * 12.0 + math.cos(boat_z * 0.42 - t * 0.08) * 9.0
    jitter = math.sin(t * 1.7 + boat_x * 3.1) * 3.0
    tds_ppm = int(round(max(120.0, min(520.0, 178.0 + drain1 + drain2 + mid_plume + ambient + jitter))))

    sun_warmth = math.sin(boat_x * 0.18) * 0.45 + math.cos(boat_z * 0.3) * 0.35
    ripple = math.sin(t * 0.25) * 0.08
    temp_c = round(24.6 + sun_warmth + ripple, 1)

    ph = round(max(6.4, min(8.2, 7.45 - (tds_ppm - 180.0) / 480.0)), 1)

    assessment = assess_water_quality(
        tds_ppm=float(tds_ppm),
        temperature_c=temp_c,
        ph=ph,
        water_surface_condition=water_surface_condition,
        trash_count=trash_count,
        data_source="simulated",
    )
    return assessment.to_dict()

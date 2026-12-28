from __future__ import annotations

import math
from typing import Any


EARTH_RADIUS_NM = 3440.065


def haversine_nm(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    value = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_NM * math.asin(min(1, math.sqrt(value)))


def _project_fraction(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> tuple[float, float]:
    """Return along-segment fraction and approximate cross-track distance in NM."""
    mean_lat = math.radians((start[0] + end[0] + point[0]) / 3)
    scale = max(0.15, math.cos(mean_lat))
    ax, ay = start[1] * scale, start[0]
    bx, by = end[1] * scale, end[0]
    px, py = point[1] * scale, point[0]
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    fraction = 0.0 if denom == 0 else ((px - ax) * dx + (py - ay) * dy) / denom
    fraction = max(0.0, min(1.0, fraction))
    near_x, near_y = ax + fraction * dx, ay + fraction * dy
    distance_degrees = math.hypot(px - near_x, py - near_y)
    return fraction, distance_degrees * 60


def _position(latitude: Any, longitude: Any) -> tuple[float, float] | None:
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


class RouteProgressTracker:
    """Track progress and the estimated active SimBrief leg from the same geometry.

    Named waypoint support adapted from Mike (@m-adamo), Discussion #4.
    This is a geometric estimate, not the aircraft FMS's active leg.
    """

    def __init__(self) -> None:
        self.route_id: str | None = None
        self.points: list[tuple[float, float]] = []
        self.identifiers: list[str] = []
        self.segment_lengths: list[float] = []
        self.total_nm = 0.0
        self.progress: float | None = None
        self.next_waypoint_index: int | None = None
        self.next_waypoint_name: str | None = None
        self.next_waypoint_distance: float | None = None
        self.arrived = False
        self._active_leg: int | None = None
        self._signature: tuple[Any, ...] | None = None

    def _clear_waypoint(self) -> None:
        self.next_waypoint_index = None
        self.next_waypoint_name = None
        self.next_waypoint_distance = None

    def set_plan(self, plan: dict[str, Any] | None) -> bool:
        route_id = str((plan or {}).get("id") or "")
        points: list[tuple[float, float]] = []
        names: list[str] = []
        for raw in (plan or {}).get("routePoints") or []:
            if not isinstance(raw, dict):
                continue
            point = _position(raw.get("lat"), raw.get("lon"))
            if point is None:
                continue
            name = str(raw.get("ident") or "").strip()
            if points and haversine_nm(points[-1], point) <= 0.1:
                # Keep the original airport/fix identifier when duplicated in navlog.
                if name and not names[-1]:
                    names[-1] = name
                continue
            points.append(point)
            names.append(name)
        try:
            planned_total = float((plan or {}).get("distanceNm") or 0)
        except (TypeError, ValueError, OverflowError):
            planned_total = 0
        if not math.isfinite(planned_total):
            planned_total = 0
        signature = (route_id, tuple(points), tuple(names), planned_total)
        if signature == self._signature:
            return False
        self._signature = signature
        self.route_id = route_id
        self.points = points
        self.identifiers = names
        self.segment_lengths = [
            haversine_nm(points[index], points[index + 1])
            for index in range(max(0, len(points) - 1))
        ]
        computed_total = sum(self.segment_lengths)
        self.total_nm = planned_total if planned_total > 1 else computed_total
        self.progress = None
        self.arrived = False
        self._active_leg = None
        self._clear_waypoint()
        return True

    def update(self, latitude: float | None, longitude: float | None) -> float | None:
        current = _position(latitude, longitude)
        self._clear_waypoint()
        if current is None or not self.segment_lengths:
            return self.progress
        if self.arrived:
            return self.progress
        cumulative = 0.0
        # (cross-track nm, route percentage, segment index, along-leg fraction)
        candidates: list[tuple[float, float, int, float]] = []
        computed_total = sum(self.segment_lengths)
        for index, segment_nm in enumerate(self.segment_lengths):
            fraction, cross_track_nm = _project_fraction(
                current, self.points[index], self.points[index + 1]
            )
            along = cumulative + fraction * segment_nm
            candidates.append((cross_track_nm, 100 * along / computed_total, index, fraction))
            cumulative += segment_nm

        # Avoid rewinding the active leg when crossing/overlapping the route.
        # Prefer a nearby continuation when several legs are geometrically ambiguous.
        eligible = [c for c in candidates if self._active_leg is None or c[2] >= self._active_leg]
        best = min(eligible, key=lambda c: (c[0], c[2]))
        if self._active_leg is not None:
            near = [c for c in eligible if c[0] <= best[0] + 0.25]
            best = min(near, key=lambda c: (c[2], c[0]))
        # At a shared fix, advance onto the following leg, including exact ties.
        if best[3] >= 0.999 and best[2] + 1 < len(candidates):
            following = candidates[best[2] + 1]
            if following[0] <= best[0] + 0.25:
                best = following
        self._active_leg = best[2]
        raw = best[1]
        remaining = haversine_nm(current, self.points[-1])
        if self._active_leg == len(self.segment_lengths) - 1 and remaining < 1.5:
            self.arrived = True
            self.progress = 100.0
            return self.progress

        self.next_waypoint_index = self._active_leg + 1
        self.next_waypoint_name = self.identifiers[self.next_waypoint_index] or None
        self.next_waypoint_distance = haversine_nm(current, self.points[self.next_waypoint_index])
        if self.progress is None:
            self.progress = raw
        else:
            self.progress = max(self.progress, self.progress * 0.82 + raw * 0.18)
        self.progress = max(0.0, min(100.0, self.progress))
        return self.progress

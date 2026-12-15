"""Estimate lane coverage independently of the visible well outlines.

Regular bands can correct a noisy outline in either direction. Sparse or
irregular evidence only expands existing lanes. Neither path changes the
requested count or modifies source pixels.
"""

import math

import numpy as np
from PIL import Image

from .lane_evidence import band_signal, well_depth_profile
from .wells import DetectionResult, Well, _analysis_pixels, _bridge, _contrast_support, _runs, _well


def _typical_height(wells: tuple[Well, ...]) -> float | None:
    """Require several mutually consistent wells before borrowing their height."""
    if len(wells) < 3:
        return None
    heights = np.sort(np.array([well.bounds[3] - well.bounds[1] for well in wells]))
    # A lower median can be dominated by partial outlines. Look for the
    # largest consistent group, breaking ties in favor of substantial wells.
    # Bounds are integer pixels, so floor the tolerance before finding each
    # inclusive interval. Keep only its indices, rather than one potentially
    # N-element array per well when an exact count creates many narrow lanes.
    tolerance = np.floor(heights * 0.20).astype(heights.dtype)
    left = np.searchsorted(heights, heights - tolerance, side="left")
    right = np.searchsorted(heights, heights + tolerance, side="right")
    counts = right - left
    largest = int(counts.max())
    if largest < max(2, math.ceil(len(wells) * 0.6)):
        return None
    first = left + (counts - 1) // 2
    second = left + counts // 2
    medians = (heights[first].astype(float) + heights[second]) / 2
    return float(medians[counts == largest].max())


def _crisp_caps(pixels: np.ndarray, well: Well) -> bool:
    """Keep genuinely short, sharply bounded wells out of thickness repair."""
    left, top, right, bottom = well.bounds
    height, width = pixels.shape
    if top < 3 or bottom > height - 3:
        return True
    padding = max(3, (right - left) // 2)
    lo, hi = max(0, left - padding), min(width, right + padding)
    strip = pixels[top - 3:bottom + 3, lo:hi]
    noise = max(0.3, float(np.median(np.abs(np.diff(strip, axis=1))) / 0.954))
    # Compare the cap with immediately adjacent rows at the same x positions;
    # this cancels horizontal background gradients without rescaling pixels.
    inner_top = np.median(pixels[top:min(top + 3, bottom), left:right], axis=0)
    outer_top = np.median(pixels[top - 3:top, left:right], axis=0)
    inner_bottom = np.median(pixels[max(top, bottom - 3):bottom, left:right], axis=0)
    outer_bottom = np.median(pixels[bottom:bottom + 3, left:right], axis=0)
    return all(float(np.quantile(np.abs(delta), 0.7)) >= noise * 5
               for delta in (inner_top - outer_top, inner_bottom - outer_bottom))


def _band_span(
    pixels: np.ndarray, well: Well, low: int, high: int, typical: float,
) -> tuple[int, int] | None:
    """Find sustained downstream contrast overlapping this well's lane.

    Horizontal background subtraction handles bright and dark bands. A row
    must contain multiple adjacent signal pixels, and a run must persist over
    several rows. Features continuing through the whole search window (e.g.
    vertical scratches) do not establish lane borders.
    """
    left, top, right, bottom = well.bounds
    height, width = pixels.shape
    start_x = right + max(4, round(min(height, width) * 0.012))
    end_x = width - max(2, round(width * 0.01))
    if end_x - start_x < 12 or high - low < 5:
        return None
    # Bounded horizontal sampling keeps large TIFFs responsive while retaining
    # vertical pixel precision. The input image itself is never resampled.
    stride = max(1, (end_x - start_x) // 1600)
    strip = pixels[low:high, start_x:end_x:stride]
    radius = max(5, min(strip.shape[1] // 4, round((right - left) * 1.5 / stride)))
    _, adjacent = band_signal(strip, radius, sigma=3.5)
    minimum = max(5, round(min(bottom - top, typical) * 0.25))
    gap = max(1, min(3, round(typical * 0.025)))
    supported_rows = np.zeros(high - low, dtype=bool)
    # Test vertical support separately at each x position. A tall scratch in
    # one column must not join otherwise separate bands into an all-row run.
    for column in np.flatnonzero(np.count_nonzero(adjacent, axis=0) >= minimum):
        for a, b in _runs(_bridge(adjacent[:, column], gap)):
            if b - a < minimum or b - a > typical * 1.8:
                continue
            if (a == 0 and low > 0) or (b == high - low and high < height):
                continue
            overlap = min(low + b, bottom) - max(low + a, top)
            if overlap >= max(3, min(bottom - top, b - a) * 0.25):
                supported_rows[a:b] = True
    active = _bridge(supported_rows, gap)
    candidates = []
    for a, b in _runs(active):
        a, b = low + a, low + b
        if b - a < minimum or b - a > typical * 1.8:
            continue
        if (a <= low and low > 0) or (b >= high and high < height):
            continue
        overlap = min(b, bottom) - max(a, top)
        if overlap < max(3, min(bottom - top, b - a) * 0.25):
            continue
        candidates.append((a, b))
    if not candidates:
        return None
    return min(a for a, _ in candidates), max(b for _, b in candidates)


def _regular_spans(wells, points, bands) -> dict[int, tuple[int, int]]:
    """Fit a common pitch and thickness only where independent bands agree."""
    count = len(wells)
    minimum = min(count, max(3, math.ceil(count * 0.6)))
    if count < 2 or len(bands) < minimum:
        return {}
    start, end = points[0][1], points[1][1]
    spacing = (end - start) / count
    # One vote per requested position. A ladder can have several clusters
    # when some of its bands are faint or fragmented.
    # With only two lanes no third point can validate the pitch. Require
    # both bands to be close to the centers implied by the selection.
    tolerance = 0.2 if count == 2 else 0.42
    matches = {}
    for a, b in sorted(bands, key=lambda span: span[1] - span[0]):
        position = ((a + b) / 2 - start) / spacing
        slot = math.floor(position)
        if (0 <= slot < count and abs(position - slot - 0.5) <= tolerance
                and spacing * 0.3 <= b - a <= spacing):
            matches[slot] = (a, b)
    if len(matches) < minimum:
        return {}
    slots = np.array(list(matches))
    edges = np.array(list(matches.values()))
    centers = edges.mean(axis=1)
    heights = edges[:, 1] - edges[:, 0]
    # Reject isolated dirt and require a majority with compatible heights
    # and centers before allowing a fit to shrink or move any lane.
    typical = float(np.median(heights))
    pitch, phase = np.polyfit(slots, centers, 1)
    aligned = np.abs(centers - (phase + pitch * slots)) <= max(2, spacing * 0.08)
    inliers = aligned & (np.abs(heights - typical) <= typical * 0.2)
    support = np.count_nonzero(inliers)
    if support < minimum:
        return {}
    # Blend in well centers only when they corroborate the band. A partial
    # rim at one end of the guide must not pull the entire fit sideways.
    anchors = np.array([wells[i].center[1] for i in slots])
    agree = np.abs(anchors - centers) <= spacing * 0.06
    centers[agree] = (centers[agree] + anchors[agree]) / 2
    pitch, phase = np.polyfit(slots[inliers], centers[inliers], 1)
    if (pitch < spacing * 0.8 or pitch > spacing * 1.25
            or abs(phase - start - spacing / 2) > spacing * 0.42
            or abs(phase + (count - 1) * pitch - end + spacing / 2) > spacing * 0.42):
        return {}
    typical = float(np.median(heights[inliers]))
    # A small edge allowance covers blurred tips. Leave room between lanes,
    # and keep genuinely broader bands even if they exceed the common size.
    size = min(math.floor(pitch) - 1, round(typical) + 2 * max(1, round(typical * 0.02)))
    spans = {}
    # A ladder at the end of a long row can be narrower than the samples.
    # Once the other bands establish the pitch, use that ladder to position
    # its own label without letting it move the rest of the row.
    usable = aligned & (heights >= typical * 0.8)
    if support >= 4:
        ends = (slots == 0) | (slots == count - 1)
        nearby = np.abs(centers - (phase + pitch * slots)) <= pitch * 0.18
        usable |= ends & nearby & (heights >= typical * 0.7)
    for index in slots[usable]:
        i = int(index)
        center = phase + pitch * i
        a, b = matches[i]
        # Shift the margin before growing the box. A band just off center
        # can still fit at the same thickness as its neighbors.
        top = min(a, max(b - size, round(center - size / 2)))
        spans[i] = (top, max(top + size, b))
    # Keep the label for a single empty position halfway between the two
    # adjacent bands. Never extrapolate missing positions past either end.
    if support >= 4:
        for i in range(1, count - 1):
            if i in matches or i - 1 not in spans or i + 1 not in spans:
                continue
            previous = sum(spans[i - 1]) / 2
            following = sum(spans[i + 1]) / 2
            if abs(following - previous - 2 * pitch) <= pitch * 0.15:
                top = round((previous + following - size) / 2)
                spans[i] = (top, top + size)
    return spans


def _align_outlines(pixels, points, wells, spans, inferred_slots):
    """Recheck soft outlines against local rim evidence at fitted positions."""
    from .regular_wells import _guide_x

    # Measure both edges relative to the guide so a tilted comb stays tilted.
    offsets = np.array([np.array(well.bounds[::2]) - _guide_x(points, well.center[1])
                        for well in wells])
    rims = np.median(offsets, axis=0)
    depth = rims[1] - rims[0]
    consistent = np.max(np.abs(offsets - rims), axis=1) <= max(2, depth * 0.15)
    shared_rims = np.count_nonzero(consistent) >= max(3, len(wells) * 0.6)
    if shared_rims:
        # A guide close to one wall can repeatedly miss the opposite rim.
        # Recheck over the fitted rows, where a partial well no longer
        # contributes the wrong background. Keep the corroborated edge.
        measured = well_depth_profile(pixels, points, list(spans.values()))
        if measured is not None:
            extensions = (rims[0] - measured[0], measured[1] - rims[1])
            if max(extensions) > max(depth * 0.5, 2 * abs(min(extensions))):
                side = int(np.argmax(extensions))
                rims[side] = measured[side]
                depth = rims[1] - rims[0]
                consistent |= np.max(np.abs(offsets - rims), axis=1) <= depth * 0.15
    adjusted = list(wells)
    regular = {}
    inferred = []
    for i, (a, b) in spans.items():
        left, top, right, bottom = wells[i].bounds
        # Sharply bounded wells keep their own geometry. Check for wider
        # bands individually, without adding the grid's blur allowance.
        if i not in inferred_slots and _crisp_caps(pixels, wells[i]):
            continue
        a, b = max(0, a), min(pixels.shape[0], b)
        regular[i] = (a, b)
        if shared_rims and (consistent[i] or right - left < depth * 0.75):
            x = _guide_x(points, (a + b) / 2)
            lo, hi = max(0, round(x + rims[0])), min(pixels.shape[1], round(x + rims[1]))
            if lo < hi and lo < right and hi > left:
                left, right = lo, hi
        candidate = _well((left, a, right, b))
        # A fragmented well can have intact ends but a missing middle.
        cap = max(3, round((b - a) / 4))
        if i in inferred_slots or _contrast_support(pixels, candidate) or (
            b - a >= 2 * cap
            and _contrast_support(pixels, _well((left, a, right, a + cap)))
            and _contrast_support(pixels, _well((left, b - cap, right, b)))
        ):
            adjusted[i] = candidate
        elif (not a <= wells[i].center[1] < b
              or (i - 1 in spans and top < spans[i - 1][1] <= a)
              or (i + 1 in spans and b <= spans[i + 1][0] < bottom)):
            # A merged outline can have its center inside the correct lane
            # while still swallowing the next band. Keep the separate fits
            # when the two bands have a clear boundary.
            adjusted[i] = candidate
            inferred.append(i + 1)
    if any(a.bounds[3] > b.bounds[1] for a, b in zip(adjusted, adjusted[1:])):
        return wells, {}, []
    return tuple(adjusted), regular, inferred


def refine_lanes(
    image: Image.Image, result: DetectionResult, *, pixels: np.ndarray | None = None,
    workflow_orientation="wells_left", points=None, bands=(), inferred_slots=frozenset(),
) -> DetectionResult:
    """Fit regular lanes when supported, otherwise refine individual wells."""
    from .workflow_orientation import is_top, orientation_text, swap_bounds, swap_point

    if is_top(workflow_orientation):
        transformed = DetectionResult(
            tuple(Well(swap_bounds(well.bounds), swap_point(well.center)) for well in result.wells),
            tuple(swap_bounds(lane) for lane in result.lanes), result.warnings,
        )
        refined = refine_lanes(image.transpose(Image.Transpose.TRANSPOSE), transformed,
                               pixels=None if pixels is None else pixels.T, bands=bands, inferred_slots=inferred_slots,
                               points=tuple(map(swap_point, points)) if points else None)
        return DetectionResult(
            tuple(Well(swap_bounds(well.bounds), swap_point(well.center)) for well in refined.wells),
            tuple(swap_bounds(lane) for lane in refined.lanes),
            tuple(orientation_text(warning, workflow_orientation) for warning in refined.warnings),
        )
    wells = result.wells
    if not wells:
        return result
    if pixels is None:
        pixels = _analysis_pixels(image)
    height, width = pixels.shape
    typical = _typical_height(wells)
    warnings = result.warnings
    regular = _regular_spans(wells, points, bands) if points is not None else {}
    if regular:
        wells, regular, inferred = _align_outlines(pixels, points, wells, regular, inferred_slots)
        if inferred:
            numbers = ", ".join(map(str, inferred))
            warnings = (*warnings, f"Review wells inferred from band spacing ({numbers}). Their outlines lack local support.")
    # Separate fitted lanes at their own midpoints. A broken rim could put
    # the midpoint between two measured wells inside a real band.
    separators = [0]
    for i, (first, second) in enumerate(zip(wells, wells[1:])):
        a, b = regular.get(i, first.bounds[1::2])
        c, d = regular.get(i + 1, second.bounds[1::2])
        midpoint = round((a + b + c + d) / 4)
        separators.append(max(first.bounds[3], min(second.bounds[1], midpoint)))
    separators.append(height)
    lanes = []
    repaired = False
    uncertain = any("Low contrast" in warning for warning in result.warnings)
    for index, well in enumerate(wells):
        left, top, right, bottom = well.bounds
        if index in regular:
            a, b = regular[index]
            a, b = max(separators[index], a), min(separators[index + 1], b)
            if a < b:
                lanes.append((left, a, width, b))
                continue
        reference = typical or float(bottom - top)
        allowance = max(4, round(reference * 0.65))
        low = max(separators[index], top - allowance)
        high = min(separators[index + 1], bottom + allowance)
        span = _band_span(pixels, well, low, high, reference)
        lane_top, lane_bottom = top, bottom
        if span is not None:
            lane_top, lane_bottom = min(top, span[0]), max(bottom, span[1])
        if (typical is not None and uncertain and bottom - top < typical * 0.65
                and not _crisp_caps(pixels, well)):
            center = (span[0] + span[1]) / 2 if span is not None else well.center[1]
            lane_top = min(lane_top, max(low, math.floor(center - typical / 2)))
            lane_bottom = max(lane_bottom, min(high, math.ceil(center + typical / 2)))
            repaired = True
        lanes.append((left, int(lane_top), width, int(lane_bottom)))
    if repaired:
        warnings = (*warnings, "Unusually thin lane borders were expanded using nearby lane thickness; review their coverage.")
    return DetectionResult(wells, tuple(lanes), warnings)

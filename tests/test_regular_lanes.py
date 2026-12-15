"""Automatic lanes on a regular comb with faint, fragmented well rims."""

import numpy as np
from PIL import Image, ImageFilter
import pytest

from gel_analyzer.lane_refinement import refine_lanes
from gel_analyzer.wells import DetectionResult, Well, detect_wells
from gel_analyzer.workflow_orientation import swap_point


CENTERS = 54 + 64 * np.arange(7)
BAND_CENTERS = CENTERS + (0, 1, -1, 0, 1, -1, 0)


def _soft_gel(polarity, *, merge=False):
    rows, cols = np.mgrid[:530, :720]
    pixels = 132 + 5 * np.sin(cols / 90) + 2 * np.cos(rows / 70)
    # The wells have slightly uneven visible ends. Only two fragments of
    # the ladder well remain, even though its bands are full size.
    starts = CENTERS - 26 + (-3, 1, 0, -2, 2, -1, 0)
    ends = CENTERS + 26 + (2, 2, 3, -1, 2, 4, 3)
    if merge:
        # The split ladder and a merged pair cancel out in the raw count.
        ends[2] = CENTERS[2] + 32
        starts[3] = CENTERS[3] - 31
    for x in (60, 75):
        for top, bottom in zip(starts, ends):
            pixels[top:bottom, x:x + 3] += 12
        pixels[CENTERS[0] - 11:CENTERS[0] + 9, x:x + 3] -= 12
    for index, center in enumerate(BAND_CENTERS):
        positions = (177,) if index == 5 else (248,)
        if index == 0:
            positions = (224, 245, 276, 307, 346, 390)
        for x in positions:
            pixels[center - 25:center + 25, x:x + 7] += polarity * (39 if index == 0 else 70)
    blurred = Image.fromarray(pixels.astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.5))
    noise = np.random.default_rng(17).normal(0, 1, pixels.shape)
    return Image.fromarray((np.asarray(blurred) + noise).astype(np.uint8))


@pytest.mark.parametrize("polarity,orientation,merge", [
    (-1, "wells_left", False), (1, "wells_top", False), (-1, "wells_left", True),
])
def test_regular_lanes_cover_bands_despite_rim_noise_and_guide_jitter(polarity, orientation, merge):
    image = _soft_gel(polarity, merge=merge)
    if orientation == "wells_top":
        image = image.transpose(Image.Transpose.TRANSPOSE)
    proposals = []
    for shift in (0, -3, 3):
        guide = ((69 + shift, 18 + shift), (69 + shift, 470 + shift))
        if orientation == "wells_top":
            guide = tuple(swap_point(point) for point in guide)
        result = detect_wells(image, guide, expected_count=7, workflow_orientation=orientation)

        assert len(result.lanes) == len(result.wells) == 7
        axis = 0 if orientation == "wells_top" else 1
        spans = np.asarray(result.lanes)[:, axis::2]
        proposals.append(spans)
        starts, ends = spans.T
        # Allow a pixel at a blurred edge and a small margin around each
        # 50-pixel band. The six ladder bands count as a single lane.
        coverage = np.minimum(ends, BAND_CENTERS + 25) - np.maximum(starts, BAND_CENTERS - 25)
        assert np.all(coverage >= 49)
        assert np.all(ends - starts <= 56)
        assert np.ptp(ends - starts) <= 4
        np.testing.assert_allclose(spans.mean(axis=1), CENTERS, atol=2)
        np.testing.assert_allclose([well.center[axis] for well in result.wells], CENTERS, atol=2)
    assert np.max(np.ptp(proposals, axis=0)) <= 3


def test_two_selected_lanes_keep_the_entire_ladder_and_exclude_the_next_lane():
    image = _soft_gel(-1)
    result = detect_wells(image, ((69, 18), (69, 149)), expected_count=2)

    assert len(result.lanes) == 2
    for lane, center in zip(result.lanes, BAND_CENTERS[:2]):
        assert center - 29 <= lane[1] <= center - 25
        assert center + 25 <= lane[3] <= center + 29


def test_broad_ladder_band_is_not_outvoted_by_many_narrower_bands():
    pixels = np.array(_soft_gel(-1))
    pixels[25:83, 455:463] = 92
    result = detect_wells(Image.fromarray(pixels), ((69, 18), (69, 470)), expected_count=7)

    assert result.lanes[0][1] <= 25 and result.lanes[0][3] >= 83
    assert all(lane[3] - lane[1] <= 56 for lane in result.lanes[1:])


def test_regular_fit_leaves_an_empty_well_and_covers_an_unusually_wide_band():
    pixels = np.full((460, 360), 128, dtype=np.uint8)
    centers = [45, 115, 185, 255, 325, 395]
    for i, center in enumerate(centers):
        pixels[center - 19:center + 19, 33:52] = 195
        if i != 2:
            half = 29 if i == 4 else 21
            pixels[center - half:center + half, 185:192] = 50
    result = detect_wells(Image.fromarray(pixels), ((42, 20), (42, 420)), expected_count=6)

    assert [w.bounds[1::2] for w in result.wells] == [(c - 19, c + 19) for c in centers]
    assert result.lanes[2][1::2] == (166, 204)
    assert result.lanes[4][1] <= 296 and result.lanes[4][3] >= 354
    assert all(a[3] <= b[1] for a, b in zip(result.lanes, result.lanes[1:]))


def _refine_soft_outlines(rows, bands, *, inferred_slots=frozenset()):
    """Isolate the fit from well discovery with indistinct well rims."""
    image = Image.new("L", (300, 700), color=120)
    wells = tuple(Well((30, a, 50, b), (40, (a + b) / 2)) for a, b in rows)
    lanes = tuple((30, a, 300, b) for a, b in rows)
    return refine_lanes(image, DetectionResult(wells, lanes),
                        points=((40, 0), (40, 700)), bands=bands, inferred_slots=inferred_slots)


def test_merged_soft_outline_does_not_move_labels_off_separate_bands():
    centers = np.arange(50, 700, 100)
    bands = [(int(c - 36), int(c + 36)) for c in centers]
    rows = bands.copy()
    # The merged well still has its center inside the first fitted span,
    # but it overlaps the next fitted lane. A small fragment follows it.
    rows[2:4] = [(201, 361), (361, 389)]
    result = _refine_soft_outlines(rows, bands)
    np.testing.assert_allclose(np.mean(np.array(result.lanes)[:, 1::2], axis=1), centers, atol=1)
    assert all(a.bounds[3] <= b.bounds[1] for a, b in zip(result.wells, result.wells[1:]))
    assert any("inferred" in warning for warning in result.warnings)


def test_narrow_ladder_and_empty_position_keep_their_label_spacing():
    centers = np.arange(50, 700, 100)
    rows = [(int(c - 28), int(c + 28)) for c in centers]
    rows[:2] = [(8, 32), (100, 146)]
    bands = [(32, 86)] + [(int(c - 36), int(c + 36)) for c in centers[2:]]
    result = _refine_soft_outlines(rows, bands)
    labels = np.mean(np.array(result.lanes)[:, 1::2], axis=1)
    np.testing.assert_allclose(labels, centers, atol=2)
    np.testing.assert_allclose(np.diff(labels), 100, atol=2)


def test_only_inferred_outline_at_image_edge_yields_to_the_fitted_center():
    bands = [(c - 35, c + 35) for c in range(50, 700, 100)]
    rows = [(0, 44), *bands[1:]]
    detected = _refine_soft_outlines(rows, bands)
    inferred = _refine_soft_outlines(rows, bands, inferred_slots={0})
    assert detected.wells[0].bounds[1::2] == (0, 44)
    assert inferred.wells[0].center[1] == 50
    assert np.mean(inferred.lanes[0][1::2]) == 50

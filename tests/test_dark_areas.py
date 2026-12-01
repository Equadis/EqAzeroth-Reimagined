"""Dark-area tone path: the real ToneChain.fxh executed on D3D11 WARP. See docs/phase2/DARK_AREAS.md for the measurements these protect."""
import numpy as np
import pytest

from chain import grey, tone_srgb

pytestmark = pytest.mark.needs_runner
OLD = {"EqDarkRestore": "0.0"}          # the behaviour before Phase 2
LEVELS = np.array([0.0, 0.01, 0.02, 0.03, 0.05, 0.08, 0.10, 0.15, 0.20, 0.30, 0.50, 0.80, 1.0])


def curve(overrides=None, look=True):
    return tone_srgb(grey(LEVELS), overrides, look)[:, 0]


def test_baseline_reproduces_the_measured_defects():
    """Guards the root-cause analysis: with the guard off, black is lifted and the toe crushes the dark mid-tones."""
    out = curve(OLD)
    assert out[0] > 0.04, "old chain lifts pure black to a grey wash (measured 0.048)"
    assert out[1] < out[3] + 0.005, "0.00..0.03 input is flattened to one grey"
    out_nolook = curve(OLD, look=False)
    assert out_nolook[4] < 0.025, "Lottes toe crushes sRGB 0.05 (measured 0.013)"


def test_black_stays_black():
    assert curve()[0] <= 0.002


def test_deep_shadows_keep_the_games_values():
    out = curve()
    deep = LEVELS <= 0.10
    assert np.max(np.abs(out[deep] - LEVELS[deep])) <= 0.012


def test_output_is_monotonic_with_no_inversion():
    fine = np.linspace(0, 1, 513)
    out = tone_srgb(grey(fine))[:, 0]
    assert np.all(np.diff(out) >= -1e-4), "a darker input must never come out brighter"


def test_bright_range_matches_the_previous_look():
    new, old = curve(), curve(OLD)
    bright = LEVELS >= 0.25
    assert np.max(np.abs(new[bright] - old[bright])) <= 0.004


def test_texture_contrast_survives_in_shadows():
    """Two neighbouring texels 20 percent apart must stay at least ~85 percent as far apart in the output."""
    lo = np.array([0.02, 0.03, 0.05, 0.08, 0.12, 0.2])
    a, b = tone_srgb(grey(lo))[:, 0], tone_srgb(grey(lo * 1.2))[:, 0]
    keep_new = (b - a) / (lo * 0.2)
    oa, ob = tone_srgb(grey(lo), OLD)[:, 0], tone_srgb(grey(lo * 1.2), OLD)[:, 0]
    keep_old = (ob - oa) / (lo * 0.2)
    assert np.all(keep_new >= 0.85), keep_new
    assert keep_old[0] < 0.2, "the old chain flattened this (the defect)"
    assert keep_new[0] > 5 * keep_old[0]


def test_hue_is_preserved_in_dark_colours():
    cols = np.array([[0.10, 0.06, 0.03], [0.04, 0.07, 0.09], [0.09, 0.03, 0.03], [0.05, 0.05, 0.12]], dtype=np.float32)
    out = tone_srgb(cols)
    for c, o in zip(cols, out):
        r_in, r_out = c / c.max(), o / o.max()
        assert np.max(np.abs(r_in - r_out)) <= 0.12, (c, o)


def test_nan_and_infinity_never_reach_the_screen():
    bad = np.array([[np.nan, 0.2, 0.2], [np.inf, 0.1, 0.1], [-np.inf, 0.3, 0.3], [0.2, 0.2, np.nan], [-5, -5, -5], [50, 50, 50]], dtype=np.float32)
    out = tone_srgb(bad)
    assert np.all(np.isfinite(out)) and out.min() >= 0.0 and out.max() <= 1.0


def test_sharpening_fades_out_in_the_dark():
    from chain import body
    import ear_hlsl as H
    g = np.array([0.0, 0.02, 0.04, 0.1, 0.2, 0.25, 0.5, 1.0], np.float32)
    v = np.stack([g, g, g, g], 1)
    w = H.run(body(["eq_sharpen_dark_weight"]), "float4 TEST(float4 v){ return eq_sharpen_dark_weight(v.rgb).xxxx; }", v)[:, 0]
    assert w[0] == 0 and w[1] == 0 and np.all(np.diff(w) >= 0) and w[-1] == 1.0


def test_very_dark_pixels_are_not_crushed_by_the_ldr_expansion():
    """pw_expand_ldr used to divide by max(luma, 1e-4): everything under linear 1e-4 (sRGB 0.0125) was darkened, up to 100 percent."""
    low = np.array([0.002, 0.004, 0.006, 0.008, 0.010, 0.012])
    out = tone_srgb(grey(low))[:, 0]
    assert np.max(np.abs(out - low)) <= 0.0015, out
    old_expand = tone_srgb(grey(low), {"EqDarkRestore": "0.0"})[:, 0]
    assert np.all(np.abs(old_expand - low) > 0.03), "with the guard off the look layer's floor lifts these (documented behaviour)"

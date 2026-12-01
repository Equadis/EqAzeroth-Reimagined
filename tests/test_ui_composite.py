"""UI isolation maths (UIComposite.fxh) on real HLSL, with synthetic world scenes that have UI elements over bright, dark, bloomed and
fogged backdrops. These test the compositing logic. They do NOT test the in-game capture (see docs/phase2/UI_ISOLATION.md)."""
import os

import numpy as np
import pytest

import ear_hlsl as H

pytestmark = pytest.mark.needs_runner
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FXH = os.path.join(ROOT, "EqShaders", "Shaders", "EqShaders", "UIComposite.fxh")


@pytest.fixture(scope="module")
def body():
    return H.extract(H.flatten(FXH), ["eq_ui_touched", "eq_ui_snapshot_composite", "eq_ui_over", "eq_ui_blend_srcalpha"])


def q8(x):
    return np.round(np.clip(x, 0, 1) * 255) / 255


def make_scene(w=96, h=64, seed=3):
    """Synthetic world (sky gradient, dark textured ground, a bright glare) plus UI elements drawn the way the client does:
    SRCALPHA/INVSRCALPHA over whatever is behind, in order, overlapping."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w] / np.array([h, w])[:, None, None]
    world = np.zeros((h, w, 3), np.float32)
    world[...] = np.stack([0.25 + 0.5 * (1 - yy), 0.35 + 0.45 * (1 - yy), 0.6 + 0.3 * (1 - yy)], -1)
    ground = yy > 0.55
    world[ground] = (0.03 + 0.05 * rng.random((ground.sum(), 1))) * np.array([1.0, 0.8, 0.6], np.float32)
    glare = np.exp(-(((xx - 0.7) / 0.08) ** 2 + ((yy - 0.3) / 0.08) ** 2))[..., None]
    world = q8(np.clip(world + glare * 1.5, 0, 1)).astype(np.float32)
    ui = [
        (4, 4, 40, 18, (0.9, 0.8, 0.2), 1.0),      # opaque bar
        (30, 10, 70, 30, (0.05, 0.05, 0.1), 0.5),  # translucent backdrop overlapping the bar
        (60, 40, 90, 60, (1.0, 1.0, 1.0), 0.25),   # faint white overlay over the bright region
        (10, 44, 30, 56, (0.0, 0.0, 0.0), 1.0),    # opaque black over dark ground
    ]
    return world, ui


def blend_ui(backdrop, ui):
    out = backdrop.copy()
    for x0, y0, x1, y1, rgb, a in ui:
        out[y0:y1, x0:x1] = q8(np.array(rgb, np.float32) * a + out[y0:y1, x0:x1] * (1 - a))
    return out


def effect(w):
    """Stand-in for 'the world effects' (bloom-like brighten + lift). Anything the UI must not inherit."""
    return np.clip(w * 1.25 + 0.04, 0, 1).astype(np.float32)


def composite(body, pre, fin, eff):
    h, w, _ = pre.shape
    rows = np.zeros((h * w * 3, 4), np.float32)
    rows[0::3, :3], rows[1::3, :3], rows[2::3, :3] = eff.reshape(-1, 3), pre.reshape(-1, 3), fin.reshape(-1, 3)
    out = H.run(body, "float4 TEST(float4 e, float4 p, float4 f){ return float4(eq_ui_snapshot_composite(e.rgb, p.rgb, f.rgb), 1); }", rows, stride=3)
    return out[:, :3].reshape(h, w, 3)


def test_snapshot_mode_never_modifies_ui_pixels(body):
    pre, ui = make_scene()
    fin = blend_ui(pre, ui)
    out = composite(body, pre, fin, effect(pre))
    touched = np.any(fin != pre, axis=2)
    assert touched.sum() > 500
    assert np.array_equal(q8(out[touched]), fin[touched]), "every pixel the UI drew over equals the client's own pixel"


def test_snapshot_mode_applies_effects_everywhere_else(body):
    pre, ui = make_scene()
    fin = blend_ui(pre, ui)
    eff = effect(pre)
    out = composite(body, pre, fin, eff)
    untouched = np.all(fin == pre, axis=2)
    assert untouched.sum() > 3000
    assert np.allclose(out[untouched], eff[untouched], atol=1e-6)


def test_overlap_and_alpha_are_preserved_exactly(body):
    pre, ui = make_scene()
    fin = blend_ui(pre, ui)
    overlap = np.zeros(pre.shape[:2], bool)
    overlap[10:18, 30:40] = True   # opaque bar under a translucent backdrop
    out = composite(body, pre, fin, effect(pre))
    assert np.array_equal(q8(out[overlap]), fin[overlap])


def test_effects_do_not_leak_into_the_ui_from_bright_or_dark_backdrops(body):
    pre, ui = make_scene()
    fin = blend_ui(pre, ui)
    out = composite(body, pre, fin, effect(pre))
    black = np.zeros(pre.shape[:2], bool)
    black[44:56, 10:30] = True      # opaque black UI over a dark textured backdrop: stays black
    assert out[black].max() == 0.0
    faint = np.zeros(pre.shape[:2], bool)
    faint[40:60, 60:90] = True      # faint white over a backdrop: the client's pixel, not an effect-brightened value
    assert np.array_equal(q8(out[faint]), fin[faint])


def test_unchanged_pixels_are_not_misdetected_as_ui(body):
    pre, _ = make_scene()
    out = composite(body, pre, pre.copy(), effect(pre))
    assert np.allclose(out, effect(pre), atol=1e-6)


def test_one_lsb_change_counts_as_ui_and_less_does_not(body):
    pre = np.full((1, 4, 3), 0.5, np.float32)
    fin = pre.copy()
    fin[0, 1] += 1 / 255
    fin[0, 2] += 0.4 / 255
    out = composite(body, pre, fin, np.full((1, 4, 3), 0.9, np.float32))
    assert np.allclose(out[0, 0], 0.9) and np.allclose(out[0, 1], fin[0, 1]) and np.allclose(out[0, 2], 0.9)


def test_premultiplied_layer_equals_clients_own_blend_for_any_alpha(body):
    """Mode B: out = ui.rgb + world * (1 - a), with ui.rgb = src * a, equals SRCALPHA/INVSRCALPHA over the effected world."""
    rng = np.random.default_rng(1)
    world = rng.random((256, 3), dtype=np.float32)
    src = rng.random((256, 3), dtype=np.float32)
    a = rng.random((256, 1), dtype=np.float32)
    rows = np.zeros((256 * 2, 4), np.float32)
    rows[0::2, :3] = world
    rows[1::2, :3], rows[1::2, 3:4] = src * a, a
    got = H.run(body, "float4 TEST(float4 w, float4 u){ return float4(eq_ui_over(w.rgb, u), 1); }", rows, stride=2)[:, :3]
    assert np.max(np.abs(got - (src * a + world * (1 - a)))) < 2e-6


def test_premultiplied_layer_clamps_alpha(body):
    rows = np.array([[0.3, 0.4, 0.5, 0.0], [0.9, 0.9, 0.9, 1.5]], np.float32)
    got = H.run(body, "float4 TEST(float4 w){ return float4(eq_ui_over(w.rgb, float4(0.2, 0.2, 0.2, w.w)), 1); }", rows)[:, :3]
    assert np.allclose(got[0], [0.5, 0.6, 0.7]) and np.allclose(got[1], 0.2)   # a=0 adds the premultiplied rgb; a=1.5 clamps to 1

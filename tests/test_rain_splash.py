"""Rain splash pixel shader (comfy/0002): the shader text in the patched Comfy source is compiled as ps_3_0 and its fade function is run
on WARP. The depth/level texture logic of the same shader needs the game's depth buffer and is NOT covered here."""
import os
import re
import shutil
import subprocess
import sys

import numpy as np
import pytest

import ear_hlsl as H

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPSTREAM = os.environ.get("EAR_COMFY_SRC")
pytestmark = pytest.mark.skipif(not UPSTREAM or not os.path.isdir(os.path.join(UPSTREAM or "", "src")), reason="EAR_COMFY_SRC (pinned, LF) not set")


@pytest.fixture(scope="module")
def shader(tmp_path_factory):
    d = tmp_path_factory.mktemp("rs") / "src"
    shutil.copytree(UPSTREAM, d, ignore=shutil.ignore_patterns(".git", "out", "media", "addon", "tests", "changelog"))
    r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", "ear_build.py"), "apply", str(d)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    text = open(os.path.join(d, "src", "water.cpp"), encoding="utf-8").read()
    m = re.search(r'kRainSplashPsHlsl\s*=\s*R"HLSL\((.*?)\)HLSL";', text, re.S)
    assert m
    return m.group(1)


def test_patched_splash_shader_compiles_as_ps_3_0(shader):
    ok, msg, slots = H.compile_ps3(shader, "main", "ps_3_0")
    assert ok, msg
    assert 0 < slots <= 512, "ps_3_0 static limit is 512 instruction slots, got %d" % slots


def test_patch_added_only_a_few_instructions(shader, tmp_path):
    """ps_3_0 allows 512 instruction slots and the stock splash shader already uses most of them. Guard the headroom."""
    ok, _, patched = H.compile_ps3(shader, "main", "ps_3_0")
    stock_text = open(os.path.join(UPSTREAM, "src", "water.cpp"), encoding="utf-8").read()
    stock = re.search(r'kRainSplashPsHlsl\s*=\s*R"HLSL\((.*?)\)HLSL";', stock_text, re.S).group(1)
    ok2, _, base = H.compile_ps3(stock, "main", "ps_3_0")
    assert ok and ok2
    assert patched - base <= 120, "the patch added %d slots (stock %d, patched %d, limit 512)" % (patched - base, base, patched)
    assert patched <= 500, "too close to the ps_3_0 limit of 512 slots: %d" % patched


def fade_fn(shader):
    m = re.search(r"(float EarSplashFade\(.*?\n\}\n)", shader, re.S)
    assert m, "EarSplashFade not found in the patched shader"
    return m.group(1)


def run_fade(shader, yards, end, start):
    v = np.stack([np.asarray(yards, np.float32), np.full(len(yards), end, np.float32), np.full(len(yards), start, np.float32), np.zeros(len(yards), np.float32)], 1)
    return H.run(fade_fn(shader), "float4 TEST(float4 v){ return EarSplashFade(v.x, v.y, v.z).xxxx; }", v)[:, 0]


def test_splash_distance_fade_curve(shader):
    y = np.linspace(0, 100, 201)
    f = run_fade(shader, y, 60.0, 0.6)
    assert f[0] == 1.0 and np.all(f[y <= 36.0] == 1.0)
    assert np.all(f[y >= 60.0] == 0.0)
    assert np.all(np.diff(f) <= 1e-6), "never fades back in with distance"
    assert 0.0 < f[np.argmin(np.abs(y - 48))] < 1.0


def test_splash_fade_is_off_when_the_limit_is_zero_and_never_nan(shader):
    y = np.array([0, 1, 50, 5000, np.inf, 1e30], np.float32)
    assert np.all(run_fade(shader, y, 0.0, 0.6) == 1.0)
    for end, start in [(0.0, 0.6), (0.4, 0.6), (60.0, 0.0), (60.0, 5.0), (60.0, -3.0), (400.0, 0.95)]:
        f = run_fade(shader, y, end, start)
        assert np.all(np.isfinite(f)) and f.min() >= 0.0 and f.max() <= 1.0, (end, start, f)


def shape_fn(shader):
    m = re.search(r"(float EarSplashShape\(.*?\n\}\n)", shader, re.S)
    assert m, "EarSplashShape not found (patch 0003)"
    return m.group(1)


def run_shape(shader, u, v, life, cells=1.0):
    n = len(u)
    arr = np.stack([np.asarray(u, np.float32), np.asarray(v, np.float32), np.full(n, life, np.float32), np.full(n, cells, np.float32)], 1)
    return H.run(shape_fn(shader), "float4 TEST(float4 v){ return EarSplashShape(v.xy, v.w, v.z).xxxx; }", arr)[:, 0]


def test_procedural_path_is_gated_so_style_zero_keeps_the_client_texture(shader):
    assert "if (gRain.w > 0.5)" in shader


def test_splash_ring_expands_with_age_and_stays_in_range(shader):
    r = np.linspace(0.0, 0.5, 201)
    u, v = 0.5 + r, np.full_like(r, 0.5)
    peaks = []
    for life in (0.9, 0.6, 0.3):
        s = run_shape(shader, u, v, life)
        assert np.all(np.isfinite(s)) and s.min() >= 0.0 and s.max() <= 1.0
        peaks.append(r[np.argmax(s)])
    assert peaks[0] < peaks[1] < peaks[2], peaks


def test_splash_dead_is_invisible_and_never_nan(shader):
    g = np.linspace(0, 1, 33)
    u, v = np.meshgrid(g, g)
    u, v = u.ravel(), v.ravel()
    assert run_shape(shader, u, v, 0.0).max() < 1e-3
    for life in (-1.0, 0.0, 0.5, 1.0, 2.0):
        s = run_shape(shader, u, v, life, 4.0)
        assert np.all(np.isfinite(s)) and s.min() >= 0.0 and s.max() <= 1.0

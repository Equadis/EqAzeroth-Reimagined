"""Helpers: the real EqShaders tone chain (ToneChain.fxh) and look layer run through D3D11 WARP."""
import functools
import os

import numpy as np

import ear_hlsl as H

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FX = os.path.join(ROOT, "EqShaders", "Shaders", "EqShaders.fx")
DEFS = {"PW_ENABLE_AO": "1", "PW_ENABLE_BLOOM": "1", "PW_ENABLE_CAS": "1", "PW_ENABLE_AA": "1", "PW_ENABLE_WET": "0"}


@functools.lru_cache(maxsize=1)
def flat():
    return H.flatten(FX, DEFS)


def body(names, overrides=None):
    return H.extract(flat(), names, overrides)


TONE_FUNCS = ["eq_tone_chain", "eq_dark_restore", "eq_sharpen_dark_weight", "pw_expand_ldr"]


def tone_srgb(rgb_srgb, overrides=None, look=True):
    """Neutral game pixel (sRGB, as PS_Prep sees it) -> final display colour, through PS_Prep's decode + eq_tone_chain."""
    v = np.asarray(rgb_srgb, dtype=np.float32).reshape(-1, 3)
    vec = np.concatenate([v, np.full((len(v), 1), 1.0 if look else 0.0, np.float32)], axis=1)
    test = """
float4 TEST(float4 v)
{
    float3 lin = pw_expand_ldr(pow(max(v.rgb, 0.0), 2.2));
    return float4(eq_tone_chain(mul(PW_REC709_TO_REC2020, lin), v.w > 0.5), 1.0);
}"""
    return H.run(body(TONE_FUNCS, overrides), test, vec)[:, :3]


def grey(levels):
    g = np.asarray(levels, dtype=np.float32)
    return np.stack([g, g, g], axis=1)

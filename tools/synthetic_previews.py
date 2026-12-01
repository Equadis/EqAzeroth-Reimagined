"""Before/after previews of the EqShaders tone path on SYNTHETIC scenes. NOT game screenshots.

Each scene is procedurally generated (noise textures, gradients, light falloff) to stand in for what the client hands the post-process in
that situation. The "before" and "after" columns are produced by the REAL ToneChain.fxh executed on D3D11 WARP, per pixel; only the
spatial effects (AO, bloom, sharpening, fog) are not in these images, because they need the game's depth buffer.
Every image carries a SYNTHETIC banner. Metrics go to metrics.json.

usage: python -I tools/synthetic_previews.py --out <dir>
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tests"))

W, H = 320, 180


def noise(seed, octaves=5, base=6):
    rng = np.random.default_rng(seed)
    out = np.zeros((H, W), np.float32)
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        n = base * 2 ** o
        g = rng.random((max(2, n * H // W), n)).astype(np.float32)
        img = np.asarray(Image.fromarray(g).resize((W, H), Image.BICUBIC))
        out += amp * img
        tot += amp
        amp *= 0.55
    return out / tot


def radial(cx, cy, r):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.hypot((xx - cx) / W, (yy - cy) / W) / r
    return 1.0 / (1.0 + 18.0 * d * d)


def tint(lum, rgb):
    return np.clip(lum[..., None] * np.array(rgb, np.float32), 0, 1)


def scenes():
    yy = (np.mgrid[0:H, 0:W][0] / H).astype(np.float32)
    t = noise(1)
    out = {}
    sky = np.clip(0.55 + 0.4 * (1 - yy / 0.45), 0, 1)
    ground = 0.12 + 0.22 * t
    day = np.where(yy < 0.45, sky, ground)
    day = tint(day, (0.95, 1.0, 1.0)) * np.array([1.0, 1.05, 1.1], np.float32)
    day[yy >= 0.45] *= np.array([0.8, 1.0, 0.55], np.float32)
    shade = noise(9, 3, 3) > 0.62
    day[(yy >= 0.45) & shade] *= 0.22
    out["daylight_with_tree_shadow"] = np.clip(day, 0, 1)

    sun = np.where(yy < 0.5, 0.0, 1.0)
    shadowed = tint(0.035 + 0.05 * noise(2, 6, 10), (1.0, 0.85, 0.7))
    lit = tint(0.30 + 0.3 * noise(3), (1.0, 0.9, 0.7))
    out["deep_shadow_under_overhang"] = np.where(sun[..., None] > 0.5, shadowed, lit)

    cave = 0.015 + 0.06 * noise(4, 6, 8) * (0.4 + 0.6 * radial(W * 0.5, H * 0.35, 0.25))
    cave = tint(cave, (0.85, 0.9, 1.0))
    cave = np.clip(cave + tint(radial(W * 0.5, H * 0.3, 0.07) * 0.9, (1, 1, 0.95)), 0, 1)
    out["cave_with_opening"] = cave

    room = tint(0.07 + 0.08 * noise(5, 6, 8), (1.0, 0.82, 0.62))
    win = np.zeros((H, W, 3), np.float32)
    win[30:90, 200:260] = (0.85, 0.9, 1.0)
    out["interior_with_window"] = np.clip(room + win * 0.9 + tint(radial(200, 120, 0.18) * 0.12, (1, 0.95, 0.9)), 0, 1)

    nightb = tint(0.02 + 0.07 * noise(6, 6, 8), (0.55, 0.7, 1.0))
    out["night_moonlit"] = np.clip(nightb + tint(radial(W * 0.2, H * 0.1, 0.4) * 0.05, (0.7, 0.8, 1.0)), 0, 1)

    base = tint(0.008 + 0.03 * noise(7, 6, 8), (1.0, 0.8, 0.6))
    out["candlelight"] = np.clip(base + tint(radial(W * 0.5, H * 0.62, 0.11) * 0.75, (1.0, 0.62, 0.28)), 0, 1)

    wall = 0.01 + 0.05 * noise(8, 7, 10)
    out["torchlight_corridor"] = np.clip(tint(wall, (0.9, 0.8, 0.7)) + tint((radial(60, 70, 0.1) + radial(260, 70, 0.1)) * 0.65, (1.0, 0.55, 0.2)), 0, 1)
    return {k: (np.round(np.clip(v, 0, 1) * 255) / 255).astype(np.float32) for k, v in out.items()}


def stats(img):
    lum = img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    dark = lum < 0.2
    gx = np.abs(np.diff(lum, axis=1))
    return {
        "black_level_p01": float(np.percentile(lum, 1)),
        "mean_luma": float(lum.mean()),
        "detail_in_darks": float(gx[:, :][dark[:, 1:]].mean()) if dark.any() else 0.0,   # mean horizontal gradient inside dark pixels
        "distinct_dark_levels": int(len(np.unique(np.round(lum[dark] * 255)))) if dark.any() else 0,
    }


def banner(img, text, y=0):
    im = Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8))
    d = ImageDraw.Draw(im)
    d.rectangle([0, y, W, y + 13], fill=(0, 0, 0))
    d.text((3, y + 1), text, fill=(255, 220, 0))
    return im


def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "previews"
    os.makedirs(out, exist_ok=True)
    from chain import tone_srgb
    sc = scenes()
    sheet_rows, metrics = [], {}
    for name, img in sc.items():
        flat = img.reshape(-1, 3)
        before = tone_srgb(flat, {"EqDarkRestore": "0.0"}).reshape(H, W, 3)    # Phase 1 behaviour
        after = tone_srgb(flat).reshape(H, W, 3)                               # Phase 2
        metrics[name] = {"input": stats(img), "before": stats(before), "after": stats(after)}
        row = np.concatenate([np.asarray(banner(img, "SYNTHETIC input: " + name)),
                              np.asarray(banner(before, "SYNTHETIC before (Phase 1 chain)")),
                              np.asarray(banner(after, "SYNTHETIC after (Phase 2 chain)"))], axis=1)
        Image.fromarray(row).save(os.path.join(out, name + "_before_after.png"))
        sheet_rows.append(row)
    Image.fromarray(np.concatenate(sheet_rows, axis=0)).save(os.path.join(out, "contact_sheet_SYNTHETIC.png"))
    json.dump(metrics, open(os.path.join(out, "metrics.json"), "w"), indent=2)
    print("%-30s %22s %22s %22s" % ("scene", "black p1 in/before/after", "dark detail in/bef/aft", "dark levels in/bef/aft"))
    for k, m in metrics.items():
        print("%-30s %7.3f %7.3f %7.3f   %7.4f %7.4f %7.4f   %5d %5d %5d" % (
            k, m["input"]["black_level_p01"], m["before"]["black_level_p01"], m["after"]["black_level_p01"],
            m["input"]["detail_in_darks"], m["before"]["detail_in_darks"], m["after"]["detail_in_darks"],
            m["input"]["distinct_dark_levels"], m["before"]["distinct_dark_levels"], m["after"]["distinct_dark_levels"]))
    print("wrote", os.path.abspath(out))


if __name__ == "__main__":
    main()

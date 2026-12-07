"""The shipped Comfy preset must not switch on any debug overlay (flat-coloured grass copies, splash/water debug views, probes)."""
import configparser
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRESET = os.path.join(ROOT, "EqShaders", "Presets", "comfyatmos.ini")

# keys whose non-zero value draws an overlay or a diagnostic instead of the normal image
DEBUG_KEYS = {"debug", "debugview", "copydebug", "debugskip", "hidetexture", "hiderainstreaks", "hideraincloudss"}


def test_shipped_preset_has_no_debug_overlay_on():
    cp = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None, strict=False)
    cp.optionxform = str.lower
    cp.read(PRESET, encoding="utf-8")
    on = [(s, k, v) for s in cp.sections() for k, v in cp.items(s) if k.lower() in DEBUG_KEYS and v.strip() not in ("0", "0x0", "")]
    assert not on, on

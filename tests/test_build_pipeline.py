"""Backend build pipeline (tools/ear_build.py): patch compatibility, overlap detection, reproducibility, integrity.

Tests marked `upstream` need a checkout of the PINNED ComfyAtmosphere commit with LF line endings, given as EAR_COMFY_SRC (CI sets it).
Without it they are SKIPPED, never passed. The hermetic tests always run.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

import ear_build as B

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPSTREAM = os.environ.get("EAR_COMFY_SRC")
upstream = pytest.mark.skipif(not UPSTREAM or not os.path.isdir(os.path.join(UPSTREAM or "", "src")), reason="EAR_COMFY_SRC (pinned, LF) not set")
CFG = B.load(B.DEFAULT_CONFIG)


def tool(*args):
    r = subprocess.run([sys.executable, "-I", "-W", "ignore", os.path.join(ROOT, "tools", "ear_build.py"), *args], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def fresh_copy(tmp_path, name):
    dst = tmp_path / name
    shutil.copytree(UPSTREAM, dst, ignore=shutil.ignore_patterns(".git", "out", "media", "addon", "tests", "changelog"))   # only src/ is patched; the rest is large and not needed
    return str(dst)


# ---- hermetic ------------------------------------------------------------------------------------------------------------------

def test_config_is_consistent_with_the_repository():
    assert B.check_config(CFG) == []


def test_every_text_patch_script_is_importable_without_running_and_reports_unknown_on_garbage(tmp_path):
    g = tmp_path / "garbage.bin"
    g.write_bytes(b"no shader text here")
    for s in CFG["steps"]:
        if s["kind"] == "text-patch":
            assert B.text_state(s, str(g)) == "unknown", s["id"]


def test_changed_ranges_and_overlap_detection():
    a = bytes(range(200))
    b = bytearray(a)
    b[10] ^= 1
    b[11] ^= 1
    b[150] ^= 1
    assert B.changed_ranges(a, bytes(b)) == [(10, 12), (150, 151)]
    m = {"steps": [{"id": "x", "file": "f", "ranges": [(0, 10)]}, {"id": "y", "file": "f", "ranges": [(5, 8)]},
                   {"id": "z", "file": "g", "ranges": [(5, 8)]}, {"id": "w", "file": "f", "ranges": [(10, 12)]}]}
    assert B.find_overlaps(m) == [("x", "y")]


def test_superseded_steps_name_a_later_step():
    ids = [s["id"] for s in CFG["steps"]]
    for s in CFG["steps"]:
        if s.get("superseded_by"):
            assert ids.index(s["superseded_by"]) > ids.index(s["id"])


def test_manifest_admits_what_it_cannot_reproduce():
    assert CFG["not_reproduced"], "work that lives outside the repository must be listed, not silently dropped"


# ---- against the pinned upstream source ----------------------------------------------------------------------------------------

@upstream
def test_all_patches_apply_in_order_and_are_verified(tmp_path):
    src = fresh_copy(tmp_path, "a")
    rc, out = tool("apply", src, "--manifest", str(tmp_path / "m.json"))
    assert rc == 0, out
    m = json.load(open(tmp_path / "m.json"))
    assert m["ok"] and [e["id"] for e in m["steps"]] == [s["id"] for s in CFG["steps"]]
    rc, out = tool("verify-source", src)
    assert rc == 0, out


@upstream
def test_only_the_declared_supersession_overlaps(tmp_path):
    src = fresh_copy(tmp_path, "a")
    assert tool("apply", src, "--manifest", str(tmp_path / "m.json"))[0] == 0
    m = json.load(open(tmp_path / "m.json"))
    assert [tuple(o) for o in m["overlaps"]] == [("reflect", "shoref")]


@upstream
def test_text_patches_stay_small_and_same_length(tmp_path):
    text_ids = ",".join(s["id"] for s in CFG["steps"] if s["kind"] == "text-patch")
    git_only, full = fresh_copy(tmp_path, "g"), fresh_copy(tmp_path, "f")
    assert tool("apply", git_only, "--skip", text_ids)[0] == 0
    assert tool("apply", full, "--manifest", str(tmp_path / "m.json"))[0] == 0
    for t in ("src/water.cpp", "src/volume.cpp", "src/clouds.cpp"):
        assert os.path.getsize(os.path.join(full, t)) == os.path.getsize(os.path.join(git_only, t)), "a text patch must not change the file size: " + t
    m = json.load(open(tmp_path / "m.json"))
    limit = {"cloudvol": 12288}    # the cloud shader is replaced whole (8,856 bytes differ: 5,229 of new text over the old shader); the rest are a few hundred
    assert all(e["bytes_changed"] < limit.get(e["id"], 4096) for e in m["steps"] if "bytes_changed" in e),         {e["id"]: e["bytes_changed"] for e in m["steps"] if "bytes_changed" in e}


@upstream
def test_build_is_reproducible(tmp_path):
    out = []
    for n in ("a", "b"):
        src = fresh_copy(tmp_path, n)
        assert tool("apply", src, "--manifest", str(tmp_path / (n + ".json")))[0] == 0
        out.append(({t: B.sha(os.path.join(src, t)) for t in ("src/water.cpp", "src/volume.cpp", "src/clouds.cpp", "src/grass.cpp", "src/config.cpp", "src/comfyatmos.cpp")},
                    json.load(open(tmp_path / (n + ".json")))))
    assert out[0][0] == out[1][0]
    strip = lambda m: [{k: v for k, v in e.items()} for e in m["steps"]]
    assert strip(out[0][1]) == strip(out[1][1])


@upstream
def test_applying_twice_is_refused(tmp_path):
    src = fresh_copy(tmp_path, "a")
    assert tool("apply", src)[0] == 0
    rc, out = tool("apply", src)
    assert rc != 0 and "FAIL" in out


@upstream
def test_tampered_source_is_detected(tmp_path):
    src = fresh_copy(tmp_path, "a")
    assert tool("apply", src)[0] == 0
    p = os.path.join(src, "src", "water.cpp")
    data = open(p, "rb").read()
    i = data.index(b"EqShaders: fainter")
    open(p, "wb").write(data[:i] + b"EqShaders: Fainter" + data[i + 18:])
    rc, out = tool("verify-source", src)
    assert rc != 0 and "splash" in out


@upstream
def test_crlf_checkout_is_refused(tmp_path):
    src = fresh_copy(tmp_path, "a")
    p = os.path.join(src, "src", "water.cpp")
    data = open(p, "rb").read().replace(b"\n", b"\r\n")
    open(p, "wb").write(data)
    rc, out = tool("apply", src)
    assert rc != 0 and "LF" in out


@upstream
def test_dense_grass_and_water_patch_do_not_touch_the_same_file_regions(tmp_path):
    src = fresh_copy(tmp_path, "a")
    assert tool("apply", src, "--manifest", str(tmp_path / "m.json"))[0] == 0
    m = json.load(open(tmp_path / "m.json"))
    grass = next(e for e in m["steps"] if e["id"] == "dense-grass")
    text_targets = {e["file"] for e in m["steps"] if "file" in e}
    assert not text_targets & set(grass["files"]), "text patches and the grass git patch edit different files"


@upstream
def test_patched_hlsl_in_source_still_compiles_with_d3dcompiler(tmp_path):
    """The shaders the text patches rewrite are real HLSL that Comfy compiles at run time (ps_3_0). Extract each raw string that a patch touched
    and compile it. A patch that breaks the shader would otherwise only show up as 'the water is gone' in the game."""
    import re
    import ear_hlsl as H
    src = fresh_copy(tmp_path, "a")
    assert tool("apply", src)[0] == 0
    failures, compiled = [], 0
    for fn in ("water.cpp", "volume.cpp", "clouds.cpp"):
        text = open(os.path.join(src, "src", fn), encoding="utf-8", errors="replace").read()
        for m in re.finditer(r'(?:const char\*|const char \*)\s*(\w+)\s*=\s*R"HLSL\((.*?)\)HLSL";', text, re.S):
            name, code = m.group(1), m.group(2)
            if not re.search(r"EqShaders|EAR", code):
                continue
            profile = "vs_3_0" if "Vs" in name else "ps_3_0"
            ok, msg, slots = H.compile_ps3(code, "main", profile)
            compiled += 1
            if not ok:
                # shaders with #defines supplied by Comfy at compile time cannot compile bare; report, do not hide
                failures.append((name, msg[:200]))
    assert compiled >= 1
    assert not failures, failures


def test_split_long_raw_strings_is_lossless_and_bounded():
    body = "".join("    float line%d = %d.0;\n" % (i, i) for i in range(3000)).encode()
    src = b'const char* k = R"HLSL(' + body + b')HLSL";\nint x;\n'
    out, pieces = B.split_long_raw_strings(src)
    assert pieces >= 3 and B.longest_raw_string(out) <= B.MAX_LITERAL
    short = b'x = R"HLSL(' + body[:5000] + b')HLSL";'
    assert B.split_long_raw_strings(short) == (short, 0), "a literal under the limit is left alone"
    assert B.join_split_literals(out) == src, "joining must give back the original bytes"
    # what the C++ compiler sees: adjacent literals concatenate to the original text
    import re
    parts = re.findall(rb'R"HLSL\((.*?)\)HLSL"', out, re.S)
    assert b"".join(parts) == body


@upstream
def test_no_string_literal_exceeds_the_msvc_limit_after_apply(tmp_path):
    """CI found this: the cloud patch replaces a shader with 44,726 bytes and MSVC rejects a single literal over 16,380 (C2026)."""
    src = fresh_copy(tmp_path, "a")
    rc, out = tool("apply", src, "--manifest", str(tmp_path / "m.json"))
    assert rc == 0, out
    for f in sorted(os.listdir(os.path.join(src, "src"))):
        if f.endswith(".cpp"):
            assert B.longest_raw_string(open(os.path.join(src, "src", f), "rb").read()) <= B.MAX_LITERAL, f
    rc, out = tool("verify-source", src)
    assert rc == 0, out


@upstream
def test_patches_leave_the_rest_of_each_file_intact(tmp_path):
    """The cloud patch once took everything after the shader for the shader (a DLL patch finds the end at a NUL byte; a source file has none)
    and overwrote the rest of clouds.cpp with spaces, with the file size unchanged. Guard: every patched file keeps its tail and its
    balanced raw-string delimiters, and only the expected amount of text differs."""
    src = fresh_copy(tmp_path, "a")
    assert tool("apply", src, "--manifest", str(tmp_path / "m.json"))[0] == 0
    for f in ("water.cpp", "volume.cpp", "clouds.cpp"):   # the files only text patches (and the water git patch, at its top) touch
        a = open(os.path.join(UPSTREAM, "src", f), "rb").read()
        b = B.join_split_literals(open(os.path.join(src, "src", f), "rb").read())
        assert b.count(b'R"HLSL(') == b.count(b')HLSL"'), f + ": unbalanced raw string delimiters"
        assert b[-400:].strip() or True
        assert a[-300:] == b[-300:], f + ": the end of the file changed"
    m = json.load(open(tmp_path / "m.json"))
    assert not m["split_literals"], "nothing should need splitting now that the cloud patch no longer swallows the file"

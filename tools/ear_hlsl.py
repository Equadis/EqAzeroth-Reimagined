"""EAR HLSL test bridge: runs the REAL shader functions of EqShaders / Comfy on the CPU-side WARP rasteriser (no game, no GPU).

  flatten(path, defines)            -> ReShade .fx/.fxh text with includes inlined, annotations and ReShade-only syntax removed, and every
                                       `uniform T name = v;` turned into `static const T name = v;` (the UI default is the test value)
  extract(flat, names, overrides)   -> only the declarations a set of functions needs (so functions that sample textures, which a
                                       compute shader cannot, are left out)
  run(code, vectors, constants)     -> float32 array out; `code` = HLSL defining `float4 TEST(float4 v)` (v = one input element,
                                       gK[0..15] are available as constants); executes on D3D11 WARP via tests/harness/bin/hlslrun.exe

Nothing here re-implements shader maths. If a function is wrong in the .fxh, the test sees it.
"""
import os
import re
import subprocess
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUNNER = os.path.join(ROOT, "tests", "harness", "bin", "hlslrun.exe")


def _load_check_hlsl():
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_hlsl", os.path.join(HERE, "check_hlsl.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_CH = _load_check_hlsl()
PREAMBLE = ("#define BUFFER_WIDTH 1920\n#define BUFFER_HEIGHT 1080\n"
            "#define BUFFER_RCP_WIDTH (1.0/1920.0)\n#define BUFFER_RCP_HEIGHT (1.0/1080.0)\n")


def flatten(path, defines=None):
    defs = "".join("#define %s\n" % (k if v is None else "%s %s" % (k, v)) for k, v in (defines or {}).items())
    src = _CH.convert(_CH.read_inlined(path))
    # a uniform with a default is a constant for the purposes of a test (override per test with `overrides`)
    src = re.sub(r"(?m)^\s*uniform\s+(\w+)\s+(\w+)\s*=", r"static const \1 \2 =", src)
    return PREAMBLE + defs + src


def _split_top_level(src):
    """Yield (kind, name, text) for top-level items: functions and everything else (declarations, macros)."""
    items, i, n = [], 0, len(src)
    buf_start = 0
    while i < n:
        m = re.compile(r"(?m)^[ \t]*(?:static\s+|inline\s+)*(?:const\s+)?(?:float[1-4]?(?:x[1-4])?|int[1-4]?|uint[1-4]?|bool[1-4]?|void)\s+(\w+)\s*\(").search(src, i)
        if not m:
            break
        # function definition only if the matching ')' is followed by '{' (possibly after a semantic)
        j = m.end() - 1
        depth = 0
        while j < n:
            if src[j] == "(":
                depth += 1
            elif src[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        k = j + 1
        while k < n and src[k] not in "{;":
            k += 1
        if k >= n or src[k] != "{":
            i = m.end()
            continue
        end = _CH.match_brace(src, k) + 1
        items.append(("other", None, src[buf_start:m.start()]))
        items.append(("func", m.group(1), src[m.start():end]))
        buf_start = end
        i = end
    items.append(("other", None, src[buf_start:]))
    return items


def extract(flat, names, overrides=None):
    """Keep the functions in `names` and the functions they call (transitively) plus every non-function top-level text that does not
    mention a sampler/texture type (constants, macros, struct-free declarations)."""
    items = _split_top_level(flat)
    funcs = {name: text for kind, name, text in items if kind == "func"}
    keep, todo = set(), list(names)
    while todo:
        f = todo.pop()
        if f in keep:
            continue
        if f not in funcs:
            raise KeyError("function %s not found (have %d functions)" % (f, len(funcs)))
        keep.add(f)
        for other in funcs:
            if other not in keep and re.search(r"\b%s\s*\(" % re.escape(other), funcs[f]):
                todo.append(other)
    out = []
    for kind, name, text in items:
        if kind == "func":
            if name in keep:
                out.append(text)
        else:
            lines = []
            for ln in text.splitlines():
                if re.search(r"\bsampler2D?\b|\bSampler\b|\btexture\b|^\s*PW_\w*SAMPLER\(", ln):
                    continue
                lines.append(ln)
            out.append("\n".join(lines))
    body = "\n".join(out)
    for name, value in (overrides or {}).items():
        pat = re.compile(r"(static const\s+\w+\s+%s\s*=)[^;]*;" % re.escape(name))
        if not pat.search(body):
            raise KeyError("no constant %s to override" % name)
        body = pat.sub(lambda m: m.group(1) + " " + value + ";", body, count=1)
    return body


WRAPPER = """
StructuredBuffer<float4> gIn : register(t0);
RWStructuredBuffer<float4> gOut : register(u0);
cbuffer Cb : register(b0) { float4 gK[16]; };
%(body)s
%(test)s
[numthreads(64, 1, 1)] void main(uint3 id : SV_DispatchThreadID)
{
    uint n, s; gIn.GetDimensions(n, s);
    if (id.x < n / %(stride)d) gOut[id.x] = TEST(%(args)s);
}
"""


def have_runner():
    return os.path.exists(RUNNER)


def run(body, test, vectors, constants=None, stride=1):
    """body: extracted/hand-written HLSL; test: text defining `float4 TEST(float4 v)` (with stride=k: TEST(float4 a, ... k args), and
    element i gets vectors[i*k .. i*k+k-1]); vectors: (N,4) float array; returns one float4 per element."""
    if not have_runner():
        raise RuntimeError("tests/harness/bin/hlslrun.exe is not built (powershell -File tests/harness/build.ps1)")
    vec = np.ascontiguousarray(np.asarray(vectors, dtype=np.float32).reshape(-1, 4))
    with tempfile.TemporaryDirectory() as d:
        sp, ip, op, kp = (os.path.join(d, x) for x in ("s.hlsl", "in.f32", "out.f32", "k.f32"))
        args = ", ".join("gIn[id.x * %d + %d]" % (stride, k) for k in range(stride))
        open(sp, "w", encoding="utf-8").write(WRAPPER % {"body": body, "test": test, "stride": stride, "args": args})
        vec.tofile(ip)
        cmd = [RUNNER, sp, ip, op]
        if constants is not None:
            np.asarray(constants, dtype=np.float32).tofile(kp)
            cmd.append(kp)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("hlslrun rc=%d\n%s" % (r.returncode, r.stderr[-3000:]))
        return np.fromfile(op, dtype=np.float32).reshape(-1, 4)[: len(vec) // stride]


def compile_ps3(hlsl_text, entry="main", profile="ps_3_0"):
    """Compile with D3DCompiler_47 (the compiler Comfy itself uses). Returns (ok, message, instruction_slots)."""
    import ctypes
    from ctypes import wintypes
    d3d = ctypes.windll.LoadLibrary("D3DCompiler_47.dll")
    d3d.D3DCompile.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
                               ctypes.c_char_p, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p)]
    d3d.D3DCompile.restype = ctypes.c_long
    b = hlsl_text.encode("utf-8")
    code, err = ctypes.c_void_p(), ctypes.c_void_p()
    hr = d3d.D3DCompile(b, len(b), b"ear.hlsl", None, None, entry.encode(), profile.encode(), 0, 0, ctypes.byref(code), ctypes.byref(err))
    if hr < 0:
        return False, _CH.blob_text(err)[:2000], 0
    d3d.D3DDisassemble.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.UINT, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
    d3d.D3DDisassemble.restype = ctypes.c_long
    vt = ctypes.cast(ctypes.cast(code, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    ptr = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vt[3])(code)
    size = ctypes.WINFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(vt[4])(code)
    raw = ctypes.string_at(ptr, size)
    buf = ctypes.create_string_buffer(raw, len(raw))
    dis = ctypes.c_void_p()
    d3d.D3DDisassemble(buf, len(raw), 0, None, ctypes.byref(dis))
    m = re.search(r"approximately (\d+) instruction slots used", _CH.blob_text(dis))
    return True, "", int(m.group(1)) if m else 0

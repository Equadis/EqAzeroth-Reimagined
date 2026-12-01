"""EAR single build pipeline for comfyatmos.dll: one pinned upstream, ordered source patches, one manifest, integrity checks.

Why this exists: Phase 1 sessions each installed their own whole DLL and patches were dropped at least twice. The pipeline never edits a DLL.
Every modification is a patch against the PINNED upstream SOURCE (git patches, plus the Phase 1 same-length text patches, which apply to the
source files unchanged because the HLSL is a plain raw string there), then the DLL is compiled once. The manifest lists exactly what went in.

  python -I tools/ear_build.py apply   <comfy_src_dir> [--manifest out.json] [--config build/ear-build.json] [--skip id,id]
  python -I tools/ear_build.py verify-source <comfy_src_dir> [--config ...]       every step reports 'patched' in the tree
  python -I tools/ear_build.py verify-dll <dll> [--config ...] [--skip id,id]     every text patch is present in a built DLL (or superseded)
  python -I tools/ear_build.py check-config [--config ...]                        the config is consistent with the files in this repo

<comfy_src_dir> must be a checkout of the pinned commit with LF line endings (git config core.autocrlf false). apply refuses CRLF.
Exit code 0 only if everything passed.
"""
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CONFIG = os.path.join(ROOT, "build", "ear-build.json")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def load(cfg_path):
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)
    if cfg.get("schema") != 1:
        raise SystemExit("unsupported config schema")
    return cfg


def run(*args, cwd=None):
    r = subprocess.run(list(args), capture_output=True, text=True, cwd=cwd)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def py(script, *args):
    return run(sys.executable, "-I", "-W", "ignore", os.path.join(ROOT, script), *args)


RAW_OPEN = b'R"HLSL('
RAW_CLOSE = b')HLSL"'
JOIN = b')HLSL"' + bytes([10]) + b'R"HLSL('
MAX_LITERAL = 16300     # MSVC rejects one string literal over 16,380 bytes (C2026); adjacent literals are joined by the compiler up to 65,535
MAX_PIECE = 12000       # pieces a too-long literal is cut into (at line ends)


def split_long_raw_strings(data):
    """Split every raw HLSL string longer than MAX_PIECE into adjacent literals at line ends. The compiler concatenates them, so the text
    in the DLL is byte-identical. Needed because the cloud patch replaces a shader with one of 44,726 bytes."""
    out, i, pieces = bytearray(), 0, 0
    while True:
        a = data.find(RAW_OPEN, i)
        if a < 0:
            out += data[i:]
            break
        b = data.find(RAW_CLOSE, a)
        if b < 0:
            raise SystemExit("unterminated raw string")
        start = a + len(RAW_OPEN)
        out += data[i:start]
        body = data[start:b]
        while len(body) > MAX_LITERAL:
            cut = body.rfind(bytes([10]), 0, MAX_PIECE)
            if cut < 0:
                raise SystemExit("cannot split a raw string with no line break")
            out += body[:cut + 1] + JOIN
            body = body[cut + 1:]
            pieces += 1
        out += body + RAW_CLOSE
        i = b + len(RAW_CLOSE)
    return bytes(out), pieces


def join_split_literals(data):
    return data.replace(JOIN, b"")


def longest_raw_string(data):
    best, i = 0, 0
    while True:
        a = data.find(RAW_OPEN, i)
        if a < 0:
            return best
        b = data.find(RAW_CLOSE, a)
        best = max(best, b - a - len(RAW_OPEN))
        i = b + len(RAW_CLOSE)


def text_state(step, path):
    """--check of a text patch. On a source file the split literals are joined first, so the same check works on a source tree and a DLL."""
    import tempfile
    data = open(path, "rb").read()
    joined = join_split_literals(data) if path.endswith((".cpp", ".h")) else data
    if joined != data:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".cpp") as t:
            t.write(joined)
        try:
            rc, out, err = py(step["script"], "--check", t.name)
        finally:
            os.unlink(t.name)
    else:
        rc, out, err = py(step["script"], "--check", path)
    return out.splitlines()[-1].strip() if out else "error: " + err[-200:]


def changed_ranges(a, b):
    """Byte ranges (start, end) where two same-length buffers differ, merged when within 64 bytes of each other."""
    if len(a) != len(b):
        return [(0, max(len(a), len(b)))]
    out, i, n = [], 0, len(a)
    while i < n:
        if a[i] != b[i]:
            j = i
            last = i
            while j < n and j - last <= 64:
                if a[j] != b[j]:
                    last = j
                j += 1
            out.append((i, last + 1))
            i = last + 1
        else:
            i += 1
    return out


def find_overlaps(manifest):
    """Pairs (earlier, later) of text patches whose changed byte ranges overlap in the same file."""
    seen, found = [], []
    for e in manifest["steps"]:
        if "ranges" not in e:
            continue
        for other in seen:
            if other["file"] == e["file"] and any(a < d and c < b for a, b in other["ranges"] for c, d in e["ranges"]):
                found.append((other["id"], e["id"]))
        seen.append(e)
    return found


def skipped(args):
    return set(args[args.index("--skip") + 1].split(",")) if "--skip" in args else set()


def option(args, name, default):
    return args[args.index(name) + 1] if name in args else default


def check_config(cfg):
    """The config only names files that exist, step ids are unique, every text-patch script can report a state, patches are LF."""
    problems, seen = [], set()
    for s in cfg["steps"]:
        if s["id"] in seen:
            problems.append("duplicate step id " + s["id"])
        seen.add(s["id"])
        f = s.get("file") or s.get("script")
        if not os.path.exists(os.path.join(ROOT, f)):
            problems.append("%s: %s does not exist" % (s["id"], f))
            continue
        if s["kind"] == "git-patch" and b"\r\n" in open(os.path.join(ROOT, f), "rb").read():
            problems.append("%s: patch has CRLF line endings (git apply would fail on an LF checkout)" % s["id"])
        if s["kind"] == "text-patch" and not s.get("target"):
            problems.append("%s: no target file" % s["id"])
        if s.get("superseded_by") and s["superseded_by"] not in [x["id"] for x in cfg["steps"]]:
            problems.append("%s: superseded_by names an unknown step" % s["id"])
    return problems


def cmd_apply(args):
    src, cfg_path = os.path.abspath(args[0]), option(args, "--config", DEFAULT_CONFIG)
    cfg, skip = load(cfg_path), skipped(args)
    bad = check_config(cfg)
    if bad:
        raise SystemExit("config problems:\n  " + "\n  ".join(bad))
    probe = os.path.join(src, "src", "water.cpp")
    if not os.path.exists(probe) or b"\r\n" in open(probe, "rb").read():
        raise SystemExit("%s is not an LF checkout of ComfyAtmosphere (git config core.autocrlf false)" % src)
    pin = cfg["upstream"]["sha"]
    head = "unknown (no .git)"
    if os.path.isdir(os.path.join(src, ".git")):
        rc, head, _ = run("git", "rev-parse", "HEAD", cwd=src)
        if head != pin:
            raise SystemExit("upstream is %s, the pin is %s" % (head, pin))
    manifest = {"schema": 1, "product": cfg["product"], "ear_version": cfg["ear_version"], "upstream": dict(cfg["upstream"], checked_out=head),
                "steps": [], "skipped": sorted(skip), "not_reproduced": cfg.get("not_reproduced", [])}
    ok = True
    for s in cfg["steps"]:
        if s["id"] in skip:
            print("skip  %s" % s["id"])
            continue
        entry = {"id": s["id"], "kind": s["kind"], "status": s.get("status", ""), "input_sha256": sha(os.path.join(ROOT, s.get("file") or s["script"]))}
        if s["kind"] == "git-patch":
            patch = os.path.join(ROOT, s["file"])
            rc, _, err = run("git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "apply", "--check", patch, cwd=src)
            if rc:
                print("FAIL  %s: git apply --check: %s" % (s["id"], err[-300:]))
                ok = False
                continue
            rc, _, err = run("git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "apply", patch, cwd=src)
            if rc:
                print("FAIL  %s: git apply: %s" % (s["id"], err[-300:]))
                ok = False
                continue
            entry["files"] = {f: sha(os.path.join(src, f)) for f in s["touches"]}
            missing = [m for m in s.get("markers", []) if not any(m.encode() in open(os.path.join(src, f), "rb").read() for f in s["touches"])]
            if missing:
                print("FAIL  %s: markers missing after apply: %s" % (s["id"], missing))
                ok = False
        else:
            target = os.path.join(src, s["target"])
            before = sha(target)
            before_bytes = open(target, "rb").read()
            tmp = target + ".eqtmp"
            rc, out, err = py(s["script"], target, tmp)
            if rc:
                print("FAIL  %s: %s" % (s["id"], (out + err)[-300:]))
                ok = False
                continue
            os.replace(tmp, target)
            state = text_state(s, target)
            rng = changed_ranges(before_bytes, open(target, "rb").read())
            entry.update({"file": s["target"], "before_sha256": before, "after_sha256": sha(target), "state_after_apply": state,
                          "ranges": rng, "bytes_changed": sum(b - a for a, b in rng)})
            if state != "patched":
                print("FAIL  %s: state right after apply is %r" % (s["id"], state))
                ok = False
        if s.get("warning"):
            entry["warning"] = s["warning"]
        manifest["steps"].append(entry)
        print("ok    %-10s %s" % (s["id"], s.get("status", "")))
    # the text patches may have produced raw strings MSVC cannot compile as one literal: split them (the compiler joins them again)
    manifest["split_literals"] = {}
    for t in sorted({st["target"] for st in cfg["steps"] if st["kind"] == "text-patch" and st["id"] not in skip}):
        path = os.path.join(src, t)
        data = open(path, "rb").read()
        new, pieces = split_long_raw_strings(data)
        if pieces:
            open(path, "wb").write(new)
            manifest["split_literals"][t] = pieces
            print("split  %s: %d long raw string piece(s) (MSVC limit 16,380 bytes per literal)" % (t, pieces))
        if longest_raw_string(open(path, "rb").read()) > MAX_LITERAL:
            print("FAIL  %s still has a raw string over the MSVC limit" % t)
            ok = False
    manifest["overlaps"] = find_overlaps(manifest)
    declared = {(x["id"], x["superseded_by"]) for x in cfg["steps"] if x.get("superseded_by")}
    undeclared = [o for o in manifest["overlaps"] if tuple(o) not in declared]
    for o in undeclared:
        print("FAIL  patches %s and %s change the same bytes and the first is not declared superseded_by the second" % tuple(o))
        ok = False
    manifest["ok"] = ok
    out = option(args, "--manifest", None)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        print("manifest -> %s" % out)
    return 0 if ok else 1


def cmd_verify_source(args):
    src, cfg = os.path.abspath(args[0]), load(option(args, "--config", DEFAULT_CONFIG))
    bad = 0
    for s in cfg["steps"]:
        if s["id"] in skipped(args):
            continue
        if s["kind"] == "git-patch":
            miss = [m for m in s.get("markers", []) if not any(m.encode() in open(os.path.join(src, f), "rb").read() for f in s["touches"])]
            state = "patched" if not miss else "MISSING " + str(miss)
        else:
            state = text_state(s, os.path.join(src, s["target"]))
            if state == "unknown" and s.get("superseded_by"):
                state = "superseded by " + s["superseded_by"]
        good = state == "patched" or state.startswith("superseded")
        bad += not good
        print("%-5s %-10s %s" % ("ok" if good else "FAIL", s["id"], state))
    return 1 if bad else 0


def cmd_verify_dll(args):
    dll, cfg = args[0], load(option(args, "--config", DEFAULT_CONFIG))
    data = open(dll, "rb").read()
    bad = 0
    for s in cfg["steps"]:
        if s["id"] in skipped(args):
            continue
        if s["kind"] == "git-patch":
            miss = [m for m in s.get("markers", []) if m.encode() not in data]
            state = "patched" if not miss else "MISSING " + str(miss)
        else:
            state = text_state(s, dll)
            if state == "unknown" and s.get("superseded_by"):
                state = "superseded by " + s["superseded_by"]
        good = state == "patched" or state.startswith("superseded")
        bad += not good
        print("%-5s %-10s %s" % ("ok" if good else "FAIL", s["id"], state))
    print("dll sha256 %s, %d bytes" % (sha(dll), len(data)))
    return 1 if bad else 0


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        raise SystemExit(__doc__)
    cmd, rest = a[0], a[1:]
    if cmd == "check-config":
        problems = check_config(load(option(rest, "--config", DEFAULT_CONFIG)))
        print("\n".join(problems) or "config ok")
        sys.exit(1 if problems else 0)
    if not rest:
        raise SystemExit(__doc__)
    fn = {"apply": cmd_apply, "verify-source": cmd_verify_source, "verify-dll": cmd_verify_dll}.get(cmd)
    if not fn:
        raise SystemExit(__doc__)
    sys.exit(fn(rest))


if __name__ == "__main__":
    main()

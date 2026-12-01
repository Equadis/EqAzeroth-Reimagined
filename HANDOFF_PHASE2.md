# EqAzeroth-Reimagined: Phase 2 handoff (2026-12-01)

**Bottom line:** Phase 2 made the backend reproducible, replaced the HUD approach that hung the game, fixed the dark-area tone path in shader code, put the rain splash on the right shader, and added 49 offline tests that run the real shader text. None of it has run in WoW. Two P1 rain items (lit rain streaks, shelter detection) are root-caused but not built, because they need a live draw capture or a new top-down occlusion map. Start with docs/phase2/STATUS_REPORT.md; the game-side checks are in docs/phase2/IN_GAME_VALIDATION.md.

Safety: no file under `D:\Octowow` was read, written or run; no game process was touched; nothing was deployed or installed. All development happened in a clone and in GitHub Actions. Everything new that touches rendering is off by default or reproduces Phase 1 when switched off (`EqDarkRestore = 0`, `EQ_UI_SNAPSHOT = 0`, `EqUILayer.ini Enabled = 0`, `rainSplash = 1` with `rainSplashDist = 0`).

Status words: **compiled** (built by a real compiler), **offline-tested** (a test runs the real code), **synthetic** (judged on generated images, not game frames), **in-game** (seen in WoW; **nothing in this phase is in-game**).

## What changed

| Area | Change | Status |
|---|---|---|
| Build | `build/ear-build.json`, `tools/ear_build.py`: one pinned upstream (v0.17.1-alpha, `73bebaa`), ordered source patches (dense grass, rain splash, nine Phase 1 text patches applied to the SOURCE, not the DLL), a manifest with hashes, changed byte ranges and overlaps, refusal of CRLF, a wrong commit, double application and undeclared overlaps. `.github/workflows/ear-phase2.yml` compiles it and uploads `comfyatmos.ear-<version>.dll` as an artifact. | pipeline offline-tested against the real pinned source (local, LF checkout); **DLL compile is CI-only** (see "Results") |
| P0 HUD | `addons/EqUILayer/` (snapshot copy at the UI start, no calls into ReShade), `ui_stage.h`, `UIComposite.fxh`, `EQ_UI_SNAPSHOT` wiring in `EqShaders.fx` | detector and compositing maths **offline-tested**; add-on **compiled** x86 with MSVC, never run |
| P1 dark areas | `ToneChain.fxh` (dark-area guard, sharpening fade), one-line fix in `pw_expand_ldr`, tone path factored into one function | **offline-tested**, **synthetic** previews |
| P1 rain splash | `comfy/0002-rain-splash-opacity-distance.patch`: `[water] rainSplash`, `rainSplashDist` on the real splash shader | shader **compiled** ps_3_0 (380 to 410 of 512 slots), fade function **offline-tested** |
| Tests | `tests/` (pytest + a D3D11 WARP compute runner `tests/harness/hlslrun.cpp` + `tests/ui_stage_test.cpp`), `tools/ear_hlsl.py`, `tools/synthetic_previews.py` | 49 pass locally |

Not changed on purpose: grass, foliage, clouds, water, reflections, atmosphere (only carried into the build), the Photon licence terms, EqUIGate/EqBridge/EqFog (still retired, still in the tree).

## Results (this machine, Windows 10, MSVC 14.44, D3DCompiler_47, WARP)

- `python -m pytest tests tools/eqgrass tools/test_parse_framelog.py` with `EAR_COMFY_SRC` pointing at the pinned LF checkout: **49 passed**. (Without `EAR_COMFY_SRC` the 15 upstream-dependent tests are skipped, not passed; 34 pass.)
- `tests/build_cpp_tests.ps1` (UI start detector): all passed.
- `tools/check_hlsl.py EqShaders/Shaders/EqShaders.fx` (every pass entry point as ps_3_0): 43 entry points, 0 failures, in three configurations (default; `EQ_UI_SNAPSHOT=1`; with `PW_ENABLE_WET=1`).
- `addons/build_msvc.ps1`: `EqUILayer.addon32`, x86 PE, no warnings.
- `tools/ear_build.py apply` on the pinned source: all 11 steps applied; the only byte-range overlap is `reflect` then `shoref`, which is declared.
- **CI (GitHub Actions, windows-2022, run 46697465588): both jobs green.** `tests`: 49 passed against the real pinned upstream, C++ test passed, three shader configurations compiled. `build-dll`: the single pipeline applied all 11 steps to the pinned commit, MSVC compiled `comfyatmos.dll` (x86 PE, 1,429,504 bytes, sha256 `1bb372843c22513f223d6ac955cc3608cc344a8e220bb92bc4c595f9f382a9dd`), and `ear_build.py verify-dll` found every patch present in the built DLL (`reflect` reported superseded by `shoref`, as declared). Artifacts of that run: `comfyatmos-ear-test-dll-x86` (DLL, manifest, config, BUILD-INFO, SHA256SUMS), `ear-test-reports` (pytest log, synthetic previews), `build-logs`. The first CI run failed in the compile step and found a real bug (cloud patch, see STATUS_REPORT.md section 5); it is fixed. Whether two builds give a bit-identical DLL was not tested; the patched SOURCE is reproducible (tested).

Not measured: any in-game FPS or frame time. No synthetic number in this phase is a performance result.

## Blockers

1. **Quest icon stage unknown** (UI_ISOLATION.md): whether the "!" is a UI frame or a world model decides whether stage isolation alone protects it. Needs a live pass/texture capture.
2. **Capture add-on never run.** The Vulkan layout assumption (target in `render_target` state at the pass start) and format equality of the snapshot are untested.
3. **Lit rain streaks** need the client's rain vertex-shader outputs from a draw capture before a pixel shader can be written safely.
4. **Shelter detection** needs a top-down occlusion map; screen-space depth cannot do it (STATUS_REPORT.md).
5. **Camera-dependent brightness** not found.
6. **Patches that live only on the user's disk** (fog, lamp, lightshape, foliage wind, merge script) are not in any branch, so a build from this repository does not contain them. Commit them, add them to `build/ear-build.json`, and the pipeline covers them.
7. The live DLL's contents are unknown (A3 in IN_GAME_VALIDATION.md).

## How to run it

```powershell
# one-time: the WARP runner (needs MSVC build tools)
powershell -NoProfile -File tests\harness\build.ps1
# every offline test that does not need upstream source
python -m pytest tests
# with the pinned upstream (LF checkout of aloofbit/comfyatmosphere 73bebaa)
$env:EAR_COMFY_SRC = "C:\path\to\comfyatmosphere"; python -m pytest tests tools\eqgrass tools\test_parse_framelog.py
powershell -NoProfile -File tests\build_cpp_tests.ps1
python -I tools\synthetic_previews.py --out out\previews          # SYNTHETIC before/after images and metrics
python -I tools\ear_build.py apply <comfy checkout> --manifest build-manifest.json
python -I tools\ear_build.py verify-dll <dll>                     # read-only
powershell -NoProfile -File addons\build_msvc.ps1                 # EqUILayer.addon32
```

## Next steps, in order
1. Merge nothing yet. Read the PR's CI result; fix `build-dll` if it fails.
2. When the Hardcore character is done: run IN_GAME_VALIDATION.md on a throwaway copy (A1 to A3, then B1 to B3, C1).
3. Commit the off-repo patches (blocker 6).
4. Build the lit rain streak and the top-down rain-shelter map once E2 to E4 give the data.

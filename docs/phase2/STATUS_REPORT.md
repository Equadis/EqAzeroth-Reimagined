# EAR Phase 2: initial status report, issue register, root causes (2026-12-01)

**Bottom line:** Phase 1's rendering stack is intact on `main`, but almost none of it was ever confirmed in the game, the DLL it depends on was never reproducible, and the HUD, dark-area and rain problems each have a located cause. Phase 2 so far fixes the dark-area crush in shader code (measured), replaces the HUD approach that hung the game, makes the DLL reproducible, and adds an offline test suite that runs the real shader text. Nothing here has run in WoW.

Evidence labels used throughout: **[measured]** run offline on the real shader text (D3D11 WARP); **[source]** read in the pinned ComfyAtmosphere source or this repo; **[Phase 1]** reported in an earlier handoff, not re-checked; **[hypothesis]** reasoned, not shown.

I did not read, write or run anything under `D:\Octowow`, did not touch the running game, and deployed nothing. All work is in a clone of the repository.

## 1. Repository state

| Item | State |
|---|---|
| `main` | `a33d877` "Phase 1 handoff". Holds the ReShade port (PhotonWoW), EqShaders, nine `patch_comfy_*.py` text patches, EqPixelBridge, the disabled EqUIGate/EqBridge/EqFog, EqProfiles. No tests, no CI. |
| `grass-assessment` | 8 commits ahead of `main`: dense-grass Comfy source patch, `tools/eqgrass/` (MPQ, DBC, M2 tools, 45 tests), a Windows CI workflow that compiled ComfyAtmosphere v0.17.1-alpha + grass for x86, and `check_comfy_patches.py`. It was never merged. **Merged into `phase2-rendering-stability`.** |
| Never committed (HANDOFF_PHASE1.md section 7) | `EqLoadingScreens/`, `addons/EqLoadingGate/`, `foliagewind/`, `assets/`, `build/`, `tools/eqgrass_*.py`, `tools/eq_rainsplash.py`, `tools/patch_comfy_fog*.py`, `patch_comfy_lamp*.py`, `patch_comfy_lightshape.py`, `tools/merge_comfy_patches.sh`, `EQFOLIAGEWIND_FINDINGS.md`, uncommitted edits in `EqPixelBridge.cpp` and `EqUIGate.cpp`. They exist only on the user's machine (if at all). The fog, lamp, lightshape and foliage patches cannot be part of a reproducible build until someone commits them. |
| Overwritten / lost | At least six sessions installed their own whole `comfyatmos.dll`; patches were dropped at least twice (HANDOFF_PHASE1.md section 4). The merge script and a mingw build (`comfyatmos.dll.mingw-test`, never run) are outside the repo. What the live DLL contains is unknown to me: I may not read it. |
| Duplicate trees | `Shaders/PhotonWoW*` (the v0.3 ReShade port) and `EqShaders/Shaders/PhotonWoW/` are two copies of the same headers. Only the second is used by `EqShaders.fx`. Left alone; a drift risk. |

## 2. Status by workstream

Categories: **V** validated in game (one view or more, by the user or a capture someone read) / **O** implemented and tested offline / **U** implemented, unverified / **P** partial / **M** missing or abandoned / **B** known broken.

| Workstream | Phase 1 status [Phase 1] | Phase 2 status |
|---|---|---|
| Outdoor shadow and ambient balance (Comfy strength 60) | V at one Lakeshire facade | unchanged |
| MSAA 0/1 requirement for Comfy's depth | V | unchanged |
| Water: reflect patch | V at one view | in the consolidated build, **U** |
| Water: bed colour, shore, wave tiling, shoref, glint | U | in the consolidated build, **U**; proven to apply to the pinned source together (section 5) |
| Ground anti-tiling | U | unchanged |
| Interior lighting (indoor floor in `PS_Lighting`) | U | unchanged; its interaction with the tone toe is now measured (section 4, dark areas) |
| Camera-height darkening | not understood | still **not found** (section 4) |
| HUD excluded from world effects | M; EqUIGate **B** (hung the game) | new method **O** (maths) + **U** (capture add-on); EqUIGate stays retired |
| Lamps, fog, foliage wind | U (patches outside the repo) | **M** for reproducible builds: not in any branch |
| Clouds (volume slab) | U | **U**, in the build |
| Dense grass (Comfy copies) | built in CI | **U**, in the build; never run |
| Rain: weather state bridge (`eq_weather`) | U | unchanged |
| Rain splash patch (`patch_comfy_splash.py`, alpha x 0.45) | U | **suspect**: edits the wrong shader (section 4) |
| Rain splash on the real splash shader | M | new `comfy/0002`: opacity and distance fade, **O** (compiled ps_3_0, fade function run on WARP), never run in game |
| Rain streak visibility, exposure ("shelter") detection | M | root cause found for visibility; shelter detection **M** (blocker) |
| Wet ground / puddles (`Wet.fxh`, `PW_ENABLE_WET`) | U | unchanged, compiles |
| Loading screens | V at 3440x1440 (reported) | not in the repo |
| Ambient audio, character models | M / not applicable | out of scope |

## 3. Prioritised issue register

| # | Pri | Issue | State |
|---|---|---|---|
| 1 | P0 | HUD, nameplates, quest icons, floating text affected by world effects | Method built and tested offline; capture add-on built but never run; quest-icon draw stage unknown |
| 2 | P0 | EqUIGate hung the game | Cause not proven; three candidates; design no longer calls ReShade from inside the frame |
| 3 | P1 | Dark areas: lifted blacks, crushed toe, flat shadow detail | Fixed in shader code, measured offline; look not seen in game |
| 4 | P1 | Camera-dependent brightness | Not found; protocol in IN_GAME_VALIDATION.md |
| 5 | P1 | Rain streaks invisible in the dark and in fog | Root cause found; fix designed, not built (needs a draw capture) |
| 6 | P1 | Rain visible in sheltered spots outdoors | Not fixable from draw counts; needs a top-down occlusion map (blocker) |
| 7 | P1 | Rain splash opacity, far shimmer | `comfy/0002` |
| 8 | P1 | The Phase 1 splash patch edits a shader that is probably not the main splash draw | Kept for reproduction, flagged in the manifest |
| 9 | P1 | Patches that exist only on the user's disk (fog, lamp, lightshape, foliage) | Not reproducible; must be committed |
| 10 | P2 | Unknown content of the live DLL | Run `ear_build.py verify-dll` on a copy of it (read-only) when the game is closed |
| 11 | P2 | Duplicate shader trees | Not touched |
| 12 | P2 | Rain on water rings, wet-ground reflections, puddles | Not started this phase |

## 4. Root causes

### P0: HUD affected by world effects, and why EqUIGate hung

Frame order, as measured by EqUIGate's own pass dumps in Phase 1 [Phase 1]: world passes on Comfy's redirected target, shadow-map passes with no colour target, Comfy's composite into the game's real back-buffer image T, then the client's UI as a few passes on T with hundreds of small blended draws, then DXVK's blit to the swapchain. ReShade runs on the swapchain image after all of that, so every effect sees the finished UI. Depth cannot separate it: UI drawn over geometry inherits that geometry's depth (HANDOFF.md section 4).

Nameplates and floating combat text are UI frames in the client's design, so they come in the UI passes (**[hypothesis]**, not captured). Quest "!" icons over NPC heads are not known to be UI frames: in the 1.12 client they may be world-space models drawn in the world passes, in which case no stage boundary can separate them and only a per-draw rule can. This must be captured (docs/phase2/UI_ISOLATION.md).

Why EqUIGate hung. The cause is **not proven**: the watchdog thread that would have dumped stacks was disabled because it crashed the game on unload. Three candidates, none excluded:
1. It called `effect_runtime::render_effects` through a hand-built vtable call (slot 10, `thiscall`) from a MinGW build, while ReShade's classes use the MSVC ABI. The slot number was counted by hand [source]. `EqPixelBridge.cpp`'s header records that hand-made calls into ReShade objects "froze the game twice" [source].
2. It called `render_effects` from inside a `begin_render_pass` event. ReShade's own effect passes then fire `begin_render_pass` and draw events into the add-on while it was mid-trigger; its pass and draw counters were polluted by ReShade's own effect passes (dozens, with the bloom pyramid), which feed the next frame's trigger [source, hypothesis].
3. Effects were recorded into DXVK's command buffer at a point DXVK's own state tracking does not expect [hypothesis].

The replacement (docs/phase2/UI_ISOLATION.md) removes all three: no call into ReShade, no effect rendering inside the frame, compiled by MSVC with the real headers.

### P1: dark areas

Measured by running the real tone path (decode, look layer, grade, tonemap, encode) on neutral greys; sRGB in, sRGB out [measured, `tests/test_dark_areas.py`, `tools/synthetic_previews.py`]:

| sRGB in | 0.000 | 0.010 | 0.030 | 0.050 | 0.100 | 0.200 | 0.500 | 0.800 |
|---|---|---|---|---|---|---|---|---|
| Phase 1 chain, look layer on (default) | **0.048** | 0.048 | 0.050 | 0.055 | 0.086 | 0.198 | 0.569 | 0.857 |
| Phase 1 chain, look layer off (Photon only) | 0.000 | 0.000 | 0.005 | **0.013** | 0.043 | 0.142 | 0.567 | 0.851 |
| Phase 2 chain | 0.000 | 0.010 | 0.030 | 0.050 | 0.099 | 0.198 | 0.569 | 0.857 |

Causes, in order of size:
1. **Lifted black (grey wash).** The look layer's shadow floor (`eq_fantasy_pre_tonemap`) adds a constant even to black: black comes out at 0.048 (12/255), and everything from 0 to 0.03 lands on 0.048 to 0.050, so the darkest texture detail is flattened. The `hue` term is clamped to 0.3 at black, so it lifts to grey.
2. **Crushed toe.** Photon's Lottes operator was designed for scene-referred HDR; here it re-tonemaps an image the game already tonemapped: 0.05 becomes 0.013.
3. **`pw_expand_ldr` divided by `max(luma, 1e-4)`**, darkening every pixel under linear 1e-4 (sRGB 0.0125) by up to 100 percent.
4. **Decode and encode are not inverses.** `pow(x, 2.2)` in, Photon's sqrt EOTF out: 0.01 round-trips to 0.005.
5. **Sharpening runs in the dark** (CAS, faded only by distance) and amplifies noise and dither; now faded out under sRGB luma 0.04 to 0.20.
6. Not a cause here: the indoor floor (`PS_Lighting`, x0.30 to 0.52) is a deliberate darkening and is kept; it is no longer re-crushed by the toe.

Fix (`EqShaders/Shaders/EqShaders/ToneChain.fxh`): where the lit scene is very dark, return the game's own pixel (encoded with the exact inverse of the decode), blending into the graded result between linear luma 0.0005 and 0.03 (sRGB 0.04 to 0.19). Black stays black, shadows keep hue and texture, brighter pixels change by at most 0.004. `EqDarkRestore = 0` restores Phase 1 exactly. The whole tone path is now one function used by both the pass and the tests.

Not found: **camera-dependent brightness.** The tone path has no view-dependent term. Suspects are AO (depth and normals are view-dependent), Comfy's shadow-map coverage edge (Phase 1 saw a curved hard edge across a tree and dock at one angle [Phase 1]) and Comfy's view-direction terms (`comfyMistToward`, volume). Isolation needs the game (IN_GAME_VALIDATION.md, test D3).

Synthetic preview metrics (7 scenes: daylight with tree shadow, shadow under an overhang, cave, interior, night, candlelight, torchlight; `docs/phase2/previews/`): the old chain moved every scene's 1st-percentile black to 0.048 to 0.052 and cut distinct dark levels (night 15 to 5); the new chain matches the input. These are **synthetic images, not game screenshots**, and only cover per-pixel tone mapping, not AO, bloom, fog or Comfy.

### P1: rain visibility and attenuation

The game's rain streaks are blended `DESTCOLOR`, `SRCCOLOR` with no depth write and a 16 x 128 texture [source: `comfyatmos.cpp` `IsRainStreak`]. That blend computes `2 * src * dst`: it only multiplies what is behind, and adds no light. On a dark or night background `dst` is small, so the streak changes almost nothing (a pixel of 0.02 can move by at most 0.04); in fog the background is bright but the streak's contrast against it is low (**[hypothesis]**). That is the located cause of "poor rain visibility" at night and in dark places. It is not a post-process problem and cannot be fixed in EqShaders. A fix needs an additive, lit streak drawn by Comfy (a pixel shader on the streak draw, lit by the sky and lamp light). I designed it but did not build it: it needs the vertex shader's outputs from a live draw capture, and writing it blind would risk the game. **Not implemented.**

Weather state and exposure: `EqPixelBridge` and `eq_weather()` already deliver type and grade; they are zone-wide. Indoors the game draws no rain (measured in Phase 1) so the indoor flag works. Under an open roof the game still draws 85 to 88 percent of its rain [Phase 1], so "draws exist" is not shelter. A screen-space test (look up from the splash pixel in the depth buffer) cannot work: the ray that passes through the point above a sheltered spot continues past it and never hits the roof above. Real exposure needs a top-down depth map (a vertical "rain light" shadow map, which Comfy's shadow-map machinery could render from the casters it already caches). **Blocked; not implemented.**

### P1: rain splashes

- **The Phase 1 splash patch probably edits the wrong shader.** `patch_comfy_splash.py` multiplies alpha by 0.45 in `kSplashPsHlsl`, the fixed-function particle form. Comfy's own comment above `kRainSplashPsHlsl` says "the particles of the fixed-function form above were not them", and the splashes Phase 1 measured (11 to 13 draws of about 6,000 triangles, vertex-shader built) go through `kRainSplashPsHlsl` [source]. So the 0.45 factor likely changed little. Kept in the build so Phase 1 is reproduced; marked in the manifest.
- `comfy/0002-rain-splash-opacity-distance.patch` edits the real shader: `[water] rainSplash` (opacity, default 0.7) and `rainSplashDist` (fade-out distance, default 60 yards; 0 turns it off). The shader keeps its under-water test. It adds one depth read and 30 instruction slots: 380 stock, 410 patched, of 512 [measured with D3DCompiler_47]. Defaults are chosen from reasoning, not from seeing the game.
- Splash animation (atlas indexing), size, lighting and wet-ground/puddle work were **not** changed: the frame index and size come from the client's vertex shader, which Comfy does not rewrite, and judging the result needs the game.

## 5. Backend consolidation

`build/ear-build.json` + `tools/ear_build.py`. Findings: eight of the nine Phase 1 text patches apply to the pinned upstream **source** unchanged (the HLSL is a raw string there with the same bytes as in the DLL). The ninth, `cloudvol`, found the end of its shader at the next NUL byte, which a source file does not have: applied to source it took the whole rest of `clouds.cpp` for the shader and overwrote it with spaces, keeping the file size. The first CI run caught it (MSVC C2026, string too big); my first local check had not, because the size was unchanged and the other checks looked only at the patched region. Fixed by ending the shader at its closing delimiter in source files (`patch_comfy_cloudvol.py`, 4 lines) and guarded by tests (tail of every patched file intact, delimiters balanced, no literal over the MSVC limit). The stock water shader literal is 16,133 bytes against MSVC's 16,380 limit, so future water-shader patches have about 250 bytes of room; the pipeline splits a literal that grows past the limit into adjacent literals (byte-identical after compilation). One pipeline: pinned commit `73bebaa` (tag v0.17.1-alpha), then `comfy/*.patch`, then the text patches in the documented order, then one compile. `apply` writes a manifest with hashes, byte ranges changed and overlaps; it refuses a CRLF checkout, a second application, a wrong commit and any undeclared overlap. The only overlap is `reflect` then `shoref`, which `shoref` was written to supersede. See HANDOFF_PHASE2.md for the test results. The CI job compiles the result and writes `comfyatmos.ear-<version>.dll` as a workflow artifact; nothing is installed.

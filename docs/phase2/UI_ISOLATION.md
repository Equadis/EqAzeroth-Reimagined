# UI isolation: keeping the HUD out of the world effects

**Bottom line:** The method is built and its maths is tested offline, but the capture that feeds it has never run in the game, and one question (where quest icons are drawn) needs a live capture before anyone can say the P0 is closed. Everything is off by default.

## Design

Two facts decide it: ReShade only sees finished frame buffers, and UI pixels cannot be told apart from world pixels by depth, colour, brightness or screen position (and those are ruled out anyway). What does separate them is **time**: the client draws the UI after Comfy's composite. So we keep a copy of the frame from just before the UI, and let the draws themselves tell us which pixels the UI touched.

```
client frame:  world passes -> shadow maps -> Comfy composite on T -> [UI starts] UI passes on T -> DXVK blit -> present
EqUILayer:                                                          copy T -> snapshot (one copy, outside any render pass)
ReShade at present (EQ_UI_SNAPSHOT=1):  effects run on the SNAPSHOT (no UI in it, so nothing blooms off a nameplate)
                                        final pixel = client's own pixel wherever it differs from the snapshot, else the effected world
```

| Part | File | What it does | Status |
|---|---|---|---|
| UI-start detector | `addons/EqUILayer/ui_stage.h` | Finds the first heavy render pass on the back-buffer image from the pass sequence. Pure C++; re-entrancy guard; one trigger per frame; bounded memory. | **O**: `tests/ui_stage_test.cpp` (frames shaped like the measured ones, login screens, DXVK image rotation, re-entry, 20,000-pass frames, 5,000 fuzz frames) |
| Capture add-on | `addons/EqUILayer/EqUILayer.cpp` | At the UI-start pass: barrier, `copy_resource`, barrier. At ReShade's `reshade_begin_effects`: bind the copy to texture semantic `EQ_PREUI`, set `EqPreUIValid`. Never renders effects, never calls `render_effects`. Disables itself for the session on any failure. | **Compiles** (MSVC x86, no warnings). **Never run.** Off unless `EqUILayer.ini` has `Enabled=1`. |
| Compositing | `EqShaders/.../UIComposite.fxh`, wired in `EqShaders.fx` behind `EQ_UI_SNAPSHOT` (default 0) | `eq_ui_snapshot_composite`: the client's pixel where the UI drew (any 8-bit channel changed), else the effected world. | **O**: `tests/test_ui_composite.py` runs the real HLSL on WARP |
| Exact layer mode | same file, `eq_ui_over` | `ui.rgb + world * (1 - ui.a)` for a UI rendered into its own premultiplied target. Equal to the client's SRCALPHA blend for any alpha (tested). | **O** maths only; no capture exists for it |

What the tests show (synthetic scenes with opaque, translucent and overlapping UI over bright, dark and bloomed backdrops): UI pixels equal the client's pixels bit for bit; everything else gets the effects; overlap order and alpha are preserved because the client's blend is kept, not re-derived; a 1/255 change counts as UI and less does not. They do **not** test the capture, the state tracking of DXVK or ReShade, or any real frame.

### Known limits (decided, not hidden)
- A translucent UI pixel keeps the **un-effected** world behind it: a chat box shows a rectangle of original-look world. The exact mode (premultiplied layer) would fix that, but needs the UI rendered into its own target, which needs a D3D9-side hook; not built.
- Detection is "the pixel changed", so a UI blend that changes a pixel by less than 0.5/255 reads as untouched. Invisible by definition.
- It needs the snapshot and the final frame in the same format (exact equality). A format mismatch would read every pixel as UI and turn the effects off; `EqUILayer` logs the format.
- Only the swapchain-sized target T is copied (one full-frame copy per frame, GPU only; not measured).

## Why not the other ways
- **Run effects before the UI** (EqUIGate): needs a call into ReShade in the middle of the client's frame. See STATUS_REPORT.md for why that is the suspected hang.
- **Mask by colour, brightness or region:** excluded by the brief, and wrong (a UI frame can be any colour; the minimap and the chat move).
- **Make Comfy and EqShaders draw in the same place:** Comfy's passes run between world and UI already (`[rays] placement = 0`), but EqShaders' bloom, AO and tonemap need a ReShade runtime; the snapshot is the smallest bridge.

## Open question: where do quest icons and nameplates draw?
- Nameplates, floating combat text, unit frames, action bars: UI frames, drawn in the UI passes. **[hypothesis]** from the 1.12 client design.
- Quest "!" and "?" icons over NPC heads: unknown. If they are models in the world passes, the snapshot contains them and they are processed like any world object (fog, bloom). Protecting them needs a per-draw rule (the texture, as Comfy already does for the splash and the rain mist: `IsSplashDraw`, `MistFileReady`), which needs their texture name from a live capture.
- Capture plan: with `EqUILayer.ini` `Diag=1` (not yet implemented; add a per-pass dump like EqUIGate's Ctrl+F10) and Comfy's F12 probe, stand next to a quest giver and read which pass and texture the icon has.

## Safety properties (reviewed in code, tested where noted)
No blocking call and no wait. No recursion: events caused by our own commands are ignored (`Reentry`, tested). No resource destroyed on the render thread (old-size copies are kept until the device is destroyed; at most four, then the add-on switches off). Any failure turns the add-on off for the session and the shader falls back to the normal full-frame path (`EqPreUIValid` false). Never calls into `effect_runtime::render_effects`. Never blocks a client command (every event returns `false`).

# Tests that need the real game (deferred)

**Bottom line:** Nothing below has been run. None of it should happen on the Hardcore installation. Use a throwaway copy of the game folder (or a character that does not matter), start nothing through EqUpdater, and leave `D:\Octowow` as it is. Each item names what to look at and what a pass looks like.

| ID | What | How | Pass |
|---|---|---|---|
| A1 | The consolidated DLL loads | Build artifact from CI, copied into a throwaway game folder; read `Logs\comfyatmos.log` | log shows 50+ shaders compiled, no `failed`; both rain-splash lines present |
| A2 | The DLL contains what the manifest says | `python -I tools/ear_build.py verify-dll <copy of dll>` | every step `patched` or `superseded` |
| A3 | Live DLL audit | Same command on a **copy** of the live DLL, game closed | tells which Phase 1 patches the live DLL lacks |
| B1 | UI start is found | `EqUILayer.ini` `Enabled=1`; read `Logs\EqUILayer.log` | "snapshot WxH format N created", captures about once per frame, no "DISABLED" |
| B2 | No hang | Run B1 for 30 minutes, zone, open maps, login/logout | no freeze |
| B3 | UI untouched | Build EqShaders with `EQ_UI_SNAPSHOT=1`; stand in front of a bright sky and a dark cave with nameplates on | nameplates, unit frames, bars identical with effects on and off (F7) |
| B4 | Quest icon stage | Stand by a quest giver with `Diag` pass dump (to be added) and Comfy's F12 probe | records the pass and texture of the icon |
| B5 | Third-party addons | Run with a unit-frame and a nameplate addon | same as B3 |
| C1 | Dark areas look | Inn at night, cave, a shaded forest floor, candlelit room; F7 on/off, `EqDarkRestore` 0 and 1 | blacks stay black, texture visible, no grey wash, mid-tones unchanged |
| C2 | Interior floor | Same inn, day and night | the indoor floor (0.30 to 0.52) now reads right; if too dark, raise it in `PS_Lighting` |
| C3 | Sharpening | Dark wall at 1440p | no grain shimmer |
| D3 | Camera-dependent brightness | One fixed spot; rotate only the camera; F7 off (EqShaders), then Comfy AO/volume/`comfyMistToward` off one at a time | find which toggle removes the change |
| E1 | Rain splash opacity and distance | Rain, open ground; `[water] rainSplash` 0.3, 0.7, 1.0; `rainSplashDist` 0, 30, 60 | splashes fade smoothly with distance, nothing pops |
| E2 | Which shader the splashes use | Comfy debug view 33 and the probe's `RAIN SPLASHES` lines | confirms the real draw is the vertex-shader one (`kRainSplashPsHlsl`) and that the Phase 1 0.45 patch had little effect |
| E3 | Rain at night | Rain at night, lit and unlit | confirms streaks vanish in the dark (the blend analysis); needed before building the lit-streak fix |
| E4 | Shelter | Open ground, under a tree, under an open roof, indoors | records what the game draws in each (Phase 1 table), for the top-down-map design |
| F1 | Frame time | `/atmos framelog` with and without `EqUILayer`, `rainSplashDist` | numbers from the game only; nothing offline stands in for them |

Do not report offline numbers as FPS. The only timing measured in this phase is shader instruction counts (rain splash pixel shader: stock 380 of 512 ps_3_0 slots, patched 410).

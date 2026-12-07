# WoW: Forever rain, what is known and what EAR can take (2026-12-06)

**Bottom line:** the public record on WoW: Forever's rain is two journalist write-ups of one Blizzard teaser video. No patch notes, no settings, no technical detail. Nothing here is measured from the game or the video.

## Stated by the sources (video descriptions, not Blizzard text)
Sources: Shacknews (2026-09-24), PCGames.de (2026-09-27). PC Gamer, Kotaku and Icy Veins were not readable.
- Visual: heavy rain and fog in Elwynn Forest; drops "burst realistically" on the ground (the only ground-splash claim).
- Sound: outdoor rain varies with intensity; some thunder; indoors a muffled rain with rain on the roof audible.
- Not mentioned anywhere: puddles, wet surfaces, streaks, darkening, loop names or counts.

## What EAR can do, by constraint
| Item | Status | Why |
|---|---|---|
| Splash opacity and distance fade | built, compiled, offline-tested (`comfy/0002`) | on the real shader `kRainSplashPsHlsl` |
| Splash crown/ring look | NOT built | the client draws a 256x256 A1R5G5B5 texture in ten draws of about 6,000 triangles; its layout (single sprite or atlas cells) and the vertex shader's UV output are unknown. A procedural ring written blind could draw garbage. Needs one draw capture (E2 in IN_GAME_VALIDATION.md). |
| Intensity-varying and muffled-indoor rain sound | NOT built | needs replacing game audio (MPQ) or an add-on that triggers sounds; both forbidden while the Hardcore character is live, and "classic sound only" is the current requirement. |

## Next, once a capture exists
1. Read the splash texture and the UV range per quad from the capture.
2. Replace the texture lookup with a ring that expands over the sprite's life plus a few upward droplets, lit by the scene's sun/ambient so it does not glow in shade.
3. Test on the WARP runner with the real HLSL, then compare on synthetic frames (labelled synthetic).

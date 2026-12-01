// EqShaders/ToneChain.fxh
//
// The final tone path as ONE function, so the in-game pass (PS_Composite) and the offline tests run the same code, plus the
// dark-area guard.
//
// WHY THE GUARD EXISTS (measured with the real HLSL, tools/dark_audit.py; sRGB in -> sRGB out, neutral grey, defaults):
//   * Photon's Lottes toe acts on an image the game already tone-mapped: 0.05 -> 0.016, 0.10 -> 0.043 (crushed blacks, texture lost).
//   * The look layer's shadow floor adds a constant: pure black 0.000 -> 0.048 (12/255) and everything from 0 to 0.03 lands on
//     0.048..0.050, so the darkest texture detail is flattened into a grey wash.
//   * The decode (pow 2.2) and the encode (Photon's sqrt EOTF) are not inverses in the toe (0.01 -> 0.005).
// The game (and Comfy) already decided how dark a shadow is. Where the lit scene is very dark we therefore hand back the game's own
// pixel, encoded with the exact inverse of the decode, and blend into the graded result as the scene gets brighter. Black stays black,
// shadows keep their texture and hue, and brighter pixels are untouched. EqDarkRestore = 0 gives the previous behaviour exactly.

#ifndef EQ_TONECHAIN_FXH
#define EQ_TONECHAIN_FXH

uniform float EqDarkRestore <
    ui_type = "slider"; ui_category = "EqShaders dark areas";
    ui_label = "Dark-area guard";
    ui_tooltip = "1 = shadows keep the game's own darkness, texture and colour (no lifted black, no crushed toe). 0 = previous behaviour.";
    ui_min = 0.0; ui_max = 1.0; ui_step = 0.01;
> = 1.0;

uniform float EqDarkKneeLo <
    ui_type = "slider"; ui_category = "EqShaders dark areas";
    ui_label = "Guard: fully restored below (linear luma)";
    ui_min = 0.0; ui_max = 0.02; ui_step = 0.0001;
> = 0.0005;

uniform float EqDarkKneeHi <
    ui_type = "slider"; ui_category = "EqShaders dark areas";
    ui_label = "Guard: fully graded above (linear luma)";
    ui_tooltip = "0.03 linear is about 0.19 in sRGB. Raise it to protect more of the mid-tones from the toe.";
    ui_min = 0.005; ui_max = 0.2; ui_step = 0.001;
> = 0.03;

uniform float EqSharpenDarkFloor <
    ui_type = "slider"; ui_category = "EqShaders dark areas";
    ui_label = "Sharpening: fully off below (sRGB luma)";
    ui_tooltip = "Sharpening amplifies noise and dither in dark pixels. It fades in between this and 5x this.";
    ui_min = 0.0; ui_max = 0.1; ui_step = 0.005;
> = 0.04;

float3 eq_finite3(float3 c)
{
    return float3(isfinite(c.x) ? c.x : 0.0, isfinite(c.y) ? c.y : 0.0, isfinite(c.z) ? c.z : 0.0);
}

// ref709: the lit scene in linear Rec.709 (what the game drew, after Comfy), graded_srgb: the graded, tone-mapped result
float3 eq_dark_restore(float3 ref709, float3 graded_srgb)
{
    ref709 = max(eq_finite3(ref709), 0.0);
    float y = dot(ref709, float3(0.2126, 0.7152, 0.0722));
    float w = smoothstep(EqDarkKneeLo, max(EqDarkKneeHi, EqDarkKneeLo + 1e-4), y);
    w = lerp(1.0, w, saturate(EqDarkRestore));
    float3 game = pow(saturate(ref709), 1.0 / 2.2);   // exact inverse of PS_Prep's pow(x, 2.2)
    return lerp(game, graded_srgb, w);
}

// scene: linear Rec.2020, exposure and vignette already applied. Returns display (gamma) colour.
float3 eq_tone_chain(float3 scene, bool look)
{
    scene = max(eq_finite3(scene), 0.0);
    float3 ref709 = mul(PW_REC2020_TO_REC709, scene);
    float3 s = scene;
    if (look) s = eq_fantasy_pre_tonemap(s);
    s = pw_grade_input(s);
    s = pw_tonemap(s);
    s = saturate(mul(PW_REC2020_TO_REC709, s));
    s = pw_grade_output(s);
    if (look) s = eq_fantasy_post_grade(s);
    return saturate(eq_dark_restore(ref709, saturate(pw_display_eotf(s))));
}

// 0 in the darks, 1 from 5x the floor: how much of the sharpened image to use. srgb: the unsharpened display colour.
float eq_sharpen_dark_weight(float3 srgb)
{
    float y = dot(srgb, float3(0.2126, 0.7152, 0.0722));
    return smoothstep(EqSharpenDarkFloor, max(EqSharpenDarkFloor * 5.0, EqSharpenDarkFloor + 1e-3), y);
}

#endif

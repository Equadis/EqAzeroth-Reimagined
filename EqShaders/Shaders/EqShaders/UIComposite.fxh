// EqShaders/UIComposite.fxh
//
// Keeps the user interface out of the world effects. Pure functions (no textures), so tests run this exact text.
//
// Two ways to know what the UI covers, neither uses colour, brightness or a screen region:
//
//  A. Snapshot difference (EQ_UI_SNAPSHOT=1, needs the EqUILayer add-on). The add-on copies the colour target once, at the moment the
//     client starts drawing its interface (see addons/EqUILayer/ui_stage.h). Every pixel the UI drew over differs from that copy in at
//     least one 8-bit channel, every other pixel is bit-identical. The effects run on the COPY (a world with no UI in it, so nothing
//     blooms off a nameplate and AO never reads a button), and the final image takes the game's own pixel wherever the UI touched.
//     UI pixels are therefore never modified: colour, brightness and the game's alpha blending are exactly what the client drew.
//     Limit: a translucent UI pixel keeps the un-effected world behind it (a small rectangle of "original" world behind a chat box).
//
//  B. Premultiplied UI layer (exact, for a future renderer-side capture). If the UI is rendered into its own target cleared to 0
//     with colour = src.rgb*a + dst.rgb*(1-a) and alpha = a + dst.a*(1-a), then  out = ui.rgb + world_effected * (1 - ui.a)
//     is bit-for-bit what the client's blending would have given over the effected world, for any blend mode that is a function of
//     source alpha. Not wired to a capture yet (see docs/phase2/UI_ISOLATION.md).

#ifndef EQ_UICOMPOSITE_FXH
#define EQ_UICOMPOSITE_FXH

// 1 where the final frame differs from the pre-UI snapshot in any 8-bit channel (the UI drew there), else 0.
float eq_ui_touched(float3 pre, float3 fin)
{
    float3 d = abs(fin - pre) * 255.0;
    return (max(d.x, max(d.y, d.z)) >= 0.5) ? 1.0 : 0.0;
}

// effected_world: the post-processed world (made from the snapshot); fin: the client's final pixel; pre: the snapshot pixel.
float3 eq_ui_snapshot_composite(float3 effected_world, float3 pre, float3 fin)
{
    return lerp(effected_world, fin, eq_ui_touched(pre, fin));
}

// B. exact over-composite of a premultiplied UI layer on the effected world
float3 eq_ui_over(float3 effected_world, float4 ui_premul)
{
    return ui_premul.rgb + effected_world * (1.0 - saturate(ui_premul.a));
}

// what the client's SRCALPHA / INVSRCALPHA blend gives for one UI element over a backdrop (the reference for tests)
float3 eq_ui_blend_srcalpha(float3 backdrop, float3 src_rgb, float src_a)
{
    return src_rgb * src_a + backdrop * (1.0 - src_a);
}

#endif

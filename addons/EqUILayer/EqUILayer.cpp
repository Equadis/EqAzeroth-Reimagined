// EqUILayer: ReShade add-on that gives EqShaders a copy of the frame as it was BEFORE the client drew its interface.
//
// It replaces EqUIGate's approach. EqUIGate called effect_runtime::render_effects in the middle of the client's frame, through a
// hand-built MinGW vtable call (slot 10, thiscall), from inside a begin_render_pass event, and the game hung (see
// docs/phase2/UI_ISOLATION.md for the analysis). This add-on makes NO such call:
//   * it never renders effects, never calls into effect_runtime::render_effects, never touches another thread;
//   * the only commands it records are one barrier / copy_resource / barrier sequence on the command list ReShade handed to the
//     event, outside any render pass (the event fires before the pass begins);
//   * at the point ReShade itself renders effects (reshade_begin_effects, at present) it binds the copy to the texture semantic
//     EQ_PREUI and sets the effect's EqPreUIValid flag. EqShaders (built with EQ_UI_SNAPSHOT=1) then runs the effects on the copy
//     and takes the client's own pixel wherever the interface drew (EqShaders/UIComposite.fxh).
// It is built with MSVC against the real ReShade headers, so every virtual call is made by the compiler, not by hand.
//
// OFF BY DEFAULT: needs EqUILayer.ini next to WoW.exe with  [EqUILayer] Enabled=1.  Any failure (resource creation, size change we
// cannot follow, too many frames without a trigger) switches the add-on off for the session and EqShaders falls back to its normal
// full-frame behaviour. NOT yet run in the game: see the validation list in docs/phase2/IN_GAME_VALIDATION.md.
//
// Build: addons/build_msvc.ps1 (x86). Log: Logs\EqUILayer.log.

#define NOMINMAX
#include <windows.h>
#include <reshade.hpp>
#include <cstdio>
#include <cstdarg>
#include <string>
#include <vector>

#include "ui_stage.h"

using namespace reshade::api;

namespace
{
    ear::UiStageTracker g_tracker;
    CRITICAL_SECTION g_cs;
    bool g_cs_ready = false;
    FILE* g_log = nullptr;
    bool g_enabled = false;
    bool g_failed = false;          // set once, for the session
    device* g_device = nullptr;

    resource g_snap = {};
    resource_view g_snap_srv = {};
    uint32_t g_snap_w = 0, g_snap_h = 0;
    format g_snap_fmt = format::unknown;
    std::vector<resource> g_retired;          // resources of an old size, destroyed with the device (no wait_idle on the render thread)
    std::vector<resource_view> g_retired_views;
    // A capture is consumed by the first effects run after it, so the order of ReShade's present event and its effects does not matter.
    uint64_t g_capture_seq = 0, g_consumed_seq = 0;
    uint64_t g_frame = 0, g_captures = 0, g_empty_frames = 0, g_seq_at_last_present = 0;
    effect_uniform_variable g_valid_var = {};
    bool g_valid_var_looked_up = false;

    void logf(const char* fmt, ...)
    {
        if (!g_log) return;
        va_list a; va_start(a, fmt); vfprintf(g_log, fmt, a); va_end(a);
        fputc('\n', g_log); fflush(g_log);
    }

    struct Lock { Lock() { EnterCriticalSection(&g_cs); } ~Lock() { LeaveCriticalSection(&g_cs); } };

    void fail(const char* why)
    {
        if (!g_failed) logf("DISABLED for this session: %s", why);
        g_failed = true;
    }

    bool ensure_snapshot(resource target)
    {
        const resource_desc d = g_device->get_resource_desc(target);
        if (d.type != resource_type::texture_2d || d.texture.samples != 1) { fail("colour target is not a single-sample 2D texture"); return false; }
        if (g_snap.handle != 0 && g_snap_w == d.texture.width && g_snap_h == d.texture.height && g_snap_fmt == d.texture.format) return true;
        if (g_snap.handle != 0)
        {
            if (g_retired.size() >= 4) { fail("the target size keeps changing"); return false; }
            g_retired.push_back(g_snap); g_retired_views.push_back(g_snap_srv);
            g_snap = {}; g_snap_srv = {};
        }
        const format typed = format_to_default_typed(d.texture.format, 0);   // the non-sRGB view of whatever the target is
        const resource_desc nd(d.texture.width, d.texture.height, 1, 1, d.texture.format, 1, memory_heap::default_,
                               resource_usage::copy_dest | resource_usage::shader_resource);
        if (!g_device->create_resource(nd, nullptr, resource_usage::shader_resource, &g_snap)) { fail("create_resource failed"); return false; }
        if (!g_device->create_resource_view(g_snap, resource_usage::shader_resource, resource_view_desc(typed), &g_snap_srv))
        { fail("create_resource_view failed"); return false; }
        g_snap_w = d.texture.width; g_snap_h = d.texture.height; g_snap_fmt = d.texture.format;
        logf("snapshot %ux%u format %u created", g_snap_w, g_snap_h, static_cast<unsigned>(g_snap_fmt));
        return true;
    }

    void on_draw_any() { Lock l; if (g_enabled && !g_failed) g_tracker.OnDraw(); }

    bool on_draw(command_list*, uint32_t, uint32_t, uint32_t, uint32_t) { on_draw_any(); return false; }
    bool on_draw_indexed(command_list*, uint32_t, uint32_t, uint32_t, int32_t, uint32_t) { on_draw_any(); return false; }

    bool on_begin_render_pass(command_list* cmd, uint32_t count, const render_pass_render_target_desc* rts, const render_pass_depth_stencil_desc*, render_pass_flags)
    {
        Lock l;
        if (!g_enabled || g_failed || !g_device) return false;
        const uint64_t rt = (count >= 1 && rts) ? rts[0].view.handle : 0;
        if (!g_tracker.OnBeginPass(rt)) return false;
        // the UI starts with this pass: take the copy now, outside the pass, with our own commands guarded against re-entry
        ear::UiStageTracker::Reentry guard(g_tracker);
        const resource target = g_device->get_resource_from_view(rts[0].view);
        if (target.handle == 0 || !ensure_snapshot(target)) return false;
        cmd->barrier(target, resource_usage::render_target, resource_usage::copy_source);
        cmd->barrier(g_snap, resource_usage::shader_resource, resource_usage::copy_dest);
        cmd->copy_resource(target, g_snap);
        cmd->barrier(g_snap, resource_usage::copy_dest, resource_usage::shader_resource);
        cmd->barrier(target, resource_usage::copy_source, resource_usage::render_target);
        ++g_capture_seq;
        ++g_captures;
        return false;   // never block the client's own command
    }

    void on_present(command_queue*, swapchain*, const rect*, const rect*, uint32_t, const rect*)
    {
        Lock l;
        if (!g_enabled) return;
        g_tracker.EndFrame();
        ++g_frame;
        if (g_capture_seq == g_seq_at_last_present) ++g_empty_frames; else g_empty_frames = 0;
        g_seq_at_last_present = g_capture_seq;
        if ((g_frame % 1800) == 0) logf("frame %llu: %llu captures, %llu frames in a row without one", (unsigned long long)g_frame, (unsigned long long)g_captures, (unsigned long long)g_empty_frames);
    }

    // the moment ReShade is about to render its effects: bind the copy (valid only if this frame has one) and set the flag
    void on_begin_effects(effect_runtime* runtime, command_list*, resource_view, resource_view)
    {
        Lock l;
        if (!g_enabled) return;
        if (!g_valid_var_looked_up)
        {
            g_valid_var_looked_up = true;
            g_valid_var = runtime->find_uniform_variable("EqShaders.fx", "EqPreUIValid");
            if (g_valid_var.handle == 0) logf("EqShaders.fx has no EqPreUIValid (built without EQ_UI_SNAPSHOT=1?): nothing to drive");
        }
        const bool ok = !g_failed && g_snap.handle != 0 && g_capture_seq > g_consumed_seq;
        g_consumed_seq = g_capture_seq;
        if (ok) runtime->update_texture_bindings("EQ_PREUI", g_snap_srv, g_snap_srv);
        if (g_valid_var.handle != 0) runtime->set_uniform_value_bool(g_valid_var, ok);
    }

    void on_destroy_device(device* dev)
    {
        Lock l;
        if (dev != g_device) return;
        if (g_snap_srv.handle) dev->destroy_resource_view(g_snap_srv);
        if (g_snap.handle) dev->destroy_resource(g_snap);
        for (auto v : g_retired_views) dev->destroy_resource_view(v);
        for (auto r : g_retired) dev->destroy_resource(r);
        g_retired.clear(); g_retired_views.clear();
        g_snap = {}; g_snap_srv = {}; g_device = nullptr; g_valid_var_looked_up = false; g_valid_var = {};
    }

    void on_init_device(device* dev) { Lock l; g_device = dev; }
}

extern "C" __declspec(dllexport) const char* NAME = "EqUILayer";
extern "C" __declspec(dllexport) const char* DESCRIPTION = "Gives EqShaders a copy of the frame from before the interface was drawn. Never renders effects itself.";

BOOL APIENTRY DllMain(HMODULE hModule, DWORD reason, LPVOID reserved)
{
    switch (reason)
    {
    case DLL_PROCESS_ATTACH:
    {
        if (!reshade::register_addon(hModule)) return FALSE;
        InitializeCriticalSection(&g_cs);
        g_cs_ready = true;
        char path[MAX_PATH];
        GetModuleFileNameA(nullptr, path, MAX_PATH);
        std::string dir = path;
        dir.resize(dir.find_last_of("\\/") + 1);
        CreateDirectoryA((dir + "Logs").c_str(), nullptr);
        g_log = fopen((dir + "Logs\\EqUILayer.log").c_str(), "w");
        g_enabled = GetPrivateProfileIntA("EqUILayer", "Enabled", 0, (dir + "EqUILayer.ini").c_str()) != 0;   // off unless asked for
        ear::UiStageConfig cfg;
        cfg.heavyDraws = static_cast<uint32_t>(GetPrivateProfileIntA("EqUILayer", "HeavyDraws", 20, (dir + "EqUILayer.ini").c_str()));
        cfg.minPriorDraws = static_cast<uint32_t>(GetPrivateProfileIntA("EqUILayer", "MinPriorDraws", 200, (dir + "EqUILayer.ini").c_str()));
        cfg.skipHeavy = static_cast<uint32_t>(GetPrivateProfileIntA("EqUILayer", "SkipHeavyPasses", 0, (dir + "EqUILayer.ini").c_str()));
        g_tracker = ear::UiStageTracker(cfg);
        logf("EqUILayer loaded: Enabled=%d HeavyDraws=%u MinPriorDraws=%u SkipHeavyPasses=%u", g_enabled, cfg.heavyDraws, cfg.minPriorDraws, cfg.skipHeavy);
        reshade::register_event<reshade::addon_event::init_device>(on_init_device);
        reshade::register_event<reshade::addon_event::destroy_device>(on_destroy_device);
        reshade::register_event<reshade::addon_event::draw>(on_draw);
        reshade::register_event<reshade::addon_event::draw_indexed>(on_draw_indexed);
        reshade::register_event<reshade::addon_event::begin_render_pass>(on_begin_render_pass);
        reshade::register_event<reshade::addon_event::present>(on_present);
        reshade::register_event<reshade::addon_event::reshade_begin_effects>(on_begin_effects);
        break;
    }
    case DLL_PROCESS_DETACH:
        reshade::unregister_addon(hModule);
        if (g_log) fclose(g_log);
        g_log = nullptr;
        if (g_cs_ready && !reserved) DeleteCriticalSection(&g_cs);
        break;
    }
    return TRUE;
}

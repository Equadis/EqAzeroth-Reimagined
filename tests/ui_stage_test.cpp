// Offline test of the UI start detector (addons/EqUILayer/ui_stage.h): the exact header the add-on compiles, driven with synthetic
// render-pass traces shaped like the frames measured in-world (docs/phase2/UI_ISOLATION.md). No game, no ReShade, no graphics device.
#include "../addons/EqUILayer/ui_stage.h"
#include <cstdio>
#include <cstdlib>
#include <random>

static int g_fail = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++g_fail; } } while (0)

struct Step { uint64_t rt; uint32_t draws; };

// plays one frame; returns the index of the pass at which the tracker said "UI starts now" (-1 none) and how many times it did
static int Play(ear::UiStageTracker& t, const std::vector<Step>& passes, int* count = nullptr)
{
    int at = -1, n = 0;
    for (size_t i = 0; i < passes.size(); ++i)
    {
        if (t.OnBeginPass(passes[i].rt)) { if (at < 0) at = static_cast<int>(i); ++n; }
        for (uint32_t d = 0; d < passes[i].draws; ++d) t.OnDraw();
    }
    t.EndFrame();
    if (count) *count = n;
    return at;
}

// in-world frame as measured: 3 world passes on Comfy's target W, 4 shadow passes (no colour target), Comfy composite + rays on T,
// then the interface: two heavy passes on T, then a small DXVK pass
static std::vector<Step> WorldFrame(uint64_t T)
{
    return { {0x10, 900}, {0x10, 700}, {0x10, 400}, {0, 120}, {0, 80}, {0, 60}, {0, 40}, {T, 6}, {T, 4}, {T, 450}, {T, 180}, {0x99, 1} };
}

int main()
{
    {   // learns on the first frame, then triggers once, at the first heavy pass on T (index 9), not at the light composite passes
        ear::UiStageTracker t;
        int n = 0;
        CHECK(Play(t, WorldFrame(0x20), &n) == -1 && n == 0);
        CHECK(t.LearnedTarget() == 0x20 && t.LearnedOrdinal() == 3);
        CHECK(Play(t, WorldFrame(0x20), &n) == 9 && n == 1);
        CHECK(t.FramesTriggered() == 1);
    }
    {   // the swapchain image rotates between frames (DXVK): after the set is learned it triggers every frame
        ear::UiStageTracker t;
        const uint64_t imgs[3] = { 0x20, 0x21, 0x22 };
        int triggered = 0;
        for (int f = 0; f < 30; ++f) { int n = 0; Play(t, WorldFrame(imgs[f % 3]), &n); CHECK(n <= 1); triggered += n; }
        CHECK(triggered >= 24);
    }
    {   // login / loading screen: the first pass already is the UI. Nothing is ever triggered.
        ear::UiStageTracker t;
        int total = 0;
        for (int f = 0; f < 20; ++f) { int n = 0; Play(t, { {0x20, 180}, {0x20, 60}, {0x99, 1} }, &n); total += n; }
        CHECK(total == 0);
    }
    {   // our own commands (copy, barrier) re-enter the pass events: they are ignored and cannot trigger or corrupt the counts
        ear::UiStageTracker t;
        Play(t, WorldFrame(0x20));
        int n = 0;
        for (size_t i = 0; i < WorldFrame(0x20).size(); ++i)
        {
            const Step s = WorldFrame(0x20)[i];
            const bool fire = t.OnBeginPass(s.rt);
            if (fire)
            {
                ++n;
                ear::UiStageTracker::Reentry guard(t);
                CHECK(!t.OnBeginPass(0x20));          // a pass our copy would begin
                for (int k = 0; k < 1000; ++k) t.OnDraw();   // draws our code would issue
            }
            for (uint32_t d = 0; d < s.draws; ++d) t.OnDraw();
        }
        t.EndFrame();
        CHECK(n == 1);
        Play(t, WorldFrame(0x20), &n);                  // the frame after must look exactly like one without re-entry
        CHECK(n == 1 && t.LearnedPriorDraws() == 2000 + 300 + 10);
    }
    {   // a frame that does not look like the learned one (menu with few draws before the UI) does not trigger
        ear::UiStageTracker t;
        Play(t, WorldFrame(0x20));
        int n = 0;
        Play(t, { {0x10, 30}, {0x20, 6}, {0x20, 4}, {0x20, 450}, {0x20, 180} }, &n);
        CHECK(n == 0);
    }
    {   // runaway shape: far more passes than the bound. Memory stays bounded, nothing crashes, and no more than one trigger happens
        ear::UiStageTracker t;
        std::vector<Step> huge;
        for (int i = 0; i < 20000; ++i) huge.push_back({ 0x20, 25 });
        int n = 0;
        Play(t, huge, &n);
        Play(t, huge, &n);
        CHECK(n <= 1);
    }
    {   // fuzz: random frames, random handles, never more than one trigger per frame and never a trigger without a prior frame
        std::mt19937 rng(7);
        ear::UiStageTracker t;
        for (int f = 0; f < 5000; ++f)
        {
            std::vector<Step> v;
            const int np = static_cast<int>(rng() % 40);
            for (int i = 0; i < np; ++i) v.push_back({ (rng() % 5 == 0) ? 0u : 0x20u + rng() % 4, static_cast<uint32_t>(rng() % 700) });
            int n = 0;
            Play(t, v, &n);
            CHECK(n <= 1);
        }
    }
    {   // the frame counters
        ear::UiStageTracker t;
        for (int f = 0; f < 10; ++f) Play(t, WorldFrame(0x20));
        CHECK(t.FramesSeen() == 10 && t.FramesTriggered() == 9);
    }
    std::printf(g_fail ? "ui_stage_test: %d FAILED\n" : "ui_stage_test: all passed\n", g_fail);
    return g_fail ? 1 : 0;
}

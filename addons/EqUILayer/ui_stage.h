// ui_stage.h: finds the moment the client starts drawing its interface, from the sequence of render passes alone.
// Pure C++17, no Windows and no ReShade types, so tests/ui_stage_test.cpp runs the exact code the add-on runs.
//
// What a frame looks like (measured with EqUIGate's Ctrl+F10 dumps, in-world, OctoWoW + DXVK + ComfyAtmosphere):
//   world passes on Comfy's redirected target -> shadow-map passes (no colour target) -> Comfy composite into the game's real
//   back-buffer image T -> UI: a few passes on T with hundreds of small blended draws -> DXVK blit to the swapchain.
// So the UI starts at the first "heavy" pass on T. Every frame we learn  T (colour target of the last heavy pass),  K (the ordinal,
// among the passes on T, of the first heavy pass) and  P (draws issued before it); the next frame we report the start of the K-th
// pass on T, but only when at least P/2 draws came before it, so the login and loading screens (where the first pass already is the
// UI) are left alone.
//
// Safety properties (all tested):
//   * It only OBSERVES. It never calls into the graphics API; the caller decides what to do when UiStart() says "now".
//   * Re-entrancy: events caused by our own commands (copy, barrier) must be wrapped in Reentry guard; they are ignored.
//   * At most one trigger per frame; a frame that never reaches the trigger simply has none (the effect then runs on the whole frame).
//   * Bounded memory: at most kMaxPasses passes are recorded per frame, kMaxSet back-buffer handles are remembered.
//   * A frame with an implausible shape (no heavy pass, too many passes) disables nothing permanently but clears what was learned.
#pragma once
#include <cstdint>
#include <vector>

namespace ear
{
    struct UiStageConfig
    {
        uint32_t heavyDraws = 20;     // a pass with at least this many draws counts as UI-heavy
        uint32_t minPriorDraws = 200; // never trigger with fewer draws than this before the pass
        uint32_t skipHeavy = 0;       // heavy passes on T to let through before triggering
    };

    class UiStageTracker
    {
    public:
        static constexpr size_t kMaxPasses = 4096;
        static constexpr size_t kMaxSet = 8;

        explicit UiStageTracker(UiStageConfig c = {}) : cfg_(c) {}

        // Call at every Present. Closes the frame in progress and learns from it.
        void EndFrame()
        {
            ClosePass();
            Learn();
            ++frames_;
            if (triggered_) ++triggeredFrames_;
            cur_ = Frame();
        }

        void OnDraw()
        {
            if (depth_) return;
            ++cur_.draws;
            ++curDraws_;
        }

        // Call at every begin_render_pass with the first colour target's handle (0 when there is none).
        // Returns true when this pass is the start of the UI: the caller captures NOW, before the pass begins.
        bool OnBeginPass(uint64_t rt)
        {
            if (depth_) return false;
            ClosePass();
            inPass_ = true;
            curRt_ = rt;
            curDraws_ = 0;
            curPrior_ = cur_.draws;
            if (T_ == 0 || K_ == 0 || rt == 0 || !InSet(rt) || cur_.triggered) return false;
            ++cur_.tOrdinal;
            if (cur_.tOrdinal == K_ && cur_.draws >= cfg_.minPriorDraws && cur_.draws * 2 >= P_)
            {
                cur_.triggered = true;
                triggered_ = true;
                return true;
            }
            return false;
        }

        // wrap the add-on's own commands: events they cause are not counted and cannot trigger
        struct Reentry
        {
            explicit Reentry(UiStageTracker& t) : t_(t) { ++t_.depth_; }
            ~Reentry() { --t_.depth_; }
            UiStageTracker& t_;
        };

        uint64_t FramesSeen() const { return frames_; }
        uint64_t FramesTriggered() const { return triggeredFrames_; }
        uint64_t LearnedTarget() const { return T_; }
        uint32_t LearnedOrdinal() const { return K_; }
        uint32_t LearnedPriorDraws() const { return P_; }
        bool TriggeredThisFrame() const { return cur_.triggered; }

    private:
        struct Rec { uint64_t rt; uint32_t draws; uint32_t prior; };
        struct Frame { uint32_t draws = 0; uint32_t tOrdinal = 0; bool triggered = false; std::vector<Rec> passes; };

        void ClosePass()
        {
            if (!inPass_) return;
            if (cur_.passes.size() < kMaxPasses) cur_.passes.push_back({ curRt_, curDraws_, curPrior_ });
            inPass_ = false;
        }

        bool InSet(uint64_t h) const { for (uint64_t v : set_) if (v == h) return true; return false; }

        void Learn()
        {
            triggered_ = cur_.triggered;
            int last = -1;
            for (int i = static_cast<int>(cur_.passes.size()) - 1; i >= 0; --i)
                if (cur_.passes[static_cast<size_t>(i)].draws >= cfg_.heavyDraws) { last = i; break; }
            if (last < 0) { T_ = 0; K_ = 0; P_ = 0; return; }
            const uint64_t T = cur_.passes[static_cast<size_t>(last)].rt;
            uint32_t ordinal = 0, K = 0, P = 0, heavy = 0;
            for (const Rec& p : cur_.passes)
            {
                if (p.rt != T) continue;
                ++ordinal;
                if (p.draws >= cfg_.heavyDraws && heavy++ == cfg_.skipHeavy) { K = ordinal; P = p.prior; break; }
            }
            T_ = T; K_ = K; P_ = P;
            if (T != 0 && !InSet(T)) { set_.push_back(T); if (set_.size() > kMaxSet) set_.erase(set_.begin()); }   // DXVK rotates the views
        }

        UiStageConfig cfg_;
        Frame cur_;
        std::vector<uint64_t> set_;
        uint64_t T_ = 0, curRt_ = 0, frames_ = 0, triggeredFrames_ = 0;
        uint32_t K_ = 0, P_ = 0, curDraws_ = 0, curPrior_ = 0;
        int depth_ = 0;
        bool inPass_ = false, triggered_ = false;
    };
}

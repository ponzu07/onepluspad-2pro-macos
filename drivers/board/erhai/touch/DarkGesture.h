// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "StylusHid.h"

namespace erhaitouch {
// 純正NT36536のnvt_enable_black_gesture。消灯中だけコントローラーに判定を任せる。
struct DarkGesture {
    bool armed = false;

    template<class Ops>
    void park(Ops &o, bool entering)
    {
        o.mask();
        if (!o.ready()) {
            armed = false;
            return;
        }
        if (entering) {
            armed = false;
            if (!o.allowed(false) || !o.stopPen() || !o.ready()) return;
            if (!stylus::hostCommand(0x13, [&](uint16_t cmd){ o.command(cmd); },
                                    [&](){return o.status();}, [&](unsigned ms){o.sleep(ms);})) return;
            o.sleep(50);
            if (!o.ready() || !o.allowed(false)) return;
            o.clear();
            armed = true;
        } else if (armed && !o.allowed(false)) {
            armed = false;
        } else if (armed && o.latched()) {
            o.clear();
            if (o.doubleTap()) {
                armed = false;
                if (o.ready()) o.allowed(true);
                return;
            }
        }
        if (armed && o.ready()) o.arm();
        else armed = false;
    }
};
}

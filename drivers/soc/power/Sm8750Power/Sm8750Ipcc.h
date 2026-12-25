// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace Sm8750Ipcc {
// sm8750.dtsiのsmp2p-soccpは送受信ともクライアント46、信号はqcom-ipcc.hのSMP2P。
constexpr uint32_t kClientAop = 0, kClientLpass = 3, kClientSoccp = 46, kSignalGlinkQmp = 0, kSignalSmp2p = 2;
constexpr uint32_t ipccId(uint32_t client, uint32_t signal) { return client << 16 | (signal & 0xffff); }
constexpr uint32_t kSoccpSmp2p = ipccId(kClientSoccp, kSignalSmp2p);
constexpr uint32_t kEvSmp2p = 1, kEvGlink = 2, kEvAop = 4;

constexpr uint32_t ipccEvent(uint32_t id) {
    switch (id) {
    case ipccId(kClientLpass, kSignalSmp2p):
    case kSoccpSmp2p:
        return kEvSmp2p;
    case ipccId(kClientLpass, kSignalGlinkQmp):
        return kEvGlink;
    case ipccId(kClientAop, kSignalGlinkQmp):
        return kEvAop;
    default:
        return 0;
    }
}
}

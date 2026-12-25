// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "../Sm8750Ipcc.h"
#include <cassert>

int main() {
    using namespace Sm8750Ipcc;
    // Linuxのsm8750.dtsiとqcom-ipcc.cに従った受信ID。AOPはIDが0でも有効。
    assert(ipccEvent(0x002e0002) == kEvSmp2p);
    assert(ipccEvent(0x00030002) == kEvSmp2p);
    assert(ipccEvent(0x00030000) == kEvGlink);
    assert(ipccEvent(0) == kEvAop);
    assert(ipccEvent(0x002e0000) == 0);
    assert(ipccEvent(0x002e0001) == 0);
    assert(ipccEvent(0x002f0002) == 0);
    assert(ipccEvent(0xffffffff) == 0);
}

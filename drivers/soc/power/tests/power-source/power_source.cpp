// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host test for PowerSource.cpp property publication and stale reset.
#include "../../PowerSource.cpp"
#include <assert.h>
#include <stdio.h>

using namespace erhaipower;

static PbmState makeBattery(int32_t vbatUv, int32_t currentUa, bool online) {
    PbmState b = {};
    auto set = [&](int field, int32_t val) {
        b.value[field] = val;
        b.valid |= pagani_bm_bit(field);
    };
    set(PbmStatus, currentUa < 0 ? 1 : 2);
    set(PbmPresent, 1);
    set(PbmCapacity, 8200);
    set(PbmVoltage, vbatUv);
    set(PbmCurrent, currentUa);
    set(PbmTemperature, 3120);
    set(PbmChargeCounter, 9840000);
    set(PbmDesign, 12140000);
    set(PbmFull, 12000000);
    set(PbmUsbOnline, online ? 1 : 0);
    set(PbmUsbVoltage, 5000000);
    set(PbmUsbCurrent, 1500000);
    set(PbmUsbAdapter, 17);
    set(PbmUsbCurrentMax, 2000000);
    set(PbmUsbInputLimit, 1500000);
    return b;
}

static const OSNumber *chargerReason() {
    auto *data = dynamic_cast<const OSDictionary *>(erhaipower::published->psProperty("ChargerData"));
    return data ? dynamic_cast<const OSNumber *>(data->getObject("NotChargingReason")) : nullptr;
}

static void checkReason(uint64_t expected) {
    const OSNumber *nested = chargerReason();
    assert(nested && nested->bits() == 64 && nested->value() == expected);
}

int main() {
    IOService owner;
    Sm8750ChargeContract contract = {};
    ChargeView view;
    view.modelKnown = true;
    view.online = true;
    view.enabled = true;
    view.limitHeld = true;
    PbmState battery = makeBattery(4000000, -1500000, true);

    assert(publish(&owner, battery, contract, view, 10000));
    assert(published && published->isCharging() == false);
    const OSBoolean *full = dynamic_cast<const OSBoolean *>(published->psProperty("FullyCharged"));
    assert(full && full->getValue() == false);
    checkReason(0x01000000u);

    view.limitHeld = false;
    assert(publish(&owner, battery, contract, view, 10000));
    assert(published->isCharging() == true);
    checkReason(0);

    view.limitHeld = true;
    assert(publish(&owner, battery, contract, view, 10000));
    checkReason(0x01000000u);
    invalidate();
    const OSBoolean *valid = dynamic_cast<const OSBoolean *>(published->psProperty("TelemetryValid"));
    assert(valid && valid->getValue() == false);
    checkReason(0);

    PbmState offline = makeBattery(4000000, 1500000, false);
    view.online = false;
    view.limitHeld = true;
    assert(publish(&owner, offline, contract, view, 10000));
    assert(published->isCharging() == false);
    checkReason(0);

    // Readings go out once a second, what the system acts on at once.
    const unsigned before = published->statusUpdates;
    offline.value[PbmVoltage] -= 10000;
    assert(publish(&owner, offline, contract, view, 10250) && published->statusUpdates == before);
    offline.value[PbmCapacity] -= 100;
    assert(publish(&owner, offline, contract, view, 10500) && published->statusUpdates == before + 1);
    assert(publish(&owner, offline, contract, view, 11499) && published->statusUpdates == before + 1);
    assert(publish(&owner, offline, contract, view, 11500) && published->statusUpdates == before + 2);
    view.online = true;
    assert(publish(&owner, battery, contract, view, 11600) && published->statusUpdates == before + 3);

    const auto *parent = published;
    assert(parent->registered_ && parent->attachedTo_ == &owner);
    const unsigned services = IOService::liveServices;
    const unsigned attachments = IOService::liveAttachments;
    const unsigned registrations = IOService::registrations;
    battery.value[PbmCycles] = 0;
    battery.valid |= pagani_bm_bit(PbmCycles);
    for (unsigned step : {1u, 2u}) {
        const unsigned detached = IOService::detachCalls;
        IOService::failAttachOnCall = IOService::attachCalls + step;
        assert(publish(&owner, battery, contract, view, 12000));
        assert(IOService::attachCalls == IOService::failAttachOnCall);
        assert(IOService::liveAttachments == attachments);
        assert(IOService::liveServices == services);
        assert(IOService::detachCalls == detached + step - 1);
        assert(IOService::registrations == registrations);
        assert(published == parent && parent->attachedTo_ == &owner);
        assert(!published->isCharging());
        checkReason(0x01000000u);
    }

    IOService::failAttachOnCall = 0;
    const unsigned calls = IOService::attachCalls;
    view.limitHeld = false;
    for (unsigned now : {13000u, 14000u}) {
        assert(publish(&owner, battery, contract, view, now));
        assert(IOService::attachCalls == calls + 2);
        assert(IOService::liveAttachments == attachments + 2);
        assert(IOService::liveServices == services + 2);
        assert(IOService::registrations == registrations + 2);
        assert(published == parent && parent->attachedTo_ == &owner);
        assert(published->isCharging());
        checkReason(0);
    }

    puts("PowerSource: ChargerData NotChargingReason is 64-bit and resets on release/stale");
    return 0;
}

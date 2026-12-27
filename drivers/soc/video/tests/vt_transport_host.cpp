// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "EncHostFixture.h"
#include "Sm8750VideoVTContract.h"
#include "vt_record.inc"
#include <cassert>
#include <cstdio>

static constexpr IOReturn kIOReturnBadArgument = -1, kIOReturnNoMemory = -2, kIOReturnNotPermitted = -3;
static droidvm_vtpv_record droidvm_vtpv_log[LogEntries];
static uint32_t droidvm_vtpv_messages, droidvm_vtpv_refused;
static IOLock *captureLock;

struct SendBuffer {
  uint8_t bytes[512] = {};
  void *getBytesNoCopy() { return bytes; }
};

struct AppleVideoToolboxParavirtualizationUserClient {
  SendBuffer buffer;
  SendBuffer *send = &buffer;
  uint64_t capacity = sizeof buffer.bytes;
  int ownerPid = 0;
  uint8_t uuids[1][16] = {{1}};
  unsigned uuidCount = 1;
  std::vector<uint32_t> received;
  void *host = &received;

  IOReturn message(uint64_t, const uint64_t *, unsigned, uint64_t *);
  void deliver(const uint64_t *ids, unsigned count) {
    using namespace vtwire;
    Writer w(buffer.bytes, sizeof buffer.bytes);
    w.header(count ? cc("efrm") : cc("decs"), FlagRequest, uuids[0], 1);
    if (count) {
      uint8_t time[24] = {};
      put32(time + 8, 30);
      put32(time + 12, 1);
      w.s64(cc(",frm"), 1);
      w.raw(cc(",pts"), cc("=tim"), time, sizeof time);
      put64(time, 1);
      w.raw(cc(",dur"), cc("=tim"), time, sizeof time);
      w.uuid(cc(",uui"), uuids[0]);
    }
    uint64_t status = 1;
    assert(message(w.size(), ids, count, &status) == kIOReturnSuccess && !status);
  }
};

static int droidvm_vthost_message(void *host, const uint8_t *, uint32_t, const uint32_t *ids, unsigned count) {
  static_cast<std::vector<uint32_t> *>(host)->assign(ids, ids + count);
  return 0;
}

static unsigned interleaved;
static const uint64_t *otherId;

// 別の接続が記録処理中に完了した場合を、スレッドの実行順に依存せず再現する。
static void captureMessage(const uint8_t *, uint32_t, uint32_t) {
  if (!interleaved) return;
  unsigned pending = interleaved;
  interleaved = 0;
  AppleVideoToolboxParavirtualizationUserClient other;
  other.ownerPid = 2;
  for (unsigned i = 0; i < pending; ++i)
    other.deliver(otherId, otherId ? 1 : 0);
  assert(other.received.size() == (otherId ? 1u : 0u));
  if (otherId) assert(other.received.front() == *otherId);
}

#include "vt_message.inc"

int main() {
  IOLock lock;
  captureLock = &lock;
  AppleVideoToolboxParavirtualizationUserClient client;
  client.ownerPid = 1;
  const uint64_t ids[] = {11, 22, 33, 44, 55};
  static_assert(sizeof(ids) / sizeof(ids[0]) == MaxSurfaces);
  unsigned failures = 0;
  for (unsigned n : {1u, LogEntries}) {
    for (auto id : {static_cast<const uint64_t *>(nullptr), ids + 1}) {
      otherId = id;
      interleaved = n;
      client.deliver(ids, 1);
      assert(!interleaved);
      if (client.received != std::vector<uint32_t>{11}) {
        std::fprintf(stderr, "%u other messages, expected ID 11, got %zu IDs, first %u\n",
                     n, client.received.size(), client.received.empty() ? 0u : client.received[0]);
        ++failures;
      }
    }
  }
  client.deliver(ids, MaxSurfaces);
  assert((client.received == std::vector<uint32_t>{11, 22, 33, 44, 55}));
  const uint64_t terminated[] = {22, 0, 33};
  client.deliver(terminated, 3);
  assert(client.received == std::vector<uint32_t>{22});
  client.deliver(nullptr, 0);
  assert(client.received.empty());
  captureLock = nullptr;
  client.deliver(ids, 1);
  assert(client.received == std::vector<uint32_t>{11});
  if (failures) return 1;
  std::puts("VT transport: per-request surface IDs passed");
}

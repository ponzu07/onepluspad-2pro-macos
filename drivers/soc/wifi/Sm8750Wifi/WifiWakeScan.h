// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "WifiSta.h"
#include "WifiUserControl.h"

namespace sm8750wifi {
inline void wakeScanOptions(StaOptions &o, bool partial, uint32_t joins)
{
  o.wakePartial = partial;
  if (partial && joins > 1) o.scanFirst = true;
}

// 最初の相手を認証前に解放し終わっていて、既に次の要求があるときだけ走査を再評価する。
struct WakeReplacement {
  uint32_t generation = 0;
  uint8_t security = 0;

  bool matches(uint32_t current, uint8_t mode, const WifiJoinRequest &request, bool allowed) const
  {
    return generation && generation == current && security == mode && request.nativeOwner &&
           request.generation == current && allowed;
  }
};

inline WakeReplacement wakeReplacement(const Sta &s, uint32_t first, uint32_t beforeDelete,
                                       const WifiJoinRequest &next, uint64_t now)
{
  if (!first || !s.options.wakePartial || s.scanFirstDone || s.candAt || s.rescansDone ||
      !s.stopAsked || s.error != kStaErrStopped || s.step != kStaStopped || s.vdevStartSent ||
      !s.peerMapped || !s.peerDeleteSent || !s.peerDeleted ||
      !beforeDelete || beforeDelete != first + 1 || !next.nativeOwner || next.generation != beforeDelete || !next.canStart(now)) return {};
  return {next.generation, s.security};
}

inline bool sameSuccessfulJoin(const WifiJoinRequest &request, uint32_t generation)
{
  return generation && request.nativeOwner && request.generation == generation && request.consumed && request.terminal == 1;
}

// 直前の周波数は受動走査の順序だけに使い、接続判定には新しい受信結果を渡す。
inline uint32_t wakeChannel(const ScanEntry &last, uint32_t generation, const WifiJoinRequest &request,
                            bool allowed, uint64_t now, uint8_t security, const ScanList *heard)
{
  if (!allowed || !generation || !request.nativeOwner || request.generation != generation || !request.canStart(now) ||
      !last.freq || last.hidden || !last.ssidLength || last.ssidLength > kSsidMax) return 0;
  if (!heard) return last.freq;
  for (uint32_t i = 0; i < heard->count; ++i)
    if (stadetail::wakeBeacon(last, heard->entries[i], security)) return last.freq;
  return 0;
}
}

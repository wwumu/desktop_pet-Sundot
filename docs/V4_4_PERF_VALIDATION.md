# V4.4 performance and lifetime checks

This workstream covers review R11/R12, R13, R15/R16 and measures R17.
The fixed desktop pixels, garden progression, and minigame rewards are unchanged.

## Exact hit masks

The same decoded and resized source image supplies both old and new hit
masks. The new bit is simply **alpha ≥ 24** at the original pixel
coordinate, with the existing Alpha8 row stride. Frame dimensions, outlines,
anchors, color pixmaps, transparency, and the 24-frame color LRU are unchanged.
The display path never decompresses a hit mask. QImage conversion failure
falls back to the original per-pixel alpha query.

On the same Windows PC, four fresh processes in alternating baseline/optimized/
optimized/baseline order used the project Python 3.14.10, Qt 6.12.1 offscreen,
no tray, no network, and isolated saves. Initialization was measured from
SundotApp construction through initial Qt events. Warm data followed 68 frame
lookups (every seventh registered key) with paints/event processing. Results
are indicative microbenchmarks, not a long-run memory/CPU guarantee.

| Sample | V4.3 baseline | V4.4 one-bit variant |
|---|---:|---:|
| Stored masks, 470 frames | 109.43 MiB | 13.68 MiB |
| Constructed process working set | 195.48–195.58 MiB | 99.81–100.34 MiB |
| Warm process working set | 220.51–220.75 MiB | 124.89–125.84 MiB |
| Warm private commit | 196.95–197.26 MiB | 101.28–102.20 MiB |
| Construct + initial events | 1.832–2.094 s | 2.195–2.216 s |
| Warm frame exercise | 0.208–0.233 s | 0.215–0.231 s |

Independently expanded every stored bit and compared 114,736,244 visible
source alpha pixels across 470 frames, with zero mismatches. Ran 16,920
actual zone queries across the same frames in both variants; results matched
exactly. These source/offscreen tests do not replace installed executable
checks, mixed-DPI physical mouse tests, or an overnight soak.

## Other safeguards

- R16: four short-lived garden menus and the blueprint dialog are freed after
  their native modal loops exit. The reused garden and workshop stay alive.
  The regression uses real opening/closing and flushes deferred deletion.
- R13: a failed worker start releases its slot immediately; the callback
  fires once asynchronously unless canceled. Existing cancellation and
  live-worker limits remain intact.
- R12: changing the normalized chat endpoint clears game/weather/tool grants;
  equivalent endpoint spellings keep existing same-scope choices. No request
  is sent by changing or enabling the connection.
- R11: the target activity receipt identity is captured locally when sending,
  never enters the model payload, and is checked again when confirming.
  If the same activity naturally finishes before the confirm click, its real
  completion is kept, but it is not reported or shared as a successful cancel.
- R17: V4.3-schema synthetic exact reward ledgers with 300/3,000/30,000 total
  entries wrote 22,531/203,430/2,012,431 bytes. Seven steady saves each had
  medians of 12.77/14.28/38.46 ms on this machine and reloaded all keys.
  This is an isolated synthetic disk-write measurement before merging the
  V4.4 persistence safeguards, not a real-player workload. No ledger caps or
  gameplay changes: truncation would let old awards be claimed again.

To run the focused non-network regression suite from the project root:
`$env:QT_QPA_PLATFORM='offscreen'; .venv\Scripts\python.exe -B -m unittest -v test_v44_perf_safety`

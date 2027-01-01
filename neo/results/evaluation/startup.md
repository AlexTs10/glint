# What takes three minutes before Neo is ready?

Five isolated launches of the interactive two-H100 server took **164–232 seconds**, with a median of **198.54 seconds** from worker start to a healthy loopback server. This excludes local app preparation, GPU allocation and image construction. All five loaded the same hybrid decoder. One trial used the fused hearing operation. The first job later ran out of GPU memory. The final job lost its workspace after readiness. Both supplied complete startup timings.

## Where the time went

We cross-checked the per-worker monotonic clock against the [timestamped milestones](startup.json) emitted by the pinned runtime. The log boundaries have one-second resolution. Each row includes everything between two messages. An interval is not a profile of the last operation named in it.

| Interval between log entries | Median | Range |
| --- | ---: | ---: |
| GPU inventory to bridge weights loaded | 38 s | 32–42 s |
| Bridge loaded to shared table initialization | 3 s | 2–4 s |
| Populate and map the 38.15 GiB host table | 20 s | 15–33 s |
| Table mapped to recurrent-kernel check | 61 s | 41–75 s |
| Kernel check to CUDA graph completion message | 8 s | 4–8 s |
| Graph completion to first prefill-cache message | 60 s | 58–63 s |
| Prefill cache to system prompt prefixes ready | 2 s | 1–2 s |
| Prefixes ready to final warmup | 3 s | 3–4 s |
| Final warmup to healthy server | 4 s | 3–5 s |

The medians are independent. Restoring the existing kernel cache took a median **0.57 s** and occurs inside the first interval. The server's own warmup message includes much earlier work. Removing the last dummy request would leave almost all of the observed startup time.

The first long interval includes [sharded decoder initialization](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/engine/tp_qwen4_mtp_engine.py#L1290-L1543). The second spans additional harness setup, [speech and vision model loading, synchronization and prefill caching](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/server/duplex.py#L836-L921). The logs cannot distinguish storage wait from unpacking and device transfer within those intervals.

## What to try

1. Measure individual CPU reads, weight conversions, GPU transfers and rank waits inside the two long intervals. Record cold and already-cached storage separately. [Modal's cold-start guide](https://modal.com/docs/guide/cold-start) describes concurrent reads. Stagger them to fit the 128 GiB host cap with the shared table resident.
2. If conversion dominates, prepack immutable per-rank tensors at the target precision once, keyed by checkpoint, engine revision, tensor parallelism and layout version. Verify tensor reconstruction and full action traces before reusing them. If storage dominates, test sequential reads and overlap upcoming transfers with current computation.
3. Keep the existing CUDA cache. [Modal's memory snapshot documentation](https://modal.com/docs/guide/memory-snapshots) describes limitations with multiprocess GPU programs and loading weights from storage. This two-process model is a poor first candidate for a snapshot shortcut.
4. Use a single already-warm engine for successive evaluations when they have compatible dependencies and isolation requirements. Reset conversations and inspect memory after each task. The first crash and the ~70 GiB used on rank zero after Arena make the memory guard important.

At the [evaluation list price](https://modal.com/pricing), the five measured startup intervals alone represent about $2.74 of worker time. At the approximately $11.48 per hour EU rate, a hypothetical five-minute session starting cold and retaining a worker for one minute afterward costs about $1.78 total. That is $21.37 per active hour when repeated without reuse. The estimate assumes the median startup, full allocation during the cooldown and no other overhead. A single occupied always-warm worker still costs $11.48 per hour.

## Reproduction

In the ignored evaluation directory, save timestamped logs for each interactive run as `boot/<label>.log`. The [parser](../../evals/performance/startup.py) checks for missing or duplicate milestones, mismatched hardware, reversed clocks and disagreement with the health-check time. It exports only durations. Run from the Neo directory.

```sh
python -m evals.performance.startup live="$INTERRUPTED_ID" main="$MAIN_ID" \
  live-stock="$STOCK_ID" live-fused="$FUSED_ID" arena-retry="$RETRY_ID"
```

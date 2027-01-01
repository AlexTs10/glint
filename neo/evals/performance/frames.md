# Mac frame processing

On this Mac, comparing the full pixel buffer before JPEG encoding saved about 6.3 ms at the median on an unchanged frame. A selection change cost about 0.47 ms extra. The app still encodes every frame. This experiment changes only the probe.

Run from `neo` on macOS with Swift installed. The probe reads main display dimensions and draws its own file browser in memory. It captures no screen content, sends no events and writes only summary statistics.

```sh
(
  set -e
  mkdir -p artifacts/performance
  workdir=$(mktemp -d)
  trap 'rm -f "$workdir/FrameProbe" && rmdir "$workdir"' EXIT
  swiftc -O -parse-as-library mac/Sources/DriveCore/Wire.swift \
    evals/performance/FrameProbe.swift -o "$workdir/FrameProbe"
  "$workdir/FrameProbe" > artifacts/performance/frames.json
)
```

## Measured on 1 January 2027

The active mode was 2940 × 1912 pixels at 1470 × 956 logical points. The probe used the app's 1280 × 832 target and ImageIO JPEG quality of 0.78. It ran with local model inference paused, using Swift 6.4.4 on arm64 macOS. Elapsed times below begin with a fresh target-sized bitmap and end with the packet returned by production `Wire.screen`.

| Frame | Path | Samples | Median ms | p95 ms | Mean process CPU ms |
| --- | --- | --- | --- | --- | --- |
| Changed | Current | 200 | 6.848 | 9.594 | 6.731 |
| Changed | Compare pixels first | 200 | 7.316 | 10.103 | 7.181 |
| Unchanged | Current | 200 | 6.935 | 10.039 | 6.783 |
| Unchanged | Compare pixels first | 200 | 0.658 | 1.321 | 0.689 |

The current path spent a median 6.794 ms encoding a changed frame and 6.923 ms encoding an unchanged one. Packet construction took 0.014 and 0.016 ms respectively. The candidate copies or accesses the image provider's data, compares every byte for equality and reuses the last JPEG only on a match with the same acknowledged action ID. Production packet construction still runs in both cases. All 400 measured packets matched byte for byte. Changed frames used 237,028 or 237,640 bytes, repeats used 17 bytes, and an extra unchanged frame after acknowledgement forced a fresh encode and full packet.

## Interpretation

After 16 warmups the probe alternated moving one highlighted row and holding it still. It reversed the two paths' order every four frames. Percentiles use nearest ranks. The JSON separates monotonic elapsed time from process CPU time. The Core Graphics resize proxy took a median 0.785 ms on changed frames and 0.821 ms on repeats. It uses medium interpolation and two reusable synthetic source images. ScreenCaptureKit resizes internally, so the proxy cannot establish the app's resize time. The totals exclude this proxy, capture, the 250 ms polling delay, transport and inference.

At these mean CPU costs a changed frame adds 0.451 ms and a repeat saves 6.095 ms. That puts the estimated break-even point near 6.9% exact repeats. Measure how often pixels match on a representative workload before adopting the cache. Validate pixel format, row layout, color profile, metadata and buffer access cost with real capture providers. The synthetic frames have fixed properties and the cache retains about 4.1 MiB of raw pixels. Preserve the fresh capture and full packet after every acknowledgement.

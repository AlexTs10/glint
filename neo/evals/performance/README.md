# Mac timing checks

The [frame processing probe](frames.md) compares JPEG encoding on every frame with checking for identical pixels first. It uses generated bitmaps.

Run the production Swift executor with a callback that intercepts every event.

```sh
mkdir -p artifacts/performance
swiftc -O -parse-as-library mac/Sources/DriveCore/{Wire,Executor}.swift \
  evals/performance/ExecutorProbe.swift -o artifacts/performance/probe
artifacts/performance/probe >artifacts/performance/executor.json
```

After ten warm-ups the probe measures 500 cancellations and clicks using monotonic time. The release time covers cancellation through the last intercepted key-up. The exit time also includes the cancelled task yielding. Neither measures the delay from a physical double Escape press or a spoken stop command. No input is posted to another app.

For historical capture timing, save only the existing SkydiveNeo ReplayKit request and SCStream deallocation lines from macOS unified logging in compact format. Run `python -m evals.performance.display artifacts/performance/capture.log`. It counts adjacent request times and drops unpaired requests from lifecycle latency. This proxy includes teardown and cannot establish the exact time from a frame becoming available to a JPEG reaching the server. No screen pixels or microphone data are needed.

## Synthetic double Escape and isolated window capture

The [timing report](../../results/evaluation/mac.md) covers two additional checks. Run these on a Mac with a graphical login and the Swift compiler. The capture executable preflights existing access and exits if unavailable. Its nonactivating test panel draws outside the displays. Only two points of a transparent margin intersect the left edge. It requires the exact window ID and process ID, and captures only that panel. It ignores mouse events, has no shadow and captures no cursor or audio. Do not replace that filter with a display capture.

```sh
set -e
mkdir -p artifacts/performance
python -m evals.performance.escape > artifacts/performance/escape.json
swiftc -O -parse-as-library evals/performance/CaptureProbe.swift -o artifacts/performance/CaptureProbe
artifacts/performance/CaptureProbe > artifacts/performance/capture-samples.json
artifacts/performance/CaptureProbe --encode-first > artifacts/performance/capture-direct.json
python -m evals.performance.capture --out artifacts/performance/capture.json
```

The Escape test builds the current app's key, close, stop and cancellation methods in a temporary directory, substitutes inert UI and service objects, and compiles the real executor with an intercepted output callback. It enqueues the second synthetic event on the main queue. A single key, expired pair, repeat, app-tagged key or unrelated key must leave the held input intact. A valid pair must release both held keys exactly once. No global keyboard monitor is installed. The sample ends at the final intercepted event.

The capture test requires a 1,280 × 832 image with the exact current marker. A missing, stale or malformed sequence cannot pass the [aggregation checks](capture.py). The first run verifies the marker before compressing. The second compresses first to remove the cost of checking the marker from the JPEG endpoint. Neither retains image data. The capture clock starts just after the drawing transaction is flushed. It ends on the one-shot API return or first matching stream callback. Stream setup is outside the clock.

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

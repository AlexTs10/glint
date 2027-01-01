# What the Mac contributes to latency

**1 January 2027, Apple M3, 16 GB, battery power.** On a synthetic window, keeping a ScreenCaptureKit stream running reduced median frame delivery by **45–50%** versus the one-shot API. Most frames still missed the 16 ms target. The Mac released held keys very quickly once the emergency stop reached the test handler. Audio interpretation in the remote worker took much longer.

## A numbered window, captured without desktop content

The probe used a private 1,470 × 956 point window and asked for 1,280 × 832 output. It compared the app's one-shot screenshot API to a stream configured for up to 60 fps. Two 50-frame blocks per method reversed the order, with five warmups each. The four blocks in each run received the correct markers in order. There were no stale frames before a match. The [measurement plan](../../../docs/research/2027-01-01-neo-capture.md) records the failed setup with a completely off-display panel and the transparent margin needed for ScreenCaptureKit to start.

| Test and method | Frame received, median / p95 | Under 16 ms | JPEG ready, median / p95 |
| --- | ---: | ---: | ---: |
| Verify marker first, one shot | 36.70 / 42.42 ms | 0/100 | 47.21 / 52.97 ms |
| Verify marker first, stream | 18.39 / 36.22 ms | 27/100 | 30.03 / 48.09 ms |
| Encode first, one shot | 43.00 / 62.02 ms | 0/100 | 48.91 / 69.49 ms |
| Encode first, stream | 23.67 / 38.16 ms | 15/100 | 30.77 / 43.55 ms |

The first run included marker inspection before JPEG encoding. The second run moved that check after encoding. Use the second pair for the JPEG endpoint. ImageIO used quality 0.78. Timing starts at the end of the drawing flush. The initial one-shot frames took 95 and 93 ms in the two runs. Stream startup is excluded. The stream still received every change in the warmups as well as the scored frames. [All block statistics](mac-capture.json) are available.

In the app, [refreshScreen](../../mac/Sources/SkydiveNeo/Drive.swift) waits 250 ms after each capture and send. Acknowledging an action requests a fresh frame immediately. The [historical log](mac-display.json) contained 509 requests at 3.01 per second, spaced 328 ms apart at the median. Request-to-disposal time was 57 ms. This includes teardown and answers a different question from frame delivery.

A persistent stream with a single latest frame could cut delay between actions. The app still needs a frame captured after the most recent input, and the model needs a reason to react. Keep frame identifiers and input acknowledgements together. Uploading every screen redraw would consume more network and GPU time. The [pixel comparison experiment](../../evals/performance/frames.md) shows where identical-frame detection can save work.

## Emergency stop

The [synthetic Escape probe](mac-escape.json) used the app's current handler and cancellation method bodies and the production executor. It delivered a valid second Escape after simulated 120 ms spacing, with two keys held. **All 500 trials released both keys exactly once.** From queuing the second Escape to the last intercepted key release, median time was 0.0078 ms, p95 was 0.0094 ms, and the maximum was 0.0677 ms. The [separate executor trial](mac-executor.json) observed a 9.18 ms maximum through the last release and 52.93 ms through asynchronous task exit. Input release precedes task cleanup.

These tests exclude physical key delivery, window-server hooks, a loaded main thread and remote traffic. The active session, UI and device dependencies were inert. A physical sub-50 ms guarantee remains unverified. In contrast, the [spoken-stop trial](live-hearing.md) lost a race with a pending click in both new runs. Keep a direct local emergency stop available even with a faster model.

[Reproduction commands](../../evals/performance/README.md) · [Capture probe](../../evals/performance/CaptureProbe.swift) · [Escape probe](../../evals/performance/escape.py)

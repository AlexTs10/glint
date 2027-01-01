# What happened while the games kept moving

Neo attempted all 13 English games. **Nine produced complete scores, averaging 35.22 out of 1,000.** A control that only launched the game averaged 9.89 on those same nine. Neo beat the control four times, tied it four times and fell behind once. This is a partial diagnostic. There is no 13-game Neo score.

The nine scores total 317. The four incomplete games could each contribute anywhere from zero to 1,000. Even granting perfect results on all four, the overall mean would be 332.08, below the engineering target of 450. The mathematical interval of 24.38 to 332.08 gives no estimate of the missing results. The [published benchmark](https://arxiv.org/abs/2612.35593) used a different agent interface. We did not reproduce its leaderboard conditions.

## Original attempts

| Game | Neo | Passive control | Inputs during completed play | Dropped turns |
| --- | ---: | ---: | ---: | ---: |
| A1 Cups | 0 | 0 | 0 | 3 |
| A2 Penguin | 55 | 39 | 3 | 2 |
| B1 That | 133 | 0 | 51 | 3 |
| B2 Chorus | 0 | 0 | 1 | 3 |
| B3 Foley | 0 | 0 | 1 | 1 |
| C1 Stop | 52 | 0 | 16 | 1 |
| C2 Studio | 37 | 0 | 8 | 5 |
| D1 Courier | Incomplete | 0 | — | 0 |
| D2 Festival | 0 | 0 | 7 | 9 |
| E1 Duet | Incomplete | 0 | — | 0 |
| E2 Desk | 40 | 50 | 4 | 5 |
| E3 Mask | Incomplete | 0 | — | 1 |
| E4 Robot | Incomplete | 0 | — | 0 |

Neo started 12 games itself, including Foley, Studio and Duet before their prompts finished. A single scripted Start click was needed for Festival after a 20-second grace period. Excluding that assisted start leaves 317 points across eight complete games. Dispatch counts above omit the lobby click. A posted input can be wrong.

Courier stopped after one level worth 733 points. Duet and Robot stopped after one level each, and Mask after three. Their completed levels were worth zero. All four exports explicitly say the ladder was incomplete. A left click was the last acknowledged input in each, 316–405 ms before the runner detected termination. The [game code](https://github.com/MiG-NJU/MiniSkydive/blob/b7c2c19481b74910b5afabc13981b1d23b92ba17/skydive-arena/arena.js#L414-L436) offers a Finish now button between levels. The traces lack click coordinates, so the intended target remains unknown. The [separate retry](operator-retry-interrupted.json) lost its worker before any game began. These four scores stay missing.

## The long gaps

Across 2,925.61 seconds of completed play, **2,820.15 seconds (96.40%)** fell between a Drive cancellation and the next start of a decode or the end of the game. A later cancellation during the same pause adds no extra time. This statistic includes legitimate waiting and stops. It measures the absence of another decision request. It cannot tell us whether the GPU was idle or what the correct action was.

The [server](../../neo_drive/session.py) continues to ingest audio after a cancellation. A new task needs a recognized end after a spoken turn. If the buffer exceeds 256 blocks of 240 ms, Drive discards the unfinished turn and cancels pending work. A new screen by itself cannot restart the task.

We [matched 33 discarded windows](arena-limits.json) to 33 unique cancellations using the audio block number, independent client clock and second-resolution server timestamps. **Thirty** windows began entirely after the supplied user speech. In every one, no new decode started in the previous 60 seconds. Twenty-nine such non-overlapping minutes occurred in the nine completed games, covering **59.47%** of their duration. This time overlaps the cancellation statistic and cannot be added to it. The limit is evidence that the controller had no complete turn to submit. Removing the limit alone would leave the missing decision unresolved.

The runner sends the game audio and user prompt in one stream. Sounds or in-game speech could be mistaken for a user interruption. A missed ending, an intentional pause and a missing visual wake-up can also leave the agent waiting. The [planned sound comparison](../../../docs/research/2027-01-01-neo-arena-sound.md) would replay the two visual games with and without effects. It did not run before the workspace stopped. Silent screens, alerts and actual user stops should be separate conditions in a follow-up.

## Method and evidence

We used the [pinned environments](https://github.com/MiG-NJU/MiniSkydive/tree/b7c2c19481b74910b5afabc13981b1d23b92ba17/skydive-arena), 1,280 × 800 headless Chromium, English agent prompts synthesized with Samantha at 210 words per minute (35.8–49.2 seconds), seed `live-01`, all five levels or ten rounds for Cups, and real-time loopback to two H100s. The benchmark clock continued during inference. Unmodified game exports determined the points. The runner verified every score against the original rounds.

All 13 passive controls finished, averaging 6.85. The first ten ran on the Linux worker. After the workspace interruption, the three unscored controls (Desk, Mask and Robot) ran locally in isolated headless Chromium with the same version, tasks and settings. Browser timing can vary by host. No completed result was replaced.

[Runner and checks](../../evals/arena/README.md) · [Attempts](operator.json) · [Passive controls](idle.json) · [Pairings, round scores and gaps](arena.json) · [Window audit](../../evals/arena/limits.py)

# Do game effects interrupt ongoing work?

The first six completed Arena games spent 1,206.3 out of 1,288.5 seconds between cancellation and a new decode or the end of the game. The two visual games lost almost their entire gameplay windows. These observations motivated a separate diagnostic on 1 January 2027.

Only A1 Cups and A2 Penguin are included. Both rely on vision and have synthesized sound effects. Neither needs spoken changes during gameplay. With the same pinned model on two H100s, replay both conditions on fresh sessions in this order.

1. Cups with prompt and silent page audio.
2. Penguin with prompt and page audio.
3. Cups with prompt and page audio.
4. Penguin with prompt and silent page audio.

The browser always plays and counts its sound. Only its mix into Drive changes. The model still receives the identical spoken instructions in both arms. PCM packets and images continue throughout each full game. Allow the same single Start fallback after the grace period, and record its use. Measure game score, cancellation count, time from cancel until the next decode or end, and posted inputs during play. Audit each full export. Never substitute a replay for an original benchmark attempt.

A reduction of at least 50 percentage points in the share of time after cancellation on both tasks would motivate separate treatment of microphone and app audio. Lower idle time with unchanged scores would indicate additional perception or control problems. One trial per condition cannot separate sound from every source of run variation. If the budget cannot cover the complete comparison, report what ran without drawing a directional conclusion from one condition.

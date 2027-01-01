# Do the existing speech detectors generalize?

**Additional diagnostic, 1 January 2027.** The first 467 shuffled ScreenSpot-Pro recordings had 162 missing turns. All 162 started. In 54 cases passing the known audio span recovered a correct click. The 256 paired resolution cases at the end of the shuffled order had not been inspected at this point. The current head was fitted to a small set of synthetic English requests. We want to see whether it is responsible for a large fraction of missed ends on unfamiliar instructions.

## Measurement

Reuse the hearing pass in the planned [resolution experiment](2027-01-01-neo-resolution-quantization.md). Copy the four-class output layer before installing the Glint checkpoint. Read both four-class predictions on the same frozen hearing states. Test the original two-class end detector separately, after each detector's speech start. Use the higher logit in each case with no fitted threshold. Measure the effect on turn boundaries only. No detector under test can send an action or affect what the decoder sees. Keep only the predicted categories, timing and anonymous fixture IDs. Do not retain acoustic features.

Count a coverage success when the first end after the first opening can see the final audio sample within the existing lookahead, and is reached by the end of the recording plus its trailing padding. Count a timely success when that boundary also occurs within 480 ms of the end. Include late, premature, unclosed and unopened commands in the denominator. Record the lower bound on delay to the last required sample. Packed audio may behave differently under streaming. Use the hybrid worker for the primary analysis. The second worker supplies a consistency check on independently computed acoustic representations.

## Decision

A difference of five percentage points in timely completion, without a higher premature rate, merits a separate streaming evaluation. Any conclusion about background speech, false activations, genuine pauses, or interruption requires separate data. The clips each contain a single command and silence. A readout can do well by coincidence on a fixed type of recording. No training or production changes follow automatically. No additional GPU session is needed.

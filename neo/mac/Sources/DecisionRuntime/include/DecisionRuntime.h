#pragma once
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct DecisionEngine DecisionEngine;
DecisionEngine *decisionCreate(const char *timing, const char *encoder, const char *intent, const char *ending);
void decisionDestroy(DecisionEngine *engine);
// Each call consumes precisely one normalized mono packet and a per-session state.
int decisionPacket(DecisionEngine *engine, const float pcm[640], float state[48], float scores[3]);
// One Moonshine feature frame has 288 floats. The caller owns all buffers.
int decisionEncode(DecisionEngine *engine, const float *pcm, size_t count, float *features, size_t frames);
int decisionIntent(DecisionEngine *engine, const float *features, size_t frames, float scores[6]);
int decisionEnding(DecisionEngine *engine, const float *features, size_t frames, float scores[3]);

#ifdef __cplusplus
}
#endif

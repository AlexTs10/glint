#pragma once
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct DecisionEngine DecisionEngine;
DecisionEngine *decisionCreate(const char *timing, const char *encoder, const char *intent);
void decisionDestroy(DecisionEngine *engine);
// Each call consumes precisely one normalized mono packet and a per-session state.
int decisionPacket(DecisionEngine *engine, const float pcm[640], float state[48], float scores[3]);
int decisionIntent(DecisionEngine *engine, const float *pcm, size_t count, float scores[6]);

#ifdef __cplusplus
}
#endif

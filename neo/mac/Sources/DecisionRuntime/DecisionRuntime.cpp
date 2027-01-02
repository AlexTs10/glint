#include "DecisionRuntime.h"
#include <onnxruntime_cxx_api.h>
#include <algorithm>
#include <cmath>

struct DecisionEngine {
    Ort::Env env{ORT_LOGGING_LEVEL_ERROR, "glint"};
    Ort::SessionOptions options;
    Ort::MemoryInfo cpu = Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault);
    Ort::Session timing{nullptr}, encoder{nullptr}, intent{nullptr}, ending{nullptr};

    DecisionEngine(const char* clock, const char* audio, const char* head, const char* correction) {
        options.SetIntraOpNumThreads(1).SetInterOpNumThreads(1);
        options.AddConfigEntry("session.intra_op.allow_spinning", "0");
        timing = Ort::Session(env, clock, options);
        intent = Ort::Session(env, head, options);
        ending = Ort::Session(env, correction, options);
        // Only parallelize the encoder. The per-packet clock must stay cheap.
        options.SetIntraOpNumThreads(4);
        encoder = Ort::Session(env, audio, options);
    }

    Ort::Value tensor(const float *data, size_t size, std::initializer_list<int64_t> shape) {
        // ORT does not write to model inputs. The caller owns the buffers through Run.
        return Ort::Value::CreateTensor<float>(cpu, const_cast<float*>(data), size, shape.begin(), shape.size());
    }
};

static bool readFloats(const Ort::Value &value, float *to, size_t count) {
    auto info = value.GetTensorTypeAndShapeInfo();
    if (info.GetElementType() != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT || info.GetElementCount() != count) return false;
    const auto *from = value.GetTensorData<float>();
    if (!std::all_of(from, from + count, [](float v){return std::isfinite(v);})) return false;
    std::copy_n(from, count, to);
    return true;
}

DecisionEngine *decisionCreate(const char *timing, const char *encoder, const char *intent, const char *ending) {
    try { return new DecisionEngine(timing, encoder, intent, ending); } catch (...) { return nullptr; }
}

void decisionDestroy(DecisionEngine *engine) { delete engine; }

int decisionPacket(DecisionEngine *e, const float *pcm, float *state, float *scores) {
    try {
        Ort::Value inputs[] = {e->tensor(pcm, 640, {1,1,640}), e->tensor(state, 48, {1,1,48})};
        const char *in[] = {"pcm","state"}, *out[] = {"scores","next_state"};
        auto result = e->timing.Run(Ort::RunOptions{nullptr}, in, inputs, 2, out, 2);
        return readFloats(result[0], scores, 3) && readFloats(result[1], state, 48);
    } catch (...) { return 0; }
}

int decisionEncode(DecisionEngine *e, const float *pcm, size_t count, float *features, size_t frames) {
    try {
        auto audio = e->tensor(pcm, count, {1, static_cast<int64_t>(count)});
        const char *input[] = {"input_values"}, *encoded[] = {"last_hidden_state"};
        auto states = e->encoder.Run(Ort::RunOptions{nullptr}, input, &audio, 1, encoded, 1);
        auto dims = states[0].GetTensorTypeAndShapeInfo().GetShape();
        if (dims.size() != 3 || dims[0] != 1 || dims[1] != static_cast<int64_t>(frames) || dims[2] != 288)
            return 0;
        return readFloats(states[0], features, frames * 288);
    } catch (...) { return 0; }
}

static int classify(DecisionEngine *e, Ort::Session &head, const float *features, size_t frames,
                    float *scores, size_t count) {
    try {
        auto states = e->tensor(features, frames * 288, {1, static_cast<int64_t>(frames), 288});
        const char *input[] = {"features"}, *output[] = {"probabilities"};
        auto result = head.Run(Ort::RunOptions{nullptr}, input, &states, 1, output, 1);
        return readFloats(result[0], scores, count);
    } catch (...) { return 0; }
}

int decisionIntent(DecisionEngine *e, const float *features, size_t frames, float *scores) {
    return classify(e, e->intent, features, frames, scores, 6);
}

int decisionEnding(DecisionEngine *e, const float *features, size_t frames, float *scores) {
    return classify(e, e->ending, features, frames, scores, 3);
}

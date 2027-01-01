# Glint local English speech decisions

The timing network and intent classifier are trained by the scripts in `neo/evals/decision`. Audio from the user's desktop is never used for training. No training recordings are distributed with these models.

Training sources include our synthetic English prompts and a subset of the training speakers from Pete Warden and contributors, [Speech Commands v0.02](https://www.tensorflow.org/datasets/catalog/speech_commands), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Processing includes clipping, gain and noise augmentation, new task labels and learned acoustic representations. The original paper is [Speech Commands, a dataset for limited-vocabulary speech recognition](https://arxiv.org/abs/1804.03209).

The experimental build downloads the [Moonshine Tiny English encoder](https://huggingface.co/moonshine-ai/moonshine-tiny) in [int8 ONNX format](https://huggingface.co/onnx-community/moonshine-tiny-ONNX/tree/a6da1241cd305dcd64eab1edbd615f2bb9aabb95/onnx) and [Microsoft ONNX Runtime 1.24.4](https://github.com/microsoft/onnxruntime/releases/tag/v1.24.4). The signed bundle includes the Moonshine license and the runtime license and third-party notices alongside the models.

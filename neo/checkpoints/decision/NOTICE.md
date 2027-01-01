# Glint local English speech decisions

The timing network and intent classifier are trained by the scripts in `neo/evals/decision`. Audio from the user's desktop is never used for training. No training recordings are distributed with these models.

Training sources include our synthetic English prompts and a subset of the training speakers from Pete Warden and contributors, [Speech Commands v0.02](https://www.tensorflow.org/datasets/catalog/speech_commands), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Processing includes clipping, gain and noise augmentation, new task labels and learned acoustic representations. The original paper is [Speech Commands, a dataset for limited-vocabulary speech recognition](https://arxiv.org/abs/1804.03209).

The timing model also uses cropped and mixed sounds from David Snyder, Guoguo Chen and Daniel Povey, [MUSAN](https://openslr.org/17/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [selected FreeSound files](https://huggingface.co/datasets/FluidInference/musan/blob/3edcfdf89b56dbe6a395ff29f9c29489e03d1321/noise/free-sound/LICENSE) were marked public domain by the curators. No audio files are included.

The experimental build downloads the [Moonshine Tiny English encoder](https://huggingface.co/moonshine-ai/moonshine-tiny) in [int8 ONNX format](https://huggingface.co/onnx-community/moonshine-tiny-ONNX/tree/a6da1241cd305dcd64eab1edbd615f2bb9aabb95/onnx) and [Microsoft ONNX Runtime 1.24.4](https://github.com/microsoft/onnxruntime/releases/tag/v1.24.4). The signed bundle includes the Moonshine license and the runtime license and third-party notices alongside the models.

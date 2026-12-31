# Try Skydive-Neo on a Mac

This experiment runs [Neo OSS](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a) on a private Modal Server. It uses the original Swift client and leaves Glint's runtime unchanged.

## Run a session

If you installed the Finder launcher below, double-click **Start Neo.command**. It starts the private bridge and then opens Neo. Launching the app alone leaves it without a server. Quit any other app holding Option-Space.

From the Glint checkout, you can also run either command with the same Modal profile and environment you used for deployment.

```sh
cd neo
uv run --python 3.12 connect.py --check
uv run --python 3.12 connect.py
```

The check uses the native client with generated screen images and synthesized speech. The second command opens the menu-bar app after the server warms up. **The app can send your screen at connection time, including in Dry-Run.** Switch to a test desktop first. Allow Screen Recording and Microphone when prompted. Accessibility is needed for driving the Mac and global shortcuts.

- Start in **Dry-Run** to inspect actions. Select **Drive** for real input.
- Hold **⌥ Space** to speak or turn on the microphone for continuous listening. **⌥ ⌘ K** opens the command panel. Press **Esc twice** to stop a task.
- Right-click the menu-bar icon and choose **退出 SkydiveNeo** to quit. Control-C in Terminal disconnects the bridge and leaves the app open. The launcher keeps the GPUs warm for up to 30 minutes once connected. The server scales to zero after roughly two minutes without traffic. Cold starts, idle time and warmup are billable.

The local bridge listens on 127.0.0.1:18710. It accepts the native client's binary screen, audio and action requests, uses a pool of HTTPS connections, and deletes its temporary Modal proxy token on exit. If forcibly killed, check Modal's proxy token list for a leftover token. The model weights and compiled extension persist in separate Volumes.

## What differs from upstream

The Mac client, checkpoints and Neo protocol are unchanged. During the image build, the server replaces one slow Qwen4 vision operation in the pinned Transformers package. Each input patch has exactly the dimensions of one convolution kernel. A linear projection using the same flattened weights and bias computes the same dot products, with small differences in BF16 rounding. The build fails if it cannot identify that projection.

The first launch runs Neo's package, GPU and checkpoint checks and compiles CUDA kernels. A successful warmup saves the Triton and CUDA compiler caches for later launches. Cold starts still load the model and capture CUDA graphs. Use a new kernel Volume when changing the toolchain.

## Deploy once

Install the Modal CLI (tested with 1.5.1) and sign in to a workspace that can run two H100s. Run from this directory.

```sh
export MODAL_ENVIRONMENT=main
export MODAL_IMAGE_BUILDER_VERSION=2025.06
modal run weights.py::cache
modal deploy server.py::app
```

The first command downloads and verifies only the pinned [OSS files](https://huggingface.co/Skywalker0410/Skydive-Neo/tree/0e0263f01c6c7659a3cb57891f8c138224345acc/oss) on CPU. The second builds the CUDA environment, with one on-demand TP2 container in Europe. Keep the endpoint authenticated. Use `modal app logs glint-neo` for startup diagnostics and `modal app stop glint-neo` to remove the deployment. Stopping the app keeps its Volumes.

## Install the Mac app once

Use Swift 6, Python 3.12, uv and the [upstream client build instructions](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/docs/DESKTOP.md). Use only the `desktop/` assets from the pinned model revision above. The Hugging Face snapshot omits the optional offline manifest. Verify the download with the HF CLI. After building, copy both signed artifacts from the upstream checkout into a new folder.

```sh
mkdir -p "$HOME/Applications/Skydive Neo"
cp -R desktop/macos/build/{SkydiveNeo.app,skydiveneo-cli} "$HOME/Applications/Skydive Neo/"
"$HOME/Applications/Skydive Neo/skydiveneo-cli" test-vad
```

For a double-click launcher, run the following from Glint's `neo/` folder with the deployment's profile selected. This saves the profile name locally. The launcher uses the `main` environment.

```sh
dest="$HOME/Applications/Skydive Neo"
cp connect.py "Start Neo.command" "$dest/"
modal profile current > "$dest/modal-profile"
```

The original UI uses Chinese labels. Choose English (en) for English instructions. The benchmark uses its own built-in Mandarin sample. For the low-latency English test, we used non-thinking mode, 1280-pixel long edge, and the same audio sizes as Neo's CLI benchmark. The following optional first-run profile only applies if no settings exist yet. Run it before opening the app.

```sh
domain=ai.skydiveneo.desktop
if ! defaults read "$domain" "$domain.profile" >/dev/null 2>&1; then
    settings='{"language":"en","executionMode":"Dry-Run","thinkingMode":"non-thinking","thinkingBudget":0,"enableReplyTool":true,"resolutionMode":"1280","preStreamFirstBytes":16000,"preStreamStepBytes":23040}'
    defaults write "$domain" "$domain.profile" -data "$(printf %s "$settings" | xxd -p | tr -d '\n')"
fi
```

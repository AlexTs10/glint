# Try Skydive-Neo on a Mac

This experiment runs [Neo OSS](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a) on a private Modal Server. It uses the upstream Swift client with an English interface and leaves Glint's runtime unchanged. Skydive-Neo is an independent open-source project. OpenAI's Skydive app inside ChatGPT is separate and isn't required.

## Run a session

On the first launch, open **SkydiveNeo.app** by itself to set up permissions without reserving GPUs. The command bar will say **Server offline** until the launcher starts. Click **Allow Screen** and enable **SkydiveNeo** in System Settings → Privacy & Security → Screen & System Audio Recording. Choose **Quit & Reopen** if prompted. Click **Allow Accessibility** for desktop control and shortcuts. The mic button requests microphone access separately.

To run the model, double-click **Start Neo.command**. It starts the private bridge and opens Neo. Quit any other app holding Option-Space.

From the Glint checkout, you can also run either command with the same Modal profile and environment you used for deployment.

```sh
cd neo
uv run --python 3.12 connect.py --check
uv run --python 3.12 connect.py
```

The check uses the native client with generated screen images and synthesized speech. The second command opens the menu-bar app after the server warms up. **The app can send your screen at connection time, including in Dry-Run.** Switch to a test desktop first. Allow Screen Recording and Microphone when prompted. Accessibility is needed for driving the Mac and global shortcuts.

- Start in **Dry-Run** to inspect actions. Select **Drive** for real input.
- Hold **⌥ Space** to speak or turn on the microphone for continuous listening. **⌥ ⌘ K** opens the command panel. Press **Esc twice** to stop a task.
- Right-click the menu-bar icon and choose **Quit SkydiveNeo** to quit. Control-C in Terminal disconnects the bridge and leaves the app open. The launcher keeps the GPUs warm for up to 30 minutes once connected. The server scales to zero after roughly two minutes without traffic. Cold starts, idle time and warmup are billable.

The microphone starts muted on every launch. The launcher waits three seconds on quit to reconnect if macOS reopens the app after a permission change. If the relaunch takes longer, reopen **Start Neo.command**.

The local bridge listens on 127.0.0.1:18710. It accepts the native client's binary screen, audio and action requests, uses a pool of HTTPS connections, and deletes its temporary Modal proxy token on exit. If forcibly killed, check Modal's proxy token list for a leftover token. The model weights and compiled extension persist in separate Volumes.

## What differs from upstream

The [Mac patch](macos-en.patch) translates the command bar, settings, menus, history and status messages. New profiles default to English speech. Existing profiles keep their saved language. Neo checks Screen Recording access silently and only asks for it on a click. When a screen image is unavailable, Neo skips the action instead of sending a blank frame. The checkpoint and Neo protocol are unchanged.

During the image build, the server replaces one slow Qwen4 vision operation in the pinned Transformers package. Each input patch has exactly the dimensions of one convolution kernel. A linear projection using the same flattened weights and bias computes the same dot products, with small differences in BF16 rounding. The build fails if it cannot identify that projection.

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

Use Swift 6, Python 3.12, uv and the [upstream client build instructions](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/docs/DESKTOP.md) to prepare the native libraries and the `desktop/` assets from the pinned model revision above. The Hugging Face snapshot omits the optional offline manifest. Verify the download with the HF CLI.

Use an Apple Development identity to keep [the app's signing requirement](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements) stable across builds. The [build script](build-mac.sh) uses Glint's local `glint.signingIdentity` setting and checks that the installed app and its replacement match. A previous ad hoc build needs a one-time migration. If macOS still shows access for the old copy, remove only the old SkydiveNeo entry from the affected privacy pane and add the signed copy in `~/Applications/Skydive Neo/`.

Quit Neo and run the following from the Glint checkout. Use a clean Skydive-Neo checkout at `aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a`. The script applies the patch, runs the native tests, builds, signs and installs the app and CLI. The example assumes the source directories and the downloaded `Model/desktop/` assets share a parent folder.

```sh
# Skip the first two commands if Glint already has a signing identity.
security find-identity -v -p codesigning
git config --local glint.signingIdentity YOUR_CERTIFICATE_HASH
neo/build-mac.sh ../skydive-neo-upstream ../Model
```

For a double-click launcher, run the following from Glint's `neo/` folder with the deployment's profile selected. This saves the profile name locally. The launcher uses the `main` environment.

```sh
dest="$HOME/Applications/Skydive Neo"
cp connect.py "Start Neo.command" "$dest/"
modal profile current > "$dest/modal-profile"
```

Check **Settings → Voice → Speech language** for **English (en)**. This controls speech independently of the English interface. The CLI benchmark uses its own built-in Mandarin sample. For the low-latency English test, we used non-thinking mode, a 1280-pixel long edge and the same audio sizes as Neo's CLI benchmark. The following optional first-run profile only applies if no settings exist yet. Run it before opening the app.

```sh
domain=ai.skydiveneo.desktop
if ! defaults read "$domain" "$domain.profile" >/dev/null 2>&1; then
    settings='{"language":"en","executionMode":"Dry-Run","thinkingMode":"non-thinking","thinkingBudget":0,"enableReplyTool":true,"resolutionMode":"1280","preStreamFirstBytes":16000,"preStreamStepBytes":23040}'
    defaults write "$domain" "$domain.profile" -data "$(printf %s "$settings" | xxd -p | tr -d '\n')"
fi
```

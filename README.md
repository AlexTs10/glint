# Glint

A native macOS assistant for asking about controls, pointing at them, and carrying out short tasks. Press **⌥ Space**, speak or type a request, and follow the result on your desktop.

Apple Speech transcribes on the Mac. [Jev-Style 0.8B](https://huggingface.co/chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX) can suggest a control while you speak and handle simple pointing requests locally. Codex plans actions and handles uncertain requests through your ChatGPT sign-in. [Blood](https://github.com/anomalyco/blood) checks each plan and resolves targets against the current window. AppKit displays the bar, highlights and approval prompts.

## Try it

Use an Apple Silicon Mac with macOS 15.2 or newer, the Xcode command line tools, and [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23). The package pins the compiler version. For local suggestions, install [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer.

```sh
git clone https://github.com/AlexTs10/glint.git
cd glint
export PATH="$HOME/.blood/bin:$PATH"
python3 decision/install.py
./build-app.sh
open -g ./Glint.app
```

For frequent rebuilds, [configure signing](#keep-accessibility-access-across-rebuilds) before running the build script. Without a configured identity, the script produces an ad hoc build for quick testing.

The installer verifies the pinned 8-bit model files (about 800 MB) and creates a Python 3.12 environment under `~/Library/Application Support/Glint/jev-v3`. Run it once per Mac. Skip it for Codex-only use. The app builds without the weights and never downloads them on launch.

For a local test, open a window with a labelled Share button and allow Glint Accessibility access. Press **⌥ Space**, select **… → Guide**, press **⌘D** and say “Click Share.” Glint can suggest Share while you speak. Guide only points. If Glint needs Codex, you can choose **Keep Local** to decline.

For a voice test without desktop access, choose **… → Preview**, press **⌘D**, and say “Which button should I use to locate a word? Point to Find.” Choose **Use Codex** when prompted. The bar should preview a find step. Switch back to **Background** to work in a real window.

Type **demo** or choose **Try Share Demo** in the wing menu. The assistant finds Share, presses it, scans again, and presses Copy Link in a sample document. This exercise runs without a key or desktop permissions. The sample simulates the copy and leaves the clipboard unchanged.

## Give Glint a task

Open the bar from the app you want to use. Glint targets that app and binds the task to one window. Each step reads the controls again. No screen sharing setup is required for ordinary commands. For a first live test, choose a disposable document with visible, labelled controls.

| Request | Expected result |
| --- | --- |
| Where is the Share button? | An animated marker and outline point to the matching control. |
| Find the Share button and copy the link | Glint looks for Share, then Copy Link. Both controls must be available in the same window. |
| Click Show notes then click Hide notes | Two exact button presses, each reviewed separately. |
| Type Hello world | Insert text at the active caret. Select an editable field with no text selected first. |
| Help | Show examples. |

**Voice.** Click the microphone or press ⌘D in the bar. The transcript updates as you speak and submits after a final recognition result or 700 ms without a new transcript. Tap the microphone again before submission to edit the draft. The microphone stops after each request. Glint requires on-device recognition for your current language. If unavailable, type instead. No audio goes to Codex.

**Interrupt.** Edit the current request or start dictating a replacement to cancel the worker. Use the orange Stop button or ⌥ Space to stop the task. Escape dismisses the active bar. Double Escape outside the bar also ends sharing when macOS permits global key monitoring. Already delivered actions cannot be undone by stopping. Use Stop on the preview to end window sharing independently.

**Review.** Each real click and insertion needs explicit approval within 12 seconds. Check the target app, action and text. A stale target, ambiguous label or failed action stops the remaining steps.

**Minimize.** Click the wing or switch away from the bar. The compact control remains available for the next request. You can drag the bar by its background. If ⌥ Space is taken, Glint tries ⌃⌥ Space. The wing menu lists the registered shortcut and **Quit Glint**.

## How actions work

Choose a mode from the ellipsis or wing menu. Background is the default at launch.

| Mode | Behavior |
| --- | --- |
| Background | Uses macOS Accessibility actions in the target application and leaves your pointer alone. Some apps require foreground focus. |
| Drive | Requires the target app in front. Moves the pointer to an approved control and activates it through Accessibility. Moving the pointer during travel interrupts the action. |
| Guide | Points to controls without pressing buttons or entering text. You perform each action yourself. |
| Preview | Shows the intended steps without executing them. Preview uses the request alone and needs no desktop permissions. |

The assistant is experimental. It operates on accessible controls, not arbitrary pixel coordinates. It cannot navigate across apps, handle every custom canvas or follow a menu that opens in a separate window. It does not continuously stream desktop video or microphone audio to a model. A successful Accessibility request does not verify the entire app state. After a Copy Link press it checks for a clipboard change without reading the contents.

## Local suggestions

With **… → Local suggestions** enabled, Glint warms Jev in a separate offline MLX process. The menu shows when the model is ready or unavailable. Turning the option off stops the process.

During dictation, Glint reads one set of Accessibility labels and sends the latest transcript, app name and labels to Jev after a 110 ms pause. A **Possible target** hint never executes anything. On submission Glint reads the window again and reuses a prediction only when the text, app name and ordered labels match. Edited or cancelled requests discard pending results.

Jev can return a single highlight when it confidently identifies a pointing request, or a button in Guide mode. It cannot click or type. Glint waits up to 250 ms after receiving the fresh labels. Missing, duplicate or overly long labels, more than 24 controls, uncertain decisions and timeouts fall back to Codex. Preview always uses Codex. If Codex is off, Glint tells you when a task needs it.

## Codex planning

Install the [Codex CLI](https://developers.openai.com/codex/cli/) and run `codex login` with ChatGPT. Glint checks Homebrew, `~/.local/bin`, and the Codex app bundle for the executable. Tested with Codex 0.180.0. The installed version must support isolated threads. The local [Codex app-server](https://developers.openai.com/codex/app-server/) manages its own sign-in. Glint rejects API-key sessions and never reads the old Glint Keychain item. If upgrading from 0.3, you can remove the unused `dev.glint.commandbar.openai` item in Keychain Access.

Choose **… → Use Codex** or accept the first planning prompt. Your ChatGPT plan limits apply. Glint starts the connection while you speak or type. Only a submitted request can start a model turn. Local highlights and Glint’s own help, demo, watch and stop commands skip that turn. Each turn uses a fresh, isolated GPT-6 Luna thread at low reasoning effort, without tools. Glint sends the submitted text, app name and up to 150 accessible control labels. A local target suggestion may be included as a hint. Labels may contain private information. Avoid including secrets in requests. Preview omits the app and controls.

Blood checks the returned steps before execution. Only find, click and type are accepted. Questions starting with “which”, “what”, “where”, “how”, “show me” or “point to” can only produce find steps. Editing or stopping drops the pending plan. Glint logs plan latency and Codex wait time without logging request text.

To pin a specific window, use **Watch Specific Window…** or type `watch`. Select a window with the [macOS picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker). The floating preview shows up to 15 FPS. **Include Watched Window in Codex Requests** opts in to a single current JPEG per non-preview Codex request when a frame is available. This setting resets when sharing ends. Glint does not save captured frames to disk. Type `stop` or choose **Stop Watching** to end capture.

## Keep Accessibility access across rebuilds

macOS can treat each ad hoc build as a different app. To keep the same identity, choose an Apple Development certificate from `security find-identity -v -p codesigning`. Quit Glint and run these commands from the checkout, replacing the placeholder with the certificate hash.

```sh
git config --local glint.signingIdentity YOUR_CERTIFICATE_HASH
git config --local glint.install true
./build-app.sh
open -g "$HOME/Applications/Glint.app"
```

These settings stay in the local checkout. The install option puts the app in your Applications folder instead of the checkout. Future builds verify the new app against the installed app’s signing requirement before replacing it. If the certificate is unavailable, the build fails.

When switching from an ad hoc build, open **System Settings → Privacy & Security → Accessibility**. If an old Glint entry remains, select it and click **−**. Click **+**, choose the newly signed Glint and enable it. **Show Glint in Finder** in the wing menu identifies the running copy. Return to the target app and press **⌥ Space**. When you open settings through Glint, it keeps your draft and checks access again when you return. Press Return to submit it.

Microphone and speech permissions are requested when you first use dictation.

## Development

```sh
./smoke.sh
./tests/panel.sh
blood bench --samples 15
```

Quit Glint before the panel test to release its shortcut. Tests use synthetic frames, model responses and transcripts, plus a native sample document. They exercise planning, target checks, interruption, review and preview behavior without sending requests to a provider. Run `GLINT_TEST_JEV=1 ./tests/panel.sh` after installing the model to test corrected transcripts, prediction reuse and local highlighting with the real MLX helper. Run `GLINT_TEST_CODEX=1 ./tests/panel.sh` to also send a synthetic preview request through your actual Codex session and measure the time from the last simulated transcript update. This uses your ChatGPT allowance. Live microphone input and another application's accessibility behavior require separate testing.

```sh
./glint --demo 'click Show notes' 'point to Hide notes' 'click Hide notes'
./glint --live 'find Share'   # switch to the target window within three seconds
```

| File | Responsibility |
| --- | --- |
| [main.blood](main.blood) | Worker, command line, fresh observations and dispatch |
| [plan.blood](plan.blood) | Plan validation, guidance restrictions and sample steps |
| [target.blood](target.blood) | Label matching and mode restrictions |
| [bar.m](bar.m) | Floating assistant, shortcut, progress and review |
| [mac.m](mac.m) | AppKit sample, accessibility tree, pointer and actions |
| [decision.m](decision.m) | Local prediction, cancellation and confidence checks |
| [decision/decide.py](decision/decide.py) | Offline Jev target and intent inference |
| [planner.m](planner.m) | Isolated Codex session, structured plans and cancellation |
| [voice.m](voice.m) | Microphone, transcription and speech endpoint detection |
| [watch.m](watch.m) | Window picker, frame delivery and preview lifecycle |

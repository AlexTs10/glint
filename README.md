# Glint

A native macOS computer-use agent that answers questions, asks for clarification and carries out short tasks. Press **⌥ Space** to start listening immediately, or choose **Show Glint** from the wing menu to type.

Apple Speech transcribes on the Mac. [Jev-Style 0.8B](https://huggingface.co/chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX) can suggest a control while you speak and handle simple pointing requests locally. Codex handles conversation and chooses the next action through your ChatGPT sign-in. [Blood](https://github.com/anomalyco/blood) checks each plan and resolves targets against the current window. AppKit displays the bar, highlights and progress.

For continuous audio, screen input and model-directed desktop control, see [Neo Drive](neo/README.md). It uses a separate Mac app and a private Modal deployment. The [evaluation report](neo/results/evaluation/README.md) shows where it succeeds and where it misinterprets stops and warnings.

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

For a voice test, press **⌥ Space** and say “Hey there.” Allow microphone and speech recognition access if prompted. Choose **Use Codex** when asked. Glint can reply even without desktop access.

To try pointing, bring a window with a labelled Share button to the front, allow Glint Accessibility access, press **⌥ Space** and say “Where is Share?” Glint can highlight the control without clicking it.

Type **demo** or choose **Try Share Demo** in the wing menu. The assistant finds Share, presses it, scans again, and presses Copy Link in a sample document. This exercise runs without a key or desktop permissions. The sample simulates the copy and leaves the clipboard unchanged.

## Give Glint a task

Glint checks the foreground app at the start of each request unless you have pinned a window. After each action it observes the window again before deciding what to do next. On the first Codex request with a target window, macOS may ask for Screen Recording access. For a first live test, choose a disposable document with visible, labelled controls.

| Request | Expected result |
| --- | --- |
| Hey there | A conversational reply. No desktop action. |
| Chrome | Bring Google Chrome to the front if installed. |
| Go to Gmail | Send https://mail.google.com/ directly to the browser in one action. |
| Open TextEdit | Open TextEdit and use its foreground window. |
| Scroll down | Scroll at the center of the target window. |
| Where is the Share button? | An animated marker and outline point to the matching control. |
| Find the Share button and copy the link | Glint looks for Share, then Copy Link. Both controls must be available in the same window. |
| Click Show notes then click Hide notes | Press both buttons, checking the window after each step. |
| Type Hello world | Insert text at the active caret. Select an editable field with no text selected first. |
| Help | Show examples. |

**Voice.** Press **⌥ Space** from any app to start listening, even when the bar is open or minimized. Glint keeps listening for follow-ups after each request. Press **⌥ Space** again to stop listening and cancel any running task. The microphone button and **⌘D** toggle listening in the bar. A filled microphone means Glint is listening.

Apple Speech submits each phrase on a final result or after 700 ms without a transcript update. Press Return to submit sooner and keep listening. New speech interrupts the current task. Pauses can split a sentence and nearby voices can be picked up.

**Language.** Glint requires on-device recognition for your current language. If unavailable, type instead. No audio goes to Codex.

**Interrupt.** Edit the current request or start dictating a replacement to cancel the worker. Use the orange Stop button or ⌥ Space to stop the task. Escape dismisses the active bar. Double Escape outside the bar also ends sharing when macOS permits global key monitoring. Already delivered actions cannot be undone by stopping. Use Stop on the preview to end window sharing independently.

**Automatic actions.** Once you submit a request, Glint can open apps, type, click and send shortcuts without asking for confirmation. While listening, it can also act on nearby speech. Press **⌥ Space** to stop. If a label is missing or a field refuses input before anything is written, Glint checks the window again and gives Codex the reason. Protected fields, stale windows and uncertain writes stop the task.

**Minimize.** Click the wing or switch away from the bar. The compact control remains available for the next request. You can drag the bar by its background. If ⌥ Space is taken, Glint tries ⌃⌥ Space. The wing menu lists the registered shortcut and **Quit Glint**.

## How actions work

Glint always uses **Drive**. Clicks, typing and keyboard shortcuts require a verified foreground window. Ask where a control is to get a highlight, or ask Glint to click it directly. No mode selection is needed.

Drive supports key presses such as Return, Tab and arrow keys, a limited set of shortcuts such as ⌘F, ⌘S and ⌘Z, and scrolling in four directions. See the [shortcut list](controls.h). With no pinned window, you can ask Glint to open an app even when there is no focused window. Glint accepts an exact, unique name from the standard Applications and Utilities folders or Finder. It opens the app and verifies its foreground window before any further input. If the current window is too complex to scan, Glint can still answer questions and switch apps without control labels. App launches cannot specify arbitrary paths.

**Web navigation.** For a simple request like “Go to Gmail”, Luna can choose `open_url`. Glint hands the HTTP or HTTPS address to macOS and finishes without another model turn. This confirms delivery to the browser. The page may still be loading. Glint prefers the foreground Chrome, Safari, Edge, Brave or Firefox. Otherwise it uses the default browser. The browser can open a new tab. Glint rejects URLs with embedded credentials and blocks repeat opens of the same address within a task.

For a request with more work on the page, `open_url_continue` verifies the foreground browser window and resumes observation. Pinned windows disallow direct opens. To reuse a particular tab, focus it and say “in this tab” so Luna can use the address bar.

After Glint sends ⌘L, the next typing action may replace a fully selected address in a supported browser’s native toolbar. Glint checks focus, selection and the old address locally before writing, then reads back the new address. The focus metadata omits the field value. Visible text can still appear in a window image. Selected text in forms and documents stays protected.

### Screen sharing

**Include Window Image with Codex** is on by default. Each ordinary Codex turn attempts to attach one JPEG of the focused target window, up to 1440 pixels on the long edge. Glint skips the image if the window match is ambiguous, focus is protected, capture takes longer than 750 ms or permission is missing. To grant access, enable Glint in **System Settings → Privacy & Security → Screen & System Audio Recording**. Turn off the image option in the Glint menu to keep sending only text and control data. This preference persists across launches.

Open **… → Last Codex Request…** to see the last turn accepted by the Codex app server. The preview shows the attached JPEG or explains why it was omitted. The selectable JSON shows the exact `controls` list, including duplicate labels. Glint collects buttons, links, checkboxes, radio buttons, pop-ups and menu items. It skips text fields and text areas. If the scan exceeds 1,200 nodes or two seconds, `controlsUnavailable` is true and the list is empty. Glint keeps this view in memory until the next turn replaces it or the conversation resets.

For a custom canvas, select **Watch Specific Window…** and choose the window with the macOS picker. The app samples that one window locally at up to 15 FPS. It compares a 96 × 64 color grid between frames. The first planning turn of each request can send a JPEG. Later turns wait up to 320 ms for a changed frame to settle and skip unchanged images. Video and audio are never streamed to Codex. The preview stays local when image sharing is off.

Coordinate-based moves, clicks, double-clicks and drags require a pinned window and a current shared image. The worker checks the window geometry and hit targets. Glint rejects coordinate actions if the image revision changed before execution. Small changes can escape the sampled grid. Window changes, overlapping apps, secure text fields and custom controls can prevent actions. Use **Stop** on the preview or type `stop` to stop watching that window.

## Conversation and execution

A live turn can answer, ask a clarifying question, propose one action, or report completion. The Blood worker validates actions and resolves each target. After input it reads the new controls and returns the result to Codex. Glint stops after eight action attempts. It rejects duplicate writes and allows one retry of a blocked write after a focus change. A blocked write also prevents Return until typing succeeds. A successful input event alone cannot establish that a task succeeded. For Copy Link, Glint also checks for a clipboard change without reading the contents.

The Codex conversation stays warm for the same target. After 60 seconds idle the connection expires. Glint keeps up to six recent Codex exchanges in memory for follow-ups. **New Conversation**, closing the panel, or toggling image sharing clears that context. Changing target apps outside a Glint-initiated switch starts a new context on the next request.

## Local suggestions

With **… → Local suggestions** enabled, Glint warms Jev in a separate offline MLX process. The menu shows when the model is ready or unavailable. Turning the option off stops the process.

During dictation, Glint reads one set of Accessibility labels and sends the latest transcript, app name and labels to Jev after a 110 ms pause. A **Possible target** hint never executes anything. On submission Glint reads the window again and reuses a prediction only when the text, app name and ordered labels match. Edited or cancelled requests discard pending results.

Jev can return a single highlight when it confidently identifies a pointing request. It cannot click or type. Glint waits up to 250 ms after receiving the fresh labels. Missing, duplicate or overly long labels, more than 24 controls, uncertain decisions and timeouts fall back to Codex. If Codex is off, Glint tells you when a task needs it.

## Codex planning

Install the [Codex CLI](https://developers.openai.com/codex/cli/) and run `codex login` with ChatGPT. Glint checks Homebrew, `~/.local/bin`, and the Codex app bundle for the executable. Tested with Codex 0.180.0. The installed version must support isolated threads. The local [Codex app-server](https://developers.openai.com/codex/app-server/) manages its own sign-in. Glint rejects API-key sessions and never reads the old Glint Keychain item. If upgrading from 0.3, you can remove the unused `dev.glint.commandbar.openai` item in Keychain Access.

Choose **… → Use Codex** or accept the first planning prompt. Your ChatGPT plan limits apply. Glint prepares an isolated GPT-6 Luna thread with low reasoning effort and tools disabled. Preparing the connection does not send the transcript. Only submitted requests start model turns. Local highlights and Glint’s own help, demo, watch and stop commands skip that turn.

Codex can receive the submitted text, recent exchanges, app name, up to 150 accessible control labels, a local target suggestion, results of previous actions and target window images by default. Every follow-up observation can use another model turn. Labels and images can contain private information. Avoid including secrets. Glint checks that common guidance questions such as “where” and “show me” can only produce a highlight or text. Editing or stopping drops pending actions.

## Keep Accessibility access across rebuilds

macOS can treat each ad hoc build as a different app. To keep the same identity, choose an Apple Development certificate from `security find-identity -v -p codesigning`. Quit Glint and run these commands from the checkout, replacing the placeholder with the certificate hash.

```sh
git config --local glint.signingIdentity YOUR_CERTIFICATE_HASH
git config --local glint.install true
./build-app.sh
open -g "$HOME/Applications/Glint.app"
```

These settings stay in the local checkout. The install option puts the app in your Applications folder instead of the checkout. Future builds verify the new app against the installed app’s signing requirement before replacing it. If the certificate is unavailable, the build fails.

When switching from an ad hoc build, open **System Settings → Privacy & Security → Accessibility**. If an old Glint entry remains, select it and click **−**. Click **+**, choose the newly signed Glint and enable it. **Show Glint in Finder** in the wing menu identifies the running copy. Return to the target app and use **Show Glint** to review your draft. Glint rechecks access when you return from its settings shortcut. Press Return to submit it.

Microphone and speech permissions are requested when you first use dictation.

## Development

```sh
./smoke.sh
./tests/loop.sh
GLINT_TEST_HEADLESS=1 ./tests/panel.sh
./tests/panel.sh
blood bench --samples 15
```

Headless tests use a simulated URL handler. Add `GLINT_TEST_VISION=1` to send a synthetic inbox image with empty controls to Luna and verify the number it reads. Add `GLINT_TEST_CODEX=1` to the headless command to test live navigation plans without opening a browser. Tests use synthetic frames, model responses and transcripts, plus a native sample document. By default they exercise planning, target checks, interruption, automatic execution and preview behavior offline. Run `GLINT_TEST_JEV=1 ./tests/panel.sh` after installing the model to test corrected transcripts, prediction reuse and local highlighting with the real MLX helper. Run `GLINT_TEST_CODEX=1 ./tests/panel.sh` to also send synthetic greeting, typing, pointing and app-switch requests through your actual Codex session without executing the proposed actions. This uses your ChatGPT allowance. Live microphone input and another application's accessibility behavior require separate testing.

```sh
./glint --demo 'click Show notes' 'point to Hide notes' 'click Hide notes'
./glint --live 'find Share'   # switch to the target window within three seconds
```

| File | Responsibility |
| --- | --- |
| [main.blood](main.blood) | Worker, command line, fresh observations and dispatch |
| [plan.blood](plan.blood) | Plan validation, guidance restrictions and sample steps |
| [target.blood](target.blood) | Label matching and mode restrictions |
| [bar.m](bar.m) | Floating assistant, shortcut, progress and cancellation |
| [agent.m](agent.m) | Conversation context, response validation and attempt history |
| [controls.h](controls.h) | Drive keyboard, pointer, scroll, app switching and URL dispatch |
| [web.h](web.h) | HTTP and HTTPS parsing and normalization |
| [mac.m](mac.m) | AppKit sample, accessibility tree, pointer and actions |
| [decision.m](decision.m) | Local prediction, cancellation and confidence checks |
| [decision/decide.py](decision/decide.py) | Offline Jev target and intent inference |
| [planner.m](planner.m) | Isolated Codex session, structured plans and cancellation |
| [voice.m](voice.m) | Microphone, transcription and speech endpoint detection |
| [watch.m](watch.m) | Window picker, frame delivery and preview lifecycle |

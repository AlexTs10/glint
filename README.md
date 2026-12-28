# Glint

A native macOS computer-use agent that answers questions, asks for clarification and carries out short tasks. Press **⌥ Space**, speak or type a request, and follow the result on your desktop.

Apple Speech transcribes on the Mac. [Jev-Style 0.8B](https://huggingface.co/chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX) can suggest a control while you speak and handle simple pointing requests locally. Codex handles conversation and chooses the next action through your ChatGPT sign-in. [Blood](https://github.com/anomalyco/blood) checks each plan and resolves targets against the current window. AppKit displays the bar, highlights and approval prompts.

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

Open the bar from the app you want to use. Glint starts in that window. After each action it observes the window again before deciding what to do next. No screen sharing setup is required for ordinary commands. For a first live test, choose a disposable document with visible, labelled controls.

| Request | Expected result |
| --- | --- |
| Hey there | A conversational reply. No desktop action. |
| Open TextEdit | In Drive, review the app switch before Glint rebinds to TextEdit. |
| Scroll down | In Drive, scroll at the center of the target window after approval. |
| Where is the Share button? | An animated marker and outline point to the matching control. |
| Find the Share button and copy the link | Glint looks for Share, then Copy Link. Both controls must be available in the same window. |
| Click Show notes then click Hide notes | Two exact button presses, each reviewed separately. |
| Type Hello world | Insert text at the active caret. Select an editable field with no text selected first. |
| Help | Show examples. |

**Voice.** Click the microphone or press ⌘D in the bar. The transcript updates as you speak and submits after a final recognition result or 700 ms without a new transcript. Tap the microphone again before submission to edit the draft. By default the microphone stops after each request.

**Continuous Voice.** Select **… → Continuous Voice**, then press **⌘D** to start. The filled microphone indicates that Glint is still listening. Each settled phrase submits another request. A new partial transcript interrupts an in-flight task, including a pending approval. Glint keeps the microphone tap running and rotates Apple Speech recognition requests between phrases. Pauses can split a sentence and nearby voices can be picked up. Tap the microphone to stop listening or press ⌥ Space to stop both listening and the task. This option starts off at each launch.

**Language.** Glint requires on-device recognition for your current language. If unavailable, type instead. No audio goes to Codex.

**Interrupt.** Edit the current request or start dictating a replacement to cancel the worker. Use the orange Stop button or ⌥ Space to stop the task. Escape dismisses the active bar. Double Escape outside the bar also ends sharing when macOS permits global key monitoring. Already delivered actions cannot be undone by stopping. Use Stop on the preview to end window sharing independently.

**Review.** Each real input or app switch needs explicit approval within 12 seconds. Check the target app, action and text. Glint can ask Codex for another approach when a label is missing or ambiguous. A stale target, interrupted input or failed action stops the task.

**Minimize.** Click the wing or switch away from the bar. The compact control remains available for the next request. You can drag the bar by its background. If ⌥ Space is taken, Glint tries ⌃⌥ Space. The wing menu lists the registered shortcut and **Quit Glint**.

## How actions work

Choose a mode from the ellipsis or wing menu. Background is the default at launch.

| Mode | Behavior |
| --- | --- |
| Background | Uses macOS Accessibility actions in the target application and leaves your pointer alone. Some apps require foreground focus. |
| Drive | Requires a foreground window. Adds scrolling, keyboard shortcuts, app switching and pointer controls to the usual Accessibility actions. |
| Guide | Points to controls without pressing buttons or entering text. You perform each action yourself. |
| Preview | Shows the intended steps without executing them. Preview uses conversation text without desktop data and needs no desktop permissions. |

### Drive and screen sharing

Use **Drive** for key presses such as Return, Tab and arrow keys, a limited set of shortcuts such as ⌘F, ⌘S and ⌘Z, and scrolling in four directions. The [shortcut list](controls.h) is intentionally limited. To open another app, start in a foreground window without a pinned watch. Glint accepts an exact, unique name from the standard Applications and Utilities folders or Finder. It asks for approval before opening the app, then binds to its foreground window. It does not open arbitrary paths or URLs.

For a custom canvas, select **Watch Specific Window…** and choose the window with the macOS picker. With Codex enabled, opt into **Share Changed Window Frames with Codex**. The app samples that one window locally at up to 15 FPS. It compares a 96 × 64 color grid between frames. The first planning turn of each request can send a JPEG. Later turns wait up to 320 ms for a changed frame to settle and skip unchanged images. Video and audio are never streamed to Codex. The preview stays local when image sharing is off.

Only Drive with a current shared image can move the pointer to a location, click, double-click or drag between coordinates. The worker checks the window geometry and hit targets. Glint rejects coordinate actions if the image revision changed before approval. Small changes can escape the sampled grid. Window changes, overlapping apps, secure text fields and custom controls can prevent actions. Use **Stop** on the preview or type `stop` to end sharing and clear image consent.

## Conversation and execution

A live turn can answer, ask a clarifying question, propose one action, or report completion. The Blood worker validates actions and resolves each target. After input it reads the new controls and returns the result to Codex. Glint stops after eight action attempts or a repeated non-scroll action. Preview can show up to six proposed steps. A successful input event alone cannot establish that a task succeeded. For Copy Link, Glint also checks for a clipboard change without reading the contents.

The Codex conversation stays warm within the same mode and target. After 60 seconds idle the connection expires. Glint keeps up to six recent Codex exchanges in memory for follow-ups. **New Conversation**, closing the panel, changing mode or toggling image sharing clears that context. Changing target apps outside an approved switch starts a new context on the next request.

## Local suggestions

With **… → Local suggestions** enabled, Glint warms Jev in a separate offline MLX process. The menu shows when the model is ready or unavailable. Turning the option off stops the process.

During dictation, Glint reads one set of Accessibility labels and sends the latest transcript, app name and labels to Jev after a 110 ms pause. A **Possible target** hint never executes anything. On submission Glint reads the window again and reuses a prediction only when the text, app name and ordered labels match. Edited or cancelled requests discard pending results.

Jev can return a single highlight when it confidently identifies a pointing request, or a button in Guide mode. It cannot click or type. Glint waits up to 250 ms after receiving the fresh labels. Missing, duplicate or overly long labels, more than 24 controls, uncertain decisions and timeouts fall back to Codex. Preview always uses Codex. If Codex is off, Glint tells you when a task needs it.

## Codex planning

Install the [Codex CLI](https://developers.openai.com/codex/cli/) and run `codex login` with ChatGPT. Glint checks Homebrew, `~/.local/bin`, and the Codex app bundle for the executable. Tested with Codex 0.180.0. The installed version must support isolated threads. The local [Codex app-server](https://developers.openai.com/codex/app-server/) manages its own sign-in. Glint rejects API-key sessions and never reads the old Glint Keychain item. If upgrading from 0.3, you can remove the unused `dev.glint.commandbar.openai` item in Keychain Access.

Choose **… → Use Codex** or accept the first planning prompt. Your ChatGPT plan limits apply. Glint prepares an isolated GPT-6 Luna thread with low reasoning effort and tools disabled. Preparing the connection does not send the transcript. Only submitted requests start model turns. Local highlights and Glint’s own help, demo, watch and stop commands skip that turn.

Codex can receive the submitted text, recent exchanges, app name, up to 150 accessible control labels, a local target suggestion, results of previous actions and explicitly enabled window images. Every follow-up observation can use another model turn. Labels and images can contain private information. Avoid including secrets. Glint checks that common guidance questions such as “where” and “show me” can only produce a highlight or text. Editing or stopping drops pending actions.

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
./tests/loop.sh
./tests/panel.sh
blood bench --samples 15
```

Quit Glint before the panel test to release its shortcut. Tests use synthetic frames, model responses and transcripts, plus a native sample document. They exercise planning, target checks, interruption, review and preview behavior without sending requests to a provider. Run `GLINT_TEST_JEV=1 ./tests/panel.sh` after installing the model to test corrected transcripts, prediction reuse and local highlighting with the real MLX helper. Run `GLINT_TEST_CODEX=1 ./tests/panel.sh` to also send synthetic greeting, typing and pointing requests through your actual Codex session and measure the time from the last simulated transcript update. This uses your ChatGPT allowance. Live microphone input and another application's accessibility behavior require separate testing.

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
| [agent.m](agent.m) | Conversation context, response validation and attempt history |
| [controls.h](controls.h) | Drive keyboard, pointer, scroll and app switching |
| [mac.m](mac.m) | AppKit sample, accessibility tree, pointer and actions |
| [decision.m](decision.m) | Local prediction, cancellation and confidence checks |
| [decision/decide.py](decision/decide.py) | Offline Jev target and intent inference |
| [planner.m](planner.m) | Isolated Codex session, structured plans and cancellation |
| [voice.m](voice.m) | Microphone, transcription and speech endpoint detection |
| [watch.m](watch.m) | Window picker, frame delivery and preview lifecycle |

# Glint

A native macOS assistant for asking about controls, pointing at them, and carrying out short tasks. Press **⌥ Space**, speak or type a request, and follow the result on your desktop.

Glint uses [Blood](https://github.com/anomalyco/blood) for planning rules, matching, and step execution. AppKit supplies the floating controls, Apple Speech transcribes voice input, and optional OpenAI planning translates more complex requests into up to six actions.

## Try it

Use an Apple Silicon Mac with macOS 15.2 or newer, the Xcode command line tools, and [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23). The package pins the compiler version.

```sh
git clone https://github.com/AlexTs10/glint.git
cd glint
export PATH="$HOME/.blood/bin:$PATH"
./build-app.sh
open -g ./Glint.app
```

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

**Voice.** Click the microphone or press ⌘D in the bar. The transcript updates as you speak and submits after a final recognition result or a 1.25 second pause. Tap the microphone again before submission to edit the draft. The microphone stops after each request. Apple Speech may send audio to Apple.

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
| Preview | Shows the intended steps without executing them. Built-in plans need no desktop permissions. |

The assistant is experimental. It operates on accessible controls, not arbitrary pixel coordinates. It cannot navigate across apps, handle every custom canvas or follow a menu that opens in a separate window. It does not continuously stream desktop video or microphone audio to a model. A successful Accessibility request does not verify the entire app state. After a Copy Link press it checks for a clipboard change without reading the contents.

## Optional cloud planning

Choose **… → Cloud Planning**. Enter an OpenAI API key in the secure field and click **Save and Enable**. Glint stores the key in macOS Keychain. Use **Disable and Forget** to remove it. API charges may apply.

For requests outside the built-in phrases, Glint sends the request, target app name and up to 150 accessible control labels to the [OpenAI Responses API](https://developers.openai.com/api/docs/guides/structured-outputs) with GPT-5.4 mini and `store: false`. Labels can contain private information. The worker validates the returned plan and only accepts find, click and type steps. It cannot run model-supplied scripts.

To pin a specific window, use **Watch Specific Window…** or type `watch`. Select a window with the [macOS picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker). A floating preview shows the selected window at up to 15 FPS. When cloud planning is enabled, **Include Watched Window in Cloud Plans** opts in to sending a single current JPEG with each cloud planning request in this session. This setting resets when sharing ends. Glint does not save captured frames to disk. Type `stop` or choose **Stop Watching** to end capture.

## Development

The build is ad hoc signed for local testing. macOS may require you to grant Accessibility again after rebuilding. Microphone and speech permissions are requested when you first use dictation.

```sh
./smoke.sh
./tests/panel.sh
blood bench --samples 15
```

Quit Glint before the panel test to release its shortcut. Tests use synthetic frames, model responses and transcripts, plus a native sample document. They exercise planning, target checks, interruption, review and preview behavior without sending requests to a provider. Live speech, cloud access and another application's accessibility behavior require separate testing.

```sh
./glint --demo 'click Show notes' 'point to Hide notes' 'click Hide notes'
./glint --live 'find Share'   # switch to the target window within three seconds
```

| File | Responsibility |
| --- | --- |
| [main.blood](main.blood) | Worker, command line, fresh observations and dispatch |
| [plan.blood](plan.blood) | Built-in task plans and validation |
| [target.blood](target.blood) | Label matching and mode restrictions |
| [bar.m](bar.m) | Floating assistant, shortcut, progress and review |
| [mac.m](mac.m) | AppKit sample, accessibility tree, pointer and actions |
| [planner.m](planner.m) | Keychain, structured cloud requests and responses |
| [voice.m](voice.m) | Microphone, transcription and speech endpoint detection |
| [watch.m](watch.m) | Window picker, frame delivery and preview lifecycle |

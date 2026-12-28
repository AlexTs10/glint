# Glint

A native macOS command bar for finding controls and working with one window at a time. Glint uses [Blood](https://github.com/anomalyco/blood) for matching and command handling, AppKit for the interface, and ScreenCaptureKit for a live preview.

**Experimental.** Commands are literal. AI planning and voice are future work. Try the sample before using Glint with other applications.

## Build and run

Use an Apple Silicon Mac with macOS 15.2 or newer, the Xcode command line tools, and [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23). The package pins the compiler version.

```sh
git clone https://github.com/AlexTs10/glint.git
cd glint
export PATH="$HOME/.blood/bin:$PATH"
./build-app.sh
open -g ./Glint.app
```

Glint lives in the menu bar. Press **⌥ Space**, type **demo**, and press Return. A sample document opens, reveals its notes, and highlights the button that hides them. This needs no special permissions.

If ⌥ Space is taken, Glint tries ⌃⌥ Space. The wing menu shows the active shortcut and provides a fallback. Choose **Quit Glint** to exit.

## Work with a window

1. Open a disposable document. Type `watch` into Glint or choose **Watch Window…** in the wing menu.
2. Select one window with the [macOS window picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker). A floating preview shows what Glint sees.
3. Bring the chosen window to the front, reopen Glint and enter a command. For typing, place the caret first.
4. For a click or insertion, check the orange outline and use **Confirm Click** or **Insert Text** within 12 seconds. Press Escape to cancel.
5. Press **Stop** in the preview, choose **Stop Watching** in the menu, or submit `stop` to end capture.

| Command | Behavior |
| --- | --- |
| `?` or `help` | Show command examples. |
| `find Share` | Outline a uniquely matching control. Works without watching, too. |
| `click Show details` | Request a press on a uniquely labelled control in the watched window. Requires the complete label. |
| `type Hello world` | Request a single-line insertion in a focused editable field with no selection. |
| `stop` | End the watched session. |

**Escape dismisses the command bar and cancels pending work. Watching continues until stopped.** Editing a pending command cancels it. An action already delivered to another app cannot be recalled.

### Permissions and limits

- Capture is opt-in and limited to the selected window. Glint requests up to 15 frames per second, keeps the newest pending frame, and shows a scaled preview. It does not record audio, write frames to disk or send them over the network. The preview can contain private information.
- Finding and controlling other apps requires macOS Accessibility access. The wing menu links to Settings. The build is ad hoc signed, so macOS can require a new grant after rebuilding.
- Glint uses Accessibility labels for commands. It doesn't infer controls from pixels yet. It rejects ambiguous matches, unsupported fields, and changed targets. Apps with custom controls, identical window bounds, large accessibility trees, or incomplete accessibility support may fail. A successful AX request does not verify the resulting app state.
- The bar passes commands to a short-lived worker on standard input. A private socket carries review and approval signals. Live actions use AXPress or AXSelectedText. Glint doesn't send raw keyboard shortcuts, use the clipboard, or press Return in the target application.

## Development

```sh
./smoke.sh
./tests/panel.sh
blood bench --samples 15
```

Quit Glint before the panel test so the shortcut is available. The tests need a graphical desktop. The session tests supply synthetic video frames, exercise the review channel against the disposable sample, and simulate a changing target. They never share the desktop or send input to another app. A live end-to-end test still needs the system picker, a selected app, and a user confirmation. The command-line demo and read-only finder are also available directly.

```sh
./glint --demo 'click Show notes' 'point to Hide notes' 'click Hide notes'
./glint --live 'find Share'   # switch to the target window within three seconds
```

| File | Responsibility |
| --- | --- |
| [main.blood](main.blood) | Worker, command-line interface, observations and dispatch |
| [target.blood](target.blood) | Command parsing, matching and mode restrictions |
| [bar.m](bar.m) | Floating panel, global shortcut and review controls |
| [watch.m](watch.m) | Window picker, frame delivery and preview lifecycle |
| [mac.m](mac.m) | AppKit sample, accessibility tree, target checks and actions |

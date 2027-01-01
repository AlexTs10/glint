"""Per-task app profiles on the private X server. No data or display from the host."""

import os
import shutil
import subprocess
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from .office import Desktop, require_isolated

HOME = Path("/home/user")
TITLES = {"gimp": ("image manipulation", "gimp"), "vlc": ("vlc media player",), "os": ("thunar", "desktop")}
BINS = {"gimp": "gimp", "vlc": "vlc", "os": "thunar"}


class Application(Desktop):
    def __init__(self, row):
        super().__init__(HOME, user="user")
        self.domain = row["domain"]
        self.command = row["launch"]
        self.post = row["post"]
        self.click_center = row["click_center"]
        if not self.command or self.command[0] != BINS[self.domain]:
            raise ValueError("Unexpected local application")
        if self.post not in {"quit", "restart", "none"}:
            raise ValueError("Unexpected application postcondition")
        self.env.update(
            USER="user",
            LOGNAME="user",
            XDG_CONFIG_HOME=str(HOME / ".config"),
            XDG_DATA_HOME=str(HOME / ".local/share"),
            DBUS_SESSION_BUS_ADDRESS=f"unix:path={HOME}/bus",
            NO_AT_BRIDGE="1",
            GDK_BACKEND="x11",
            QT_QPA_PLATFORM="xcb",
            VLC_VERBOSE="-1",
        )

    def start(self):
        super().start()
        self.spawn(
            "dbus-daemon", "--session", "--nofork", "--address=" + self.env["DBUS_SESSION_BUS_ADDRESS"]
        )
        for _ in range(50):
            if (HOME / "bus").is_socket():
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Application bus failed to start")
        self.launch()
        if self.click_center:
            self.xdo("mousemove", self.size[0] // 2, self.size[1] // 2, "click", 1)
            time.sleep(0.5)

    def launch(self):
        self.app = self.spawn(*self.command)
        deadline = time.monotonic() + 30
        title = ""
        while time.monotonic() < deadline:
            title = self.focused().lower()
            if "startup" not in title and any(tag in title for tag in TITLES[self.domain]):
                time.sleep(0.7)
                if self.focused().lower() == title:
                    self.window = int(self.xdo("getactivewindow"))
                    return
            time.sleep(0.2)
        raise RuntimeError(f"No {self.domain} main window, last focus {title[:96]!r}")

    def finish(self):
        self.release_keys()
        if self.post == "none":
            return "none"
        # Quit normally to let the program write its configuration. Don't click through a
        # modal or accept unsaved changes for the model. Record a blocked exit explicitly.
        if self.app.poll() is None:
            with suppress(subprocess.CalledProcessError):
                self.xdo("windowactivate", self.window)
                self.xdo("key", "--clearmodifiers", "ctrl+q")
            try:
                self.app.wait(timeout=4)
            except subprocess.TimeoutExpired:
                return "blocked"
        if self.post == "restart":
            self.launch()
        else:
            time.sleep(0.5)
        return self.post


@contextmanager
def sandbox(bundle, row):
    from .apps import stage

    require_isolated()
    if os.getuid() != 0 or HOME != Path("/home/user"):
        raise RuntimeError("Run only inside the dedicated image")
    # Exclusive creation is intentional. Never operate on or delete an existing profile.
    HOME.mkdir(mode=0o700, exist_ok=False)
    try:
        state = stage(bundle, row, HOME)
        desktop = Application(row)
        try:
            desktop.start()
            yield desktop, state
        finally:
            desktop.close()
    finally:
        shutil.rmtree(HOME)


def smoke():
    """Verify a real Thunar rename via the same adapter. No policy and no model score."""
    from .apps import BUNDLE, load, reward

    rows, metrics = load(BUNDLE)
    (row,) = [r for r in rows if r["id"].startswith("e0df059f")]
    with sandbox(BUNDLE, row) as (desktop, state):
        baseline = reward(metrics, row, desktop.home, state)
        if baseline or not desktop.observe().startswith(b"\xff\xd8"):
            raise RuntimeError("Invalid initial state")
        for keys in (["ctrl", "a"], ["f2"], ["ctrl", "a"], None, ["enter"]):
            event = (
                {"action": "key", "keys": keys} if keys else {"action": "type", "text": "todo_list_Jan_2"}
            )
            if desktop.apply(event) != "posted":
                raise RuntimeError("Input failed")
            time.sleep(0.35)
        time.sleep(1)
        desktop.finish()
        final = reward(metrics, row, desktop.home, state)
        if final != 1:
            raise RuntimeError("Rename did not retain the specified directory identity")
        return {"source": "scripted Thunar control", "id": row["id"], "before": baseline, "after": final}

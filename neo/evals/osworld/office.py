"""Private Xvfb desktop. Run only inside a dedicated, network-restricted Linux worker."""

import io
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from PIL import Image

SIZE = (1920, 1080)
SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Save/Document">
  <prop oor:name="WarnAlienFormat" oor:op="fuse"><value>false</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Common/Misc">
  <prop oor:name="ShowTipOfTheDay" oor:op="fuse"><value>false</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
  <prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
</item>
</oor:items>
"""
BUTTONS = {"left_click": 1, "right_click": 3, "middle_click": 2, "double_click": 1, "triple_click": 1}
KEYS = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "cmd": "ctrl",
    "command": "ctrl",
    "option": "alt",
    "shift": "shift",
    "alt": "alt",
    "space": "space",
    "tab": "Tab",
    "enter": "Return",
    "return": "Return",
    "delete": "Delete",
    "backspace": "BackSpace",
    "esc": "Escape",
    "escape": "Escape",
    "home": "Home",
    "end": "End",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "pageup": "Prior",
    "pagedown": "Next",
    "insert": "Insert",
    "+": "plus",
    "-": "minus",
    "=": "equal",
    "/": "slash",
    ".": "period",
    ",": "comma",
    ";": "semicolon",
    ":": "colon",
    **{f"f{i}": f"F{i}" for i in range(1, 13)},
}


def shortcut(keys):
    converted = []
    for key in keys:
        k = key.lower()
        if re.fullmatch("[a-z0-9]", k):
            converted.append(k)
        elif k in KEYS:
            converted.append(KEYS[k])
        else:
            return None
    mods = {"shift", "alt", "ctrl"}
    if not converted or len([k for k in converted if k not in mods]) != 1:
        return None
    if converted[-1] in mods or (
        "alt" in converted
        and (
            "ctrl" in converted
            or converted[-1]
            in {
                "F2",
                "F4",
                "F11",
                "Tab",
            }
        )
    ):
        return None
    return "+".join(converted)


def require_isolated():
    if sys.platform != "linux" or any(os.getenv(k) for k in ("DISPLAY", "WAYLAND_DISPLAY")):
        raise RuntimeError("Requires a disposable headless Linux sandbox with no inherited desktop")
    for tool in ("Xvfb", "xdotool", "openbox", "soffice"):
        if not shutil.which(tool):
            raise RuntimeError(f"Missing sandbox dependency {tool}")


class Desktop:
    size = SIZE

    def __init__(self, home, *, user="nobody"):
        self.home = home
        self.children = []
        self.held = set()
        self.env = {
            "HOME": str(home),
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": str(home),
            "SAL_USE_VCLPLUGIN": "gen",
        }
        self.options = {}
        if os.getuid() == 0:
            import pwd

            account = pwd.getpwnam(user)
            self.options = {"user": account.pw_uid, "group": account.pw_gid, "extra_groups": []}
        (home / "wm.xml").write_text(
            '<openbox_config xmlns="http://openbox.org/3.4/rc"><keyboard/><mouse/></openbox_config>'
        )

    def spawn(self, *args, pass_fds=()):
        p = subprocess.Popen(
            args,
            env=self.env,
            cwd=self.home,
            start_new_session=True,
            pass_fds=pass_fds,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **self.options,
        )
        self.children.append(p)
        return p

    def start(self):
        home = self.home
        if self.options:
            for path in [*home.rglob("*"), home]:
                os.chown(path, self.options["user"], self.options["group"])

        # The X server chooses a new display. Never accept an externally supplied display number.
        read, write = os.pipe()
        try:
            self.server = self.spawn(
                "Xvfb",
                "-displayfd",
                str(write),
                "-screen",
                "0",
                "1920x1080x24",
                "-nolisten",
                "tcp",
                "-noreset",
                pass_fds=(write,),
            )
            if not select.select([read], [], [], 12)[0]:
                raise RuntimeError("Xvfb startup timed out")
            self.display = f":{int(os.read(read, 16))}"
            self.env["DISPLAY"] = self.display
        finally:
            os.close(write)
            os.close(read)
        self.spawn("openbox", "--sm-disable", "--config-file", str(self.home / "wm.xml"))

    def live(self):
        if self.server.poll() is not None:
            raise RuntimeError("Private X server exited")

    def xdo(self, *args, stdin=None):
        self.live()
        return subprocess.run(
            ["xdotool", *map(str, args)],
            input=stdin,
            env=self.env,
            cwd=self.home,
            capture_output=True,
            timeout=12,
            check=True,
            **self.options,
        ).stdout.decode()

    def focused(self):
        try:
            return self.xdo("getactivewindow", "getwindowname")
        except subprocess.CalledProcessError:
            return ""

    def observe(self):
        import mss

        self.live()
        with mss.mss(display=self.display) as display:
            shot = display.grab(display.monitors[1])
            image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        if image.size != SIZE:
            raise RuntimeError("Unexpected desktop size")
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=86)
        return buf.getvalue()

    def apply(self, action):
        kind = action["action"]
        if kind in ("wait", "screenshot"):
            time.sleep(action.get("time", 0))
            return "observed"
        if xy := action.get("coordinate"):
            x, y = [round(v * (n - 1) / 1000) for v, n in zip(xy, SIZE)]
            if kind == "left_click_drag":
                self.xdo("mousedown", 1, "mousemove", x, y, "mouseup", 1)
            else:
                self.xdo("mousemove", x, y)
        if kind in BUTTONS:
            n = {"double_click": 2, "triple_click": 3}.get(kind, 1)
            self.xdo("click", "--repeat", n, "--delay", "80", BUTTONS[kind])
        elif kind in ("left_mouse_down", "left_mouse_up"):
            self.xdo("mousedown" if kind == "left_mouse_down" else "mouseup", 1)
        elif kind in ("scroll", "hscroll"):
            button = (4 if kind == "scroll" else 6) + int(action["pixels"] < 0)
            count = max(1, min(30, round(abs(action["pixels"]) / 75)))
            self.xdo("click", "--repeat", count, "--delay", "15", button)
        elif kind in ("key_down", "key_up"):
            key = KEYS.get(action["keys"][0].lower())
            down = kind == "key_down"
            if key not in {"ctrl", "shift"} or (key in self.held) == down:
                return "failed"
            self.xdo("keydown" if down else "keyup", key)
            if down:
                self.held.add(key)
            else:
                self.held.remove(key)
        elif kind in ("key", "hold_key"):
            keys = shortcut(action["keys"])
            if (
                keys is None
                or self.held.intersection(keys.split("+"))
                or not shortcut([*self.held, *action["keys"]])
            ):
                return "failed"
            if kind == "key":
                self.xdo("key", keys)
            else:
                self.xdo("keydown", keys)
                try:
                    time.sleep(action["time"])
                finally:
                    self.xdo("keyup", keys)
        elif kind == "type":
            if self.held:
                return "failed"
            self.xdo(
                "type", "--clearmodifiers", "--delay", "1", "--file", "-", stdin=action["text"].encode()
            )
        elif kind not in ("left_click_drag", "mouse_move"):
            return "failed"
        # Allow roughly two display ticks before capturing the post-action frame.
        time.sleep(0.035)
        return "posted"

    def release_keys(self):
        for key in self.held:
            self.xdo("keyup", key)
        self.held.clear()

    def close(self):
        for p in reversed(self.children):
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            except ProcessLookupError:
                p.wait()


class Office(Desktop):
    def __init__(self, src, filename, home):
        super().__init__(home)
        self.document = home / filename
        config = home / "profile/user"
        config.mkdir(parents=True)
        (config / "registrymodifications.xcu").write_text(SETTINGS)
        shutil.copyfile(src, self.document)

    def start(self):
        super().start()
        self.spawn(
            "soffice",
            "--norestore",
            "--nologo",
            "--nofirststartwizard",
            "-env:UserInstallation=" + (self.home / "profile").as_uri(),
            str(self.document),
        )
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if self.document.name in self.focused():
                self.window = int(self.xdo("getactivewindow"))
                time.sleep(0.7)
                return
            time.sleep(0.2)
        raise RuntimeError("Office file did not become the active window")

    def finish(self, result):
        # The reviewed task configurations save the document before reading the result.
        # Do not execute arbitrary setup or postconfig code downloaded from a benchmark.
        self.release_keys()
        with suppress(subprocess.CalledProcessError):
            if self.document.name in self.xdo("getwindowname", self.window):
                self.xdo("windowactivate", self.window)
                time.sleep(0.5)
        posted = self.document.name in self.focused()
        if posted:
            self.xdo("key", "--clearmodifiers", "ctrl+s")
            time.sleep(1)
        if self.document.is_symlink() or not self.document.is_file():
            raise ValueError("Missing or invalid result document")
        shutil.copyfile(self.document, result)
        return posted


@contextmanager
def sandbox(src, filename):
    require_isolated()
    with tempfile.TemporaryDirectory(prefix="office-") as home:
        office = Office(src, filename, Path(home))
        try:
            office.start()
            yield office
        finally:
            office.close()

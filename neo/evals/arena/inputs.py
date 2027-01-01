"""Drive's native pointer and keyboard vocabulary, scoped to one headless page."""

import asyncio
import string

from neo_drive.protocol import Invalid, validate_action

from . import VIEWPORT

# Match the aliases used by the macOS DriveCore executor. Never emit host events.
KEYS = {
    "return": "Enter",
    "enter": "Enter",
    "tab": "Tab",
    "space": "Space",
    "spacebar": "Space",
    "delete": "Backspace",
    "backspace": "Backspace",
    "escape": "Escape",
    "esc": "Escape",
    "command": "Meta",
    "cmd": "Meta",
    "meta": "Meta",
    "super": "Meta",
    "shift": "Shift",
    "option": "Alt",
    "alt": "Alt",
    "ctrl": "Control",
    "control": "Control",
    "home": "Home",
    "pageup": "PageUp",
    "forwarddelete": "Delete",
    "end": "End",
    "pagedown": "PageDown",
    "left": "ArrowLeft",
    "right": "ArrowRight",
    "down": "ArrowDown",
    "up": "ArrowUp",
    **{f"f{i}": f"F{i}" for i in range(1, 13)},
    **{c: c for c in string.ascii_lowercase + string.digits + "=-[]';\\,./`"},
}
MODS = {"Meta", "Control", "Shift", "Alt"}


def point(xy):
    return tuple(v * (extent - 1) / 1000 for v, extent in zip(xy, VIEWPORT.values(), strict=True))


class Inputs:
    def __init__(self, page):
        self.page = page
        self.held = []
        self.left = False
        self.cursor = (0, 0)

    async def release(self):
        if self.left:
            await self.page.mouse.up()
            self.left = False
        while self.held:
            await self.page.keyboard.up(self.held.pop())

    async def move(self, pos):
        await self.page.mouse.move(*pos)
        self.cursor = pos

    async def chord(self, action):
        kind = action["action"]
        keys = [KEYS.get(k.lower()) for k in action["keys"]]
        if None in keys or len(set(keys)) != len(keys):
            raise Invalid("Unsupported key")
        if "Space" in keys and "Alt" in keys + self.held:
            raise Invalid("Reserved shortcut")
        if kind == "key_up":
            if keys[0] not in self.held:
                raise Invalid("Key was not held")
            await self.page.keyboard.up(keys[0])
            self.held.remove(keys[0])
            return
        if set(keys).intersection(self.held):
            raise Invalid("Key already held")
        keys.sort(key=lambda k: k not in MODS)
        for key in keys:
            self.held.append(key)
            await self.page.keyboard.down(key)
        if kind == "key_down":
            return
        if kind == "hold_key":
            await asyncio.sleep(action["time"])
        for key in reversed(keys):
            await self.page.keyboard.up(key)
            self.held.remove(key)

    async def execute(self, raw):
        action = validate_action(raw, tuple(VIEWPORT.values()))
        kind = action["action"]
        xy = point(action["coordinate"]) if "coordinate" in action else self.cursor
        mouse = self.page.mouse
        if kind == "wait":
            await asyncio.sleep(action["time"])
            return "observed"
        if kind == "screenshot":
            return "observed"
        if kind == "type":
            await self.page.keyboard.insert_text(action["text"])
        elif kind in {"key", "hold_key", "key_down", "key_up"}:
            await self.chord(action)
        elif kind in {"scroll", "hscroll"}:
            await self.move(xy)
            # CGEvent's positive wheel delta is up. Chromium's is down.
            delta = -action["pixels"]
            await mouse.wheel(*(0, delta) if kind == "scroll" else (delta, 0))
        elif kind == "mouse_move":
            await self.move(xy)
        elif kind in {"left_mouse_down", "left_mouse_up"}:
            if self.left != (kind == "left_mouse_up"):
                raise Invalid("Unbalanced mouse action")
            await self.move(xy)
            if self.left:
                await mouse.up()
                self.left = False
            else:
                self.left = True
                await mouse.down()
        elif self.left:
            raise Invalid("Left button already held")
        elif kind == "left_click_drag":
            start = self.cursor
            self.left = True
            await mouse.down()
            for step in range(1, 13):
                await asyncio.sleep(0.005)
                await self.move(tuple(a + (b - a) * step / 12 for a, b in zip(start, xy, strict=True)))
            await mouse.up()
            self.left = False
        else:
            button = {"middle_click": "middle", "right_click": "right"}.get(kind, "left")
            count = {"double_click": 2, "triple_click": 3}.get(kind, 1)
            await self.move(xy)
            for i in range(1, count + 1):
                if i > 1:
                    await asyncio.sleep(0.035)
                self.left = button == "left"
                await mouse.down(button=button, click_count=i)
                await mouse.up(button=button, click_count=i)
                self.left = False
        return "posted"

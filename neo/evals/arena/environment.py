"""Offline Playwright plumbing. Only viewport pixels and mixed sound reach Drive."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.async_api import async_playwright

from . import VIEWPORT

# Fork Web Audio's final output into one silent monitor per AudioContext. This
# observes the same mix as a player, including the music and non-speech cues.
# No microphone, display, browser extension, clipboard or device access.
TAP = r"""
(() => {
  const taps = new WeakMap();
  const connect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (dest, ...args) {
    const result = connect.call(this, dest, ...args);
    if (dest !== this.context.destination) return result;
    const ctx = this.context;
    let tap = taps.get(ctx);
    if (!tap) {
      tap = ctx.createScriptProcessor(1024, 1, 1);
      const rate = ctx.sampleRate;
      let phase = 0, sum = 0, n = 0;
      tap.onaudioprocess = ({inputBuffer}) => {
        let bytes = "";
        for (const x of inputBuffer.getChannelData(0)) {
          sum += x; ++n; phase += 16000;
          if (phase >= rate) {
            const v = Math.max(-32768, Math.min(32767, Math.round(sum * 32768 / n)));
            bytes += String.fromCharCode(v & 255, (v >> 8) & 255);
            phase -= rate; sum = n = 0;
          }
        }
        window.arenaOutput(btoa(bytes));
      };
      connect.call(tap, dest);
      taps.set(ctx, tap);
    }
    connect.call(this, tap);
    return result;
  };
})();
"""


@asynccontextmanager
async def chromium():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--enable-unsafe-swiftshader", "--mute-audio", "--disable-background-networking"],
        )
        try:
            yield browser
        finally:
            await browser.close()


@asynccontextmanager
async def isolated_page(browser, root: Path, on_audio):
    root = root.resolve()
    context = await browser.new_context(
        offline=True, viewport=VIEWPORT, locale="en-US", service_workers="block", permissions=[]
    )
    try:
        problems = []

        async def route_request(route):
            uri = urlsplit(route.request.url)
            if uri.scheme == "file" and Path(unquote(uri.path)).resolve().is_relative_to(root):
                return await route.continue_()
            if uri.scheme in ("blob", "data", "about"):
                return await route.continue_()
            problems.append(f"Unexpected request ({uri.scheme})")
            await route.abort()

        await context.route("**/*", route_request)
        page = await context.new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda e: problems.append(str(e)[:250]))
        page.on("websocket", lambda _: problems.append("Unexpected websocket"))
        # A unidirectional Chromium binding avoids a Python->JS reply for
        # each 20–23 ms audio buffer. It carries PCM only, never page state.
        monitor = await context.new_cdp_session(page)
        await monitor.send("Runtime.enable")
        monitor.on(
            "Runtime.bindingCalled",
            lambda event: on_audio(event["payload"]) if event["name"] == "arenaOutput" else None,
        )
        await monitor.send("Runtime.addBinding", {"name": "arenaOutput"})
        await page.add_init_script(script=TAP)
        yield page, problems
    finally:
        await context.close()


async def setup(page, root, task, level):
    """Select published Agent mode and obtain the exact public task instructions."""
    if task == "cups":
        await page.goto((root / "cups.html").resolve().as_uri() + "?lang=en&role=agent")
        if level:
            await page.click("#btnSettings")
            await page.click('#modes [data-v="drill"]')
            await page.click(f'#levelChips [data-l="{level}"]')
            await page.click("#btnCloseSettings")
    else:
        await page.goto((root / "index.html").resolve().as_uri() + f"?lang=en#{task}")
        await page.click("#choose")
        await page.click('#role [data-value="agent"]')
        if level:
            await page.click('#mode [data-value="single"]')
            await page.click(f'#level [data-value="{level}"]')
        await page.click("#save")
    # Open and close the public prompt without invoking the copy button.
    await page.click("#agentGuide")
    prompt = await page.locator("#prompt").input_value()
    await page.click("#guideClose" if task == "cups" else "#close")
    if "Click Start once." not in prompt:
        raise ValueError(f"Unexpected English Agent prompt for {task}")
    return prompt


def start_selector(task):
    return "#btnStart" if task == "cups" else "#start"


async def started(page, task, timeout=15):
    await page.wait_for_selector(
        "#btnQuit" if task == "cups" else "#stage > :not(style)", timeout=timeout * 1000
    )


class Aborted(Exception):
    """The agent left the task before a terminal result."""


async def finished(page, task):
    target = "#rDownload" if task == "cups" else "#download"
    # Cups also uses .tile for its final statistics, so only navigation links
    # indicate that the model has left the task.
    node = await page.wait_for_selector(
        f'{target}:visible, {start_selector(task)}:visible, a.tile[href^="#"]:visible', timeout=0
    )
    if await node.get_attribute("id") != target[1:]:
        raise Aborted


async def export(page, task):
    """Read the built-in report only after the terminal screen is visible."""
    async with page.expect_download() as download:
        await page.click("#rDownload" if task == "cups" else "#download")
    source = await (await download.value).path()
    return json.loads(await asyncio.to_thread(source.read_bytes))


def score(task, level, report):
    """Use the benchmark score. Reject partial/voided ladders and wrong seeds."""
    if task == "cups":
        rounds = report["rounds"]
        summary = report["summary"]
        if (
            report["game"] != "A1-cups"
            or report["mode"] != ("drill" if level else "ladder")
            or report["level"] != level
            or report["player"]["type"] != "agent"
            or report["seedBase"] != "A1-official-v1"
            or len(rounds) != (5 if level else 10)
            or any(r["outcome"] == "void" for r in rounds)
            or summary["score"] != sum(r["points"] for r in rounds)
            or (not level and summary["max"] != 1000)
        ):
            raise ValueError("Invalid Cups run")
        points, maximum = summary["score"], summary["max"]
    else:
        advanced = task in {"that", "chorus", "foley", "duet", "courier", "festival", "desk"}
        edition = "mujoco-wasm" if task == "robot" else "advanced" if advanced else "classic"
        rounds = [report] if level else report["rounds"]
        if not level and (not report["complete"] or report["valid"] != 5):
            raise ValueError("Incomplete ladder")
        if [r["level"] for r in rounds] != ([level] if level else [1, 2, 3, 4, 5]):
            raise ValueError("Incorrect levels")
        for r in rounds:
            if (
                r["id"] != task
                or r["edition"] != edition
                or r["lang"] != "en"
                or r["role"] != "agent"
                or r["mode"] != ("single" if level else "ladder")
                or r["seed"] != "live-01"
                or r["voided"]
                or not 0 <= r["score"] <= 1000
            ):
                raise ValueError("Invalid round")
        points, maximum = report["score"] if level else report["average"], 1000
        if points != round(sum(r["score"] for r in rounds) / len(rounds)):
            raise ValueError("Round average mismatch")
    if not 0 <= points <= maximum or maximum <= 0:
        raise ValueError("Score out of range")
    return {"score": points, "maximum": maximum, "rounds": len(rounds)}

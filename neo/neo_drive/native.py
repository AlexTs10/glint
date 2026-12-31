"""Neo OSS integration. GPU mutations go through rank zero's main-thread executor."""

import threading
import uuid
from dataclasses import dataclass

import numpy as np

from .protocol import LOOKAHEAD, STRIDE, Signal, parse_output


@dataclass(frozen=True)
class Encoded:
    chunks: tuple


class DriveMixin:
    """Keep the upstream tensor parallel engine, vision, context and Qwen tool format."""

    outcome = ""

    def _finalize_voice_waveform_and_hear(self, d_sess, **kwargs):
        voice = kwargs.get("audio_wav")
        if not isinstance(voice, Encoded):  # upstream warmup
            return super()._finalize_voice_waveform_and_hear(d_sess, **kwargs)
        stations = self._concat_audio_station_feats_list(voice.chunks)
        return (
            None,
            {"a_station_feats": stations, "n_chunks": len(voice.chunks), "gate_end_prob": None},
            None,
        )

    def _classify_reply_and_track_gui(self, d_sess, parsed, **kwargs):
        args = parsed.get("arguments") or {}
        reply = parsed.get("tool_name") == "reply" or not parsed.get("has_tool_call")
        resume = reply and args.get("continue_previous_task") is True
        d_sess._last_tool_was_reply = reply
        d_sess._last_reply_continue = resume
        d_sess._last_autonomous_nudge = False
        return {
            "is_reply_tool": reply,
            "reply_text": args.get("text", "") if reply else "",
            "should_continue_gui": resume,
            "silent_auto_continue": False,
        }

    def _build_unchanged_screen_suffix(self, d_sess, curr_u8):
        if not self.outcome:
            return [], ""
        # Report only what the executor observed. The image is the evidence of success.
        return self._tok_dt("\nmacOS input status: " + self.outcome), ""


class Hearing:
    """One bounded causal KV stream. Retain acoustic context across tasks and pauses."""

    def __init__(self, harness):
        self.h = harness
        self.pcm = bytearray()
        self.state = None
        self.streams = None

    def advance(self, block, *, busy=False, training=False):
        from contextlib import ExitStack

        import torch
        from qwen4_model import AudioStationFeatsList

        if len(block) != 2 * (STRIDE + LOOKAHEAD):
            raise ValueError("Bad audio block")
        h = self.h
        with h._hear_lock, torch.no_grad(), torch.cuda.device(h.device), ExitStack() as stack:
            if self.streams is None:
                self.streams = [torch.cuda.Stream(device=d) for d in {h.device, h.hearing_device}]
            for stream in self.streams:
                stack.enter_context(torch.cuda.stream(stream))
            # The pinned encoder accumulates all taps. Rebase its cache with overlapping
            # context before it grows unbounded. Only the newest output is emitted.
            if len(self.pcm) >= 64 * STRIDE * 2:
                self.pcm = self.pcm[-16 * STRIDE * 2 :]
                self.state = None
            if self.state is None:
                self.state = h._new_hear_stream_state("drive", "en")
            self.pcm.extend(block[: STRIDE * 2])
            wav = np.frombuffer(self.pcm + block[STRIDE * 2 :], dtype="<i2").astype(np.float32) / 32768
            out = h._advance_omni_hearing_hear_stream(wav, len(self.pcm) // (2 * STRIDE), self.state)
            if training:
                return out["duplex_ctx"].float().cpu().numpy(), out["duplex_prob"].cpu().tolist()
            # Copy the last timestep so an utterance never pins a history of growing tensors.
            full = out["a_station_feats"]
            features = AudioStationFeatsList([tuple(x[-1:].clone() for x in layer) for layer in full])
            features.ac_bypass = full.ac_bypass[-1:].clone()
            probabilities = out["duplex_prob"]
            if busy and hasattr(h, "drive_busy_bias"):
                logits = out["duplex_logits"].float() + h.drive_busy_bias
                probabilities = torch.softmax(logits, dim=-1)
            prob = tuple(probabilities.tolist())
            target = float(out["target_prob"].item())
            return Signal(prob, out["gate_end_prob"], target, features)


class Engine:
    def __init__(self, harness, gpu):
        self.h, self.gpu = harness, gpu
        self.sid = uuid.uuid4().hex
        self.hearing = Hearing(harness)
        self.hear_lock = threading.Lock()
        self.decode_lock = threading.Lock()
        self.closed = False
        self.prepared = None

    def hear(self, block, busy):
        with self.hear_lock:
            if not self.closed:
                return self.hearing.advance(block, busy=busy)

    def _ensure(self, image):
        if self.h.active_session is None:
            self.h.create_session(
                session_id=self.sid,
                lang="en",
                screen_w=image.width,
                screen_h=image.height,
                temperature=0,
                thinking_mode="non-thinking",
                enable_reply_tool=True,
            )

    def prepare(self, frame):
        with self.decode_lock:
            if not self.closed and (self.prepared is None or self.prepared.jpeg != frame.jpeg):
                self.gpu.submit_sync(self._prepare, frame)

    def _prepare(self, frame):
        image = frame.image()
        self._ensure(image)
        self.h.outcome = ""
        self.h.pre_encode_screen_any_turn(session_id=self.sid, screenshot=image, frame_id=str(frame.number))
        self.prepared = frame

    def decode(self, frame, job, rollback):
        with self.decode_lock:
            if not self.closed:
                return self.gpu.submit_sync(self._decode, frame, job, rollback)

    def _decode(self, frame, job, rollback):
        h = self.h
        image = frame.image()
        session = h.active_session
        if (
            session is not None
            and rollback
            and not h._rollback_unexecuted_gui_step(session, session.step_count)
        ):
            # The OSS engine has no snapshot before turn one.
            h.active_session = None
        self._ensure(image)
        cached, self.prepared = self.prepared, None
        match = cached is not None and not rollback and not job.outcome and cached.jpeg == frame.jpeg
        h.outcome = job.outcome
        result = h.step_live(
            session_id=self.sid,
            lang="en",
            screenshot=None if match else image,
            frame_id=str(cached.number if match else frame.number),
            audio_wav=Encoded(job.voice) if job.voice else None,
            temperature=0,
            fast_direct_tool_call=True,
            max_new_tokens=512,
            enable_reply_tool=True,
        )
        h.flush_pending_session_commit(self.sid)
        return parse_output(result["raw_output"], image.size)

    def close(self):
        self.closed = True
        with self.hear_lock, self.decode_lock:
            self.gpu.submit_sync(setattr, self.h, "active_session", None)
            self.hearing = None

from __future__ import annotations

import ctypes
import math
import queue
import struct
import sys
import threading
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

DeckAction = Literal["play", "pause", "resume", "seek", "stop", "status"]


@dataclass
class LocalAudioDeckState:
    supported: bool
    state: Literal["playing", "paused", "stopped"]
    media_id: str | None = None
    file_path: str | None = None
    position_ms: int = 0
    duration_ms: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_wav_waveform_peaks(wav_path: Path, buckets: int = 72) -> list[int]:
    """快速从 WAV PCM 样本提取 72 段归一化视觉波形振幅（10..100），用于前端可点击定位波形轨。"""
    n_buckets = max(16, min(160, int(buckets)))
    try:
        with wave.open(str(wav_path), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            total_frames = wf.getnframes()
            if total_frames <= 0 or sw != 2:
                return [25] * n_buckets
            raw = wf.readframes(total_frames)
            total_samples = len(raw) // 2
            samples = struct.unpack(f"<{total_samples}h", raw)
            step = max(1, total_samples // n_buckets)
            rms_vals: list[float] = []
            for i in range(n_buckets):
                start = i * step
                end = min(total_samples, start + step)
                if start >= end:
                    rms_vals.append(0.0)
                    continue
                # 稀疏步进采样（提速 16× 同时保真视觉轮廓）
                stride = max(ch, (end - start) // 400)
                acc = 0.0
                cnt = 0
                for idx in range(start, end, stride):
                    v = samples[idx] / 32768.0
                    acc += v * v
                    cnt += 1
                rms_vals.append(math.sqrt(acc / max(1, cnt)))
            peak_max = max(rms_vals) if rms_vals else 1.0
            if peak_max <= 1e-6:
                return [12] * n_buckets
            return [max(10, min(100, int(round((r / peak_max) * 95)) + 5)) for r in rms_vals]
    except Exception:
        return [28] * n_buckets


class LocalAudioDeck:
    """
    Windows 原生 winmm.dll MCI (type mpegvideo) 单线程守护音频播控引擎：
    - 彻底解决 winsound 无法暂停/续播/拖动的问题；
    - 所有 MCI 指令严格在唯一专用后台线程执行，规避 Windows MCI 线程亲和性冲突；
    - 支持毫秒级 play(from) / pause / resume / seek / stop / status，并穿透 IDE 内置浏览器静音沙箱！
    """

    ALIAS = "aivs_master_deck"

    def __init__(self) -> None:
        self._supported = sys.platform == "win32"
        self._cmd_q: queue.Queue[tuple[dict[str, Any], queue.Queue[LocalAudioDeckState]]] = queue.Queue()
        self._current_media_id: str | None = None
        self._current_path: str | None = None
        self._duration_ms: int = 0
        self._is_open: bool = False
        self._worker: threading.Thread | None = None
        if self._supported:
            self._worker = threading.Thread(target=self._run_loop, name="aivs-local-audio-deck", daemon=True)
            self._worker.start()

    def _mci(self, cmd: str) -> tuple[int, str]:
        winmm = ctypes.windll.winmm
        buf = ctypes.create_unicode_buffer(512)
        err = winmm.mciSendStringW(cmd, buf, 511, 0)
        if err != 0:
            ebuf = ctypes.create_unicode_buffer(512)
            winmm.mciGetErrorStringW(err, ebuf, 511)
            return err, ebuf.value
        return 0, buf.value

    def _close_device(self) -> None:
        if self._is_open:
            self._mci(f"stop {self.ALIAS}")
            self._mci(f"close {self.ALIAS}")
            self._is_open = False
        self._current_media_id = None
        self._current_path = None
        self._duration_ms = 0

    def _open_if_needed(self, media_id: str, file_path: str) -> tuple[bool, str]:
        if self._is_open and self._current_media_id == media_id and self._current_path == file_path:
            return True, ""
        self._close_device()
        err, msg = self._mci(f'open "{file_path}" type mpegvideo alias {self.ALIAS}')
        if err != 0:
            return False, f"打开音频设备失败 ({err}): {msg}"
        self._mci(f"set {self.ALIAS} time format milliseconds")
        err_len, len_s = self._mci(f"status {self.ALIAS} length")
        self._duration_ms = int(len_s) if err_len == 0 and len_s.isdigit() else 0
        self._current_media_id = media_id
        self._current_path = file_path
        self._is_open = True
        return True, ""

    def _query_state(self, message: str = "") -> LocalAudioDeckState:
        if not self._is_open:
            return LocalAudioDeckState(
                supported=self._supported,
                state="stopped",
                media_id=None,
                file_path=None,
                position_ms=0,
                duration_ms=0,
                message=message,
            )
        err_m, mode_s = self._mci(f"status {self.ALIAS} mode")
        err_p, pos_s = self._mci(f"status {self.ALIAS} position")
        pos_ms = int(pos_s) if err_p == 0 and pos_s.isdigit() else 0
        mode_low = mode_s.strip().lower() if err_m == 0 else "stopped"
        if mode_low == "playing":
            st: Literal["playing", "paused", "stopped"] = "playing"
        elif mode_low == "paused":
            st = "paused"
        else:
            st = "stopped"
            if self._duration_ms > 0 and pos_ms >= self._duration_ms - 50:
                pos_ms = self._duration_ms
        return LocalAudioDeckState(
            supported=True,
            state=st,
            media_id=self._current_media_id,
            file_path=self._current_path,
            position_ms=pos_ms,
            duration_ms=self._duration_ms,
            message=message,
        )

    def _handle_command(self, cmd: dict[str, Any]) -> LocalAudioDeckState:
        action: DeckAction = cmd["action"]
        media_id: str | None = cmd.get("media_id")
        file_path: str | None = cmd.get("file_path")
        pos_ms: int | None = cmd.get("position_ms")

        if action == "status":
            return self._query_state()

        if action == "stop":
            self._close_device()
            return self._query_state("已停止播放并归零")

        if action == "pause":
            if not self._is_open:
                return self._query_state("当前无活动音频")
            self._mci(f"pause {self.ALIAS}")
            return self._query_state("已暂停播放")

        if action == "resume":
            if media_id and file_path and (not self._is_open or self._current_media_id != media_id):
                ok, err_msg = self._open_if_needed(media_id, file_path)
                if not ok:
                    return LocalAudioDeckState(supported=True, state="stopped", message=err_msg)
                start_at = max(0, min(self._duration_ms, int(pos_ms or 0)))
                self._mci(f"play {self.ALIAS} from {start_at}")
                return self._query_state("已从断点恢复播放")
            if not self._is_open:
                return self._query_state("无待恢复音频")
            cur = self._query_state()
            if cur.state == "paused":
                self._mci(f"resume {self.ALIAS}")
            elif cur.state == "stopped":
                start_at = 0 if (self._duration_ms > 0 and cur.position_ms >= self._duration_ms - 100) else cur.position_ms
                self._mci(f"play {self.ALIAS} from {start_at}")
            return self._query_state("已继续播放")

        if action == "play":
            if not media_id or not file_path:
                return self._query_state("缺少 media_id 或文件路径")
            same_track = self._is_open and self._current_media_id == media_id and self._current_path == file_path
            ok, err_msg = self._open_if_needed(media_id, file_path)
            if not ok:
                return LocalAudioDeckState(supported=True, state="stopped", message=err_msg)
            if pos_ms is not None:
                target_ms = max(0, min(max(0, self._duration_ms - 50), int(pos_ms)))
                self._mci(f"play {self.ALIAS} from {target_ms}")
            elif same_track:
                cur = self._query_state()
                if cur.state == "paused":
                    self._mci(f"resume {self.ALIAS}")
                else:
                    start_at = 0 if (self._duration_ms > 0 and cur.position_ms >= self._duration_ms - 100) else cur.position_ms
                    self._mci(f"play {self.ALIAS} from {start_at}")
            else:
                self._mci(f"play {self.ALIAS} from 0")
            return self._query_state("正在通过本机物理声卡播放")

        if action == "seek":
            if media_id and file_path:
                ok, err_msg = self._open_if_needed(media_id, file_path)
                if not ok:
                    return LocalAudioDeckState(supported=True, state="stopped", message=err_msg)
            if not self._is_open:
                return self._query_state("请先加载音频")
            was_playing = self._query_state().state == "playing"
            target_ms = max(0, min(max(0, self._duration_ms - 50), int(pos_ms or 0)))
            auto_play = bool(cmd.get("auto_play", was_playing))
            if auto_play:
                self._mci(f"play {self.ALIAS} from {target_ms}")
            else:
                self._mci(f"seek {self.ALIAS} to {target_ms}")
                self._mci(f"pause {self.ALIAS}")
            return self._query_state(f"已跳转至 {target_ms / 1000.0:.1f}s")

        return self._query_state()

    def _run_loop(self) -> None:
        while True:
            cmd, reply_q = self._cmd_q.get()
            try:
                res = self._handle_command(cmd)
            except Exception as exc:
                res = LocalAudioDeckState(supported=self._supported, state="stopped", message=str(exc))
            reply_q.put(res)

    def dispatch(
        self,
        action: DeckAction,
        *,
        media_id: str | None = None,
        file_path: str | None = None,
        position_ms: int | None = None,
        auto_play: bool | None = None,
    ) -> LocalAudioDeckState:
        if not self._supported:
            return LocalAudioDeckState(
                supported=False,
                state="stopped",
                message="当前非 Windows 桌面环境，请下载 WAV 或在系统浏览器中播放。",
            )
        reply_q: queue.Queue[LocalAudioDeckState] = queue.Queue(maxsize=1)
        payload: dict[str, Any] = {
            "action": action,
            "media_id": media_id,
            "file_path": file_path,
            "position_ms": position_ms,
        }
        if auto_play is not None:
            payload["auto_play"] = auto_play
        self._cmd_q.put((payload, reply_q))
        return reply_q.get(timeout=5.0)


_GLOBAL_LOCAL_AUDIO_DECK = LocalAudioDeck()


def get_local_audio_deck() -> LocalAudioDeck:
    return _GLOBAL_LOCAL_AUDIO_DECK

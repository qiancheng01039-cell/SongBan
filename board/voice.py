"""专注时在板端识别唤醒词，唤醒或点按后优先连接 o5。"""
import base64
import json
import queue
import re
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from map_network import MAP_HOST, map_socket
from voice_tools import session_payload, tool_result
from wake import keyword_reader

MODELS = {"o5": "minicpm-o5-realtime", "o4.5": "MiniCPM-o-4.5-Realtime"}
SILENCE_SECONDS = 60
SYSTEM = """你是松伴，正在陪一名大学生学习。用一句简短的自然中文回答。
仅描述眼前可确认的行为，不推断身份、健康或作业完成情况。对方可以改口。
如果对方明确希望合书后提醒，复述“合书再提醒，最晚三分钟，请点确认”。
如果仅想延后，复述“三分钟后提醒，请点确认”。需要用户点按才生效，不能声称已设置。"""


@contextmanager
def realtime(model, key):
    from websockets.sync.client import connect
    url = f"wss://{MAP_HOST}/v1/realtime?mode=video&model={MODELS[model]}"
    with map_socket() as sock, connect(
        url, sock=sock, server_hostname=MAP_HOST, additional_headers={"Authorization": "Bearer " + key},
        open_timeout=6, close_timeout=1, max_size=1500000, proxy=None
    ) as ws:
        yield ws


def proposal(text):
    if re.search(r"取消|别提醒|不用|不再|不要", text):
        return ""
    if re.search(r"合[上起]?书.{0,8}提醒", text):
        return "book"
    if re.search(r"[三3]分钟.{0,5}提醒", text):
        return "later"
    return ""


def output(event):
    kind = event.get("type")
    if kind == "response.output.delta":
        kind = event.get("kind")
    if kind in ("audio", "response.output_audio.delta", "response.spoken.delta"):
        raw = base64.b64decode(event.get("audio") or event.get("delta", ""), validate=True)
        if not raw or len(raw) % 4 or len(raw) > 960000:
            raise ValueError("bad audio")
        return "audio", raw
    if kind in ("text", "response.output_text.delta"):
        return "text", event.get("text") or event.get("delta", "")
    if kind in ("error", "session.closed"):
        raise ConnectionError()
    return kind, None


def input_message(model, index, pcm, jpeg):
    audio = base64.b64encode(pcm).decode("ascii")
    data = {"video_frames": [base64.b64encode(jpeg).decode("ascii")]}
    if model == "o5":
        data.update(input_id=f"unit_{index:06d}", sample_rate=16000, audio_base64=audio)
    else:
        data["audio"] = audio
    return json.dumps({"type": "input.append", "input": data})


class SpeechTimer:
    """16 kHz 单声道 PCM，每 20 毫秒判断一次，过滤短脉冲和本机播放声。"""
    def __init__(self, vad, now):
        self.vad = vad
        self.last_speech = now
        self.heard = False
        self.voiced = 0
        self.pending = bytearray()

    def expired(self, pcm, now, playing):
        if playing:
            self.voiced = 0
            self.pending.clear()
        else:
            self.pending.extend(pcm)
            while len(self.pending) >= 640:
                speech = self.vad.is_speech(bytes(self.pending[:640]), 16000)
                del self.pending[:640]
                self.voiced = self.voiced + 1 if speech else 0
                if self.voiced >= 6:
                    self.last_speech = now
                    self.heard = True
        return now - self.last_speech >= SILENCE_SECONDS


class Voice:
    def __init__(self, observer):
        self.observer = observer
        self.device = observer.device
        self.stop = observer.stopped
        self.interrupt = threading.Event()
        self.interrupt.set()
        self.audio = queue.Queue(maxsize=16)
        self.requested = None
        self.playing_until = 0
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.speaker = threading.Thread(target=self.play, daemon=True)
        self.speaker.start()
        self.worker.start()

    def toggle(self):
        with self.device.lock:
            if self.device.voice in ("connecting", "talking"):
                self.interrupt.set()
                return
            if not self.observer.key or self.device.focus.mode != "running":
                self.device.voice = "error"
                return
            self.requested = self.device.focus.generation
            self.device.voice_model = "o5"
            self.device.voice = "connecting"
            self.interrupt.clear()

    def run(self):
        # 同一个线程依次使用关键词识别器与对话录音器，避免争抢麦克风。
        retry_at = 0
        while not self.stop.wait(0.05):
            with self.device.lock:
                requested = self.requested
                self.requested = None
                generation = self.device.focus.generation
            if requested is not None:
                while not self.audio.empty():
                    try:
                        self.audio.get_nowait()
                    except queue.Empty:
                        break
                self.talk(requested)
                retry_at = time.monotonic() + 0.6
                continue
            if not self.observer.valid(generation) or not self.observer.key or time.monotonic() < retry_at:
                continue
            try:
                heard = self.listen(generation)
            except Exception as error:
                self.device.wake = "unavailable"
                print(f"[松伴] 本地唤醒暂不可用 {type(error).__name__}，可点对话", flush=True)
                retry_at = time.monotonic() + 30
                continue
            with self.device.lock:
                if heard and self.requested is None and self.observer.valid(generation):
                    print("[松伴] 收到本地唤醒词", flush=True)
                    self.toggle()

    def listen(self, generation):
        heard = False

        def on_keyword(score):
            nonlocal heard
            if score >= 0.5 and time.monotonic() >= self.playing_until:
                heard = True

        try:
            with keyword_reader(on_keyword) as read:
                if not self.observer.valid(generation) or self.requested is not None:
                    return False
                self.device.wake = "listening"
                print("[松伴] 本地唤醒就绪，请说「你好，松伴」", flush=True)
                while self.observer.valid(generation) and self.requested is None and not heard:
                    if read(1) < 1:
                        raise RuntimeError("唤醒词音频读取中断")
                return heard
        finally:
            self.device.wake = "off"

    def active(self, generation):
        return not self.interrupt.is_set() and self.observer.valid(generation)

    def play(self):
        from maix import audio
        player = None
        generation = None
        while not self.stop.is_set():
            local = self.device.sound.is_set()
            if local:
                self.device.sound.clear()
                if not self.device.focus.ringing:
                    continue
                with wave.open(str(Path(__file__).with_name("rest.wav")), "rb") as source:
                    pcm = source.readframes(source.getnframes())
            else:
                try:
                    generation, pcm = self.audio.get(timeout=0.05)
                except queue.Empty:
                    continue
            try:
                if player is None:
                    player = audio.Player(sample_rate=24000, channel=1, block=True)
                    player.volume(100)
                for i in range(0, len(pcm), 1920):
                    if local:
                        playing = (self.device.focus.ringing and self.device.focus.mode == "running"
                                   and self.interrupt.is_set())
                    else:
                        playing = self.active(generation)
                    if self.stop.is_set() or not playing:
                        player.reset()
                        break
                    self.playing_until = time.monotonic() + 0.4
                    player.play(pcm[i:i+1920])
            except Exception:
                self.device.voice = "error"
                player = None

    def initialize(self, ws, model, generation):
        # o5 使用带工具调用的双工 v5，o4.5 使用普通双工。
        deadline = time.monotonic() + (6 if model == "o5" else 12)
        initialized = False
        while self.active(generation):
            if time.monotonic() >= deadline:
                raise TimeoutError()
            try:
                event = json.loads(ws.recv(timeout=0.3))
            except TimeoutError:
                continue
            kind = event["type"]
            if kind == "session.queue_done" and not initialized:
                if model == "o5":
                    payload = session_payload(SYSTEM)
                else:
                    payload = {"system_prompt": SYSTEM + "\n本次只能语音交流，请说明不能写入电脑记录或设置定时提醒。"}
                ws.send(json.dumps({"type": "session.init", "payload": payload}))
                initialized = True
            elif kind == "session.created":
                return self.active(generation)
            elif kind in ("error", "session.closed"):
                raise ConnectionError()
        return False

    def talk(self, generation):
        try:
            for model in MODELS:
                with self.device.lock:
                    if not self.active(generation) or not self.observer.key:
                        return
                    self.device.voice_model = model
                    self.device.voice = "connecting"
                connected = False
                try:
                    with realtime(model, self.observer.key) as ws:
                        if not self.initialize(ws, model, generation):
                            return
                        connected = True
                        print(f"[松伴] {model} 音视频会话已建立", flush=True)
                        self.stream(ws, generation)
                        ws.send(json.dumps({"type": "session.close"}))
                    return
                except Exception as error:
                    if not self.active(generation):
                        return
                    if connected or model == "o4.5":
                        self.device.voice = "error"
                        print(f"[松伴] {model} 对话失败 {type(error).__name__}", flush=True)
                        return
                    print(f"[松伴] o5 建连失败 {type(error).__name__}，切换 o4.5", flush=True)
        finally:
            self.interrupt.set()
            with self.device.lock:
                self.device.voice_model = ""
                if self.device.voice != "error":
                    self.device.voice = "idle"

    def stream(self, ws, generation):
        import numpy as np
        import webrtcvad
        from maix import audio
        timer = SpeechTimer(webrtcvad.Vad(2), time.monotonic())
        recorder = audio.Recorder(sample_rate=16000, channel=1, block=True)
        self.device.voice = "talking"
        samples, reply = bytearray(), ""
        model = self.device.voice_model
        conversation = uuid4().hex
        index = 0
        try:
            while self.active(generation):
                chunk = bytes(recorder.record(40))
                now = time.monotonic()
                if timer.expired(chunk, now, now < self.playing_until):
                    print("[松伴] 连续 60 秒未检测到说话，结束对话", flush=True)
                    return
                samples.extend(chunk)
                if len(samples) >= 32000:
                    pcm = np.frombuffer(bytes(samples[:32000]), dtype="<i2").astype("<f4") / 32768
                    del samples[:32000]
                    frame = self.observer.latest
                    if frame and frame[0] == generation and time.monotonic() - frame[1] < 3 and self.active(generation):
                        ws.send(input_message(model, index, pcm.tobytes(), frame[2]))
                        index += 1
                for _ in range(16):
                    try:
                        event = json.loads(ws.recv(timeout=0.001))
                    except TimeoutError:
                        break
                    if not self.active(generation):
                        break
                    if event.get("type") == "response.tool_call.done" and model == "o5":
                        # 仅允许近期有人声的指令。即使拒绝也要返回结果，以免会话卡住。
                        recent = timer.heard and now - timer.last_speech <= 15
                        result = tool_result(self.device, generation, conversation, event, heard=recent)
                        ws.send(json.dumps(result, ensure_ascii=False))
                        continue
                    if event.get("type") == "response.spoken.delta":
                        text = "".join(step["text"] for step in event.get("steps", []) if step.get("kind") == "text")
                        if text:
                            reply = (reply + text)[-200:]
                        if not event.get("audio"):
                            continue
                    if event.get("type") == "response.spoken.end":
                        if event.get("reason") == "turn_eos":
                            text = event.get("full_text") or ""
                            with self.device.lock:
                                if self.active(generation) and self.device.focus.ringing:
                                    self.device.focus.proposal = proposal(text if len(text) >= len(reply) else reply)
                            reply = ""
                        continue
                    kind, value = output(event)
                    if kind == "text":
                        reply = (reply + value)[-200:]
                        with self.device.lock:
                            if self.active(generation) and self.device.focus.ringing:
                                self.device.focus.proposal = proposal(reply)
                    elif kind == "audio":
                        pcm = np.clip(np.frombuffer(value, dtype="<f4"), -1, 1)
                        chunk = (generation, (pcm * 32767).astype("<i2").tobytes())
                        while self.active(generation):
                            try:
                                self.audio.put(chunk, timeout=0.05)
                                break
                            except queue.Full:
                                if not self.speaker.is_alive():
                                    raise RuntimeError("音频播放已停止")
                    elif kind in ("response.done", "listen", "response.listen"):
                        reply = ""
        finally:
            recorder.finish()

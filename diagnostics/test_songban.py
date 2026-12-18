import base64
import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
from device import Device, Handler, LocalServer, TTL
from focus import Focus, UNKNOWN
from main import main
import map_network
from map_network import _resolve
from panel import CameraFeed, _marker_info, busy, controls, open_touch, run
from vision import Observer, classify, decode, failure_reason
from voice import SpeechTimer, Voice, input_message, proposal, output
from voice_tools import tool_result

READ = ("sitting", "reading", "open")
CLOSED = ("sitting", "reading", "closed")
UP = ("standing", "unknown", "unknown")


class TestLaunch(unittest.TestCase):
    def test_desktop_and_terminal_launch(self):
        for argv, port in [([""], 8765), ([], 8765), (["--port", "8770"], 8770)]:
            with self.subTest(argv=argv), patch("main.os.umask"), patch.object(Path, "mkdir"), patch("panel.run") as run:
                main(argv)
                run.assert_called_once_with(Path("/root/.local/share/songban"), port)

    def test_unknown_arguments_still_fail(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as error:
            main(["--prto", "8770"])
        self.assertEqual(error.exception.code, 2)

    def test_touch_retries_when_switching_apps(self):
        touch = Mock()
        handle = object()
        touch.TouchScreen.side_effect = [RuntimeError("Can't find touch screen device"), handle]
        with patch("panel.time.sleep"):
            self.assertIs(open_touch(touch), handle)

    def test_pairing_server_starts_without_hostname_lookup(self):
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected DNS lookup")):
            with LocalServer(("127.0.0.1", 0), Handler) as server:
                self.assertEqual(server.server_name, "127.0.0.1")
                self.assertEqual(server.server_port, server.socket.getsockname()[1])
                self.assertGreater(server.server_port, 0)

    def test_preview_skips_hotspot_suffix_only_in_maixvision(self):
        for mode, expected in [("1", ""), ("0", "mshome.net")]:
            with self.subTest(mode=mode), patch.dict(os.environ, MAIXVISION=mode, LOCALDOMAIN="mshome.net"):
                with patch.dict(sys.modules, maix=Mock()), patch("builtins.print"):
                    with patch("panel.busy", side_effect=FileExistsError), self.assertRaises(FileExistsError):
                        run(Path("."), 0)
                self.assertEqual(os.environ["LOCALDOMAIN"], expected)

    def test_only_use_fallback_after_dns_timeout(self):
        with patch("map_network.subprocess.run") as run:
            run.return_value.stdout = b"1.2.3.4 STREAM api.modelbest.cn\n"
            self.assertEqual(_resolve(), "1.2.3.4")
            self.assertEqual(run.call_count, 1)
            run.side_effect = [subprocess.TimeoutExpired("getent", 1.6),
                               Mock(stdout=b"Name: 223.5.5.5\nsite has address 1.2.3.5\n")]
            with patch("builtins.print"):
                self.assertEqual(_resolve(), "1.2.3.5")
            run.side_effect = [subprocess.CalledProcessError(2, "getent"),
                               subprocess.TimeoutExpired("host", 1.6),
                               Mock(stdout=b"test has address 192.168.1.1\ntest has address 1.2.3.6\n")]
            with patch("builtins.print"):
                self.assertEqual(_resolve(), "1.2.3.6")
            self.assertEqual(run.call_args.args[0][-1], "223.6.6.6")
            run.side_effect = FileNotFoundError()
            with self.assertRaises(socket.gaierror):
                _resolve()

    def test_refresh_in_background_with_hard_expiry_and_failed_connection(self):
        with patch.multiple(map_network, _address="", _expires=0, _stale_until=0, _refreshing=False), \
                patch("map_network.time.monotonic", return_value=0) as clock, \
                patch("map_network._resolve", return_value="1.2.3.4") as resolve, \
                patch("map_network.threading.Thread") as thread:
            self.assertEqual(map_network._endpoint(), "1.2.3.4")
            clock.return_value = 61
            for _ in range(2):
                self.assertEqual(map_network._endpoint(), "1.2.3.4")
            thread.return_value.start.assert_called_once()
            resolve.assert_called_once()
            resolve.side_effect = socket.gaierror()
            with patch("builtins.print"):
                map_network._refresh("1.2.3.4")
            self.assertEqual(map_network._endpoint(), "1.2.3.4")
            clock.return_value = 301
            with self.assertRaises(socket.gaierror):
                map_network._endpoint()
            resolve.side_effect = None
            resolve.return_value = "1.2.3.5"
            with patch("map_network.socket.create_connection", side_effect=TimeoutError()):
                with self.assertRaises(TimeoutError):
                    map_network.map_socket()
            self.assertEqual(map_network._address, "")

    def test_map_timeout_stage(self):
        with patch("vision.map_socket") as dial, patch("vision._tls_context") as ssl, \
                patch("vision.http.client.HTTPSConnection") as http:
            for stage, fn in [("连接面壁", dial), ("TLS 握手", ssl.return_value.wrap_socket),
                              ("发送画面", http.return_value.request),
                              ("等待模型响应", http.return_value.getresponse)]:
                fn.side_effect = socket.timeout()
                with self.assertRaises(TimeoutError) as caught:
                    classify("test", [b"test"], "model")
                self.assertEqual(failure_reason(caught.exception), stage + "超时")
                fn.side_effect = None


class TestCameraFeed(unittest.TestCase):
    def test_wait_for_frame_without_blocking_other_threads(self):
        camera = Mock()
        frame = object()
        camera.read.side_effect = [None, RuntimeError("Buffer empty: read camera failed"), frame]
        feed = CameraFeed(camera)
        with patch("panel.time.sleep") as wait:
            self.assertIs(feed.read(), frame)
            self.assertEqual(wait.call_count, 2)
            camera.read.assert_called_with(block=False)
        self.assertIsNone(feed.empty_since)

    def test_owner_receipt_after_forced_maixvision_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            marker, receipt = folder / "busy", folder / "busy.owner"
            with patch("panel.BUSY", marker), patch("panel._owner_exited", return_value=True) as exited:
                marker.write_text("111")
                with self.assertRaises(FileExistsError), busy(folder):
                    self.fail("missing owner record")
                receipt.write_text(_marker_info())
                marker.write_text("222")
                with self.assertRaises(FileExistsError), busy(folder):
                    self.fail("marker was replaced")
                receipt.write_text(_marker_info())
                exited.return_value = False
                with self.assertRaises(FileExistsError), busy(folder):
                    self.fail("owner still running")
                exited.return_value = True
                with busy(folder):
                    self.assertEqual(marker.read_text(), str(os.getpid()))
                    self.assertEqual(receipt.read_text(), _marker_info())
                self.assertFalse(marker.exists())
                self.assertFalse(receipt.exists())

    def test_transient_empty_and_unrelated_camera_failure(self):
        camera = Mock()
        frame = object()
        camera.read.side_effect = [RuntimeError(": Buffer empty: read camera failed"), None,
                                   frame, RuntimeError("open camera failed")]
        feed = CameraFeed(camera, polls=1)
        with patch("builtins.print"):
            self.assertIsNone(feed.read())
            self.assertIsNone(feed.read())
            self.assertIs(feed.read(), frame)
            with self.assertRaisesRegex(RuntimeError, "open camera failed"):
                feed.read()
        camera.close.assert_not_called()
        self.assertFalse(feed.offline)

    def test_reopen_backoff_and_recovery(self):
        camera = Mock()
        frame = object()
        camera.read.side_effect = [None, None, frame]
        camera.open.side_effect = [RuntimeError("busy"), None]
        camera.is_opened.side_effect = [False, False, True]
        feed = CameraFeed(camera, polls=1)
        with patch("panel.time.monotonic") as clock, patch("builtins.print"):
            for now in (0, 1, 2, 3):
                clock.return_value = now
                self.assertIsNone(feed.read())
                self.assertEqual(feed.offline, now >= 1)
            camera.open.assert_called_once()
            clock.return_value = 4
            self.assertIs(feed.read(), frame)
        self.assertFalse(feed.offline)
        self.assertEqual(camera.open.call_count, 2)


class TestVoice(unittest.TestCase):
    def setUp(self):
        observer = Mock(key="test", stopped=threading.Event())
        observer.valid.return_value = True
        self.device = observer.device
        self.device.lock = threading.RLock()
        self.device.sound = threading.Event()
        self.device.focus.mode = "running"
        with patch("voice.threading.Thread"):
            self.voice = Voice(observer)
        self.voice.interrupt.clear()
        self.ws = Mock()
        self.ws.recv.side_effect = ['{"type":"session.queue_done"}', '{"type":"session.created"}']
        self.voice.stream = Mock()

    def test_prefer_o5(self):
        with patch("voice.realtime", return_value=nullcontext(self.ws)) as connect:
            self.voice.talk(1)
        connect.assert_called_once_with("o5", "test")
        self.voice.stream.assert_called_once_with(self.ws, 1)
        init = json.loads(self.ws.send.call_args_list[0].args[0])["payload"]
        self.assertTrue(init["generate_audio"])
        self.assertTrue(init["fc_duplex"])
        self.assertEqual(init["protocol_version"], "5")
        self.assertEqual([t["function"]["name"] for t in init["system"]["tools"]], ["set_reminder", "save_record"])
        chunk = json.loads(input_message("o5", 2, b"pcm", b"jpeg"))["input"]
        self.assertEqual(chunk["input_id"], "unit_000002")
        self.assertEqual(chunk["sample_rate"], 16000)
        self.assertEqual(base64.b64decode(chunk["audio_base64"]), b"pcm")
        self.assertEqual(self.device.voice, "idle")
        self.assertEqual(self.device.voice_model, "")

    def test_switch_once_after_queue_timeout(self):
        waiting = Mock()
        waiting.recv.side_effect = TimeoutError()
        with patch("voice.realtime", side_effect=[nullcontext(waiting), nullcontext(self.ws)]) as connect:
            with patch("voice.time.monotonic", side_effect=[0, 1, 7, 8, 9, 10]):
                self.voice.talk(1)
        self.assertEqual([call.args[0] for call in connect.call_args_list], ["o5", "o4.5"])
        self.voice.stream.assert_called_once_with(self.ws, 1)
        self.assertNotIn("fc_duplex", json.loads(self.ws.send.call_args_list[0].args[0])["payload"])
        self.assertIn("audio", json.loads(input_message("o4.5", 1, b"pcm", b"jpeg"))["input"])

    def test_silence_ignores_local_playback_and_resets_on_speech(self):
        vad = Mock()
        vad.is_speech.return_value = True
        timer = SpeechTimer(vad, 0)
        self.assertFalse(timer.expired(bytes(640 * 6), 45, False))
        self.assertTrue(timer.heard)
        self.assertFalse(timer.expired(bytes(640 * 8), 80, True))
        vad.is_speech.return_value = False
        self.assertFalse(timer.expired(bytes(640), 104, False))
        self.assertTrue(timer.expired(bytes(640), 105, False))

    def test_local_wake_before_connect(self):
        lib = Mock()
        lib.ms_asr_init.return_value = lib.ms_asr_decoder_cfg.return_value = 0
        def recognize(count):
            callback = lib.ms_asr_decoder_cfg.call_args.args[1]
            callback((ctypes.c_float * 2)(0.86, 0.1), 2)
            return 1
        lib.ms_asr_run.side_effect = recognize
        with patch("wake._library", return_value=lib), patch("voice.realtime") as connect:
            self.assertTrue(self.voice.listen(1))
            connect.assert_not_called()
        lib.ms_asr_deinit.assert_called_once()
        self.assertEqual(self.device.wake, "off")

    def test_wake_releases_microphone_on_failed_setup_and_pending_talk(self):
        lib = Mock()
        lib.ms_asr_init.return_value = 0
        lib.ms_asr_decoder_cfg.return_value = -1
        with patch("wake._library", return_value=lib):
            with self.assertRaises(RuntimeError):
                self.voice.listen(1)
            lib.ms_asr_decoder_cfg.return_value = 0
            self.voice.requested = 1
            self.assertFalse(self.voice.listen(1))
        lib.ms_asr_run.assert_not_called()
        self.assertEqual(lib.ms_asr_deinit.call_count, 2)
        self.assertEqual(self.device.wake, "off")

    def test_wake_silence_rearm_and_pause(self):
        maix = Mock()
        lib = Mock()
        lib.ms_asr_init.return_value = lib.ms_asr_decoder_cfg.return_value = 0
        self.device.focus.generation = 1
        self.device.voice = "idle"
        self.voice.observer.valid.side_effect = lambda g: self.device.focus.mode == "running" and g == 1
        self.voice.observer.latest = None
        del self.voice.stream  # 测试实际录音循环，只替换音频、时钟和网络
        now = [1.0]
        def listen(count):
            self.assertEqual(self.device.voice, "idle")
            self.assertEqual(self.device.wake, "listening")
            if lib.ms_asr_run.call_count == 3:
                self.device.focus.mode = "paused"
            lib.ms_asr_decoder_cfg.call_args.args[1]((ctypes.c_float * 2)(0.85, 0), 2)
            return 1
        def silence(ms):
            now[0] += 60
            return bytes(ms * 32)
        def wait(delay):
            now[0] += 1
            return self.voice.stop.wait.call_count >= 8
        lib.ms_asr_run.side_effect = listen
        recorder = maix.audio.Recorder.return_value
        recorder.record.side_effect = silence
        self.ws.recv.side_effect = ['{"type":"session.created"}'] * 2
        with patch.dict(sys.modules, maix=maix, webrtcvad=Mock()), patch("wake._library", return_value=lib), \
                patch("voice.time.monotonic", side_effect=lambda: now[0]), \
                patch.object(self.voice.stop, "wait", side_effect=wait), \
                patch("voice.realtime", return_value=nullcontext(self.ws)) as connect:
            self.voice.run()
        self.assertEqual(lib.ms_asr_run.call_count, 3)
        self.assertEqual(lib.ms_asr_deinit.call_count, 3)
        self.assertEqual([call.args[0] for call in connect.call_args_list], ["o5", "o5"])
        self.assertEqual(recorder.finish.call_count, 2)
        self.assertIsNone(self.voice.requested)
        self.assertEqual(self.device.wake, "off")

    def test_silent_tool_rejected_and_spoken_text_spans_units(self):
        self.device.voice_model = "o5"
        self.device.focus.ringing = True
        self.voice.observer.latest = None
        maix = Mock()
        maix.audio.Recorder.return_value.record.return_value = bytes(1280)
        events = [
            dict(type="response.tool_call.done", tool_call_id="test", call=dict(
                name="save_record", arguments=dict(entries=[dict(category="note", text="测试")]))),
            dict(type="response.spoken.delta", steps=[dict(kind="text", text="合书")]),
            dict(type="response.spoken.end", reason="slot_end"),
            dict(type="response.spoken.delta", steps=[dict(kind="text", text="再提醒")]),
            dict(type="response.spoken.end", reason="turn_eos", full_text="。"),
        ]
        self.ws.recv.side_effect = [json.dumps(e) for e in events] + [TimeoutError()]
        with patch.dict(sys.modules, maix=maix, webrtcvad=Mock()), \
                patch("voice.time.monotonic", side_effect=[0, 1, 61]):
            Voice.stream(self.voice, self.ws, 1)
        self.device.save_voice_actions.assert_not_called()
        result = json.loads(self.ws.send.call_args.args[0])
        self.assertIn("未保存", result["content"])
        self.assertEqual(result["tool_call_id"], "test")
        self.assertEqual(self.device.focus.proposal, "book")

    def test_connection_refused_and_fallback_unavailable(self):
        self.ws.recv.side_effect = ['{"type":"error"}']
        with patch("voice.realtime", side_effect=[ConnectionRefusedError(), nullcontext(self.ws)]) as connect:
            self.voice.talk(1)
        self.assertEqual(connect.call_count, 2)
        self.voice.stream.assert_not_called()
        self.assertEqual(self.device.voice, "error")

    def test_stop_during_handshake_cancels_fallback(self):
        def stop(timeout):
            self.voice.interrupt.set()
            return '{"type":"session.closed"}'
        self.ws.recv.side_effect = stop
        with patch("voice.realtime", return_value=nullcontext(self.ws)) as connect:
            self.voice.talk(1)
        self.assertEqual(connect.call_count, 1)
        self.voice.stream.assert_not_called()
        self.assertEqual(self.device.voice, "idle")

    def test_established_session_never_reopens_microphone(self):
        self.voice.stream.side_effect = ConnectionError()
        with patch("voice.realtime", return_value=nullcontext(self.ws)) as connect:
            self.voice.talk(1)
        self.assertEqual(connect.call_count, 1)
        self.assertEqual(self.device.voice, "error")

    def test_speaker_volume_for_both_audio_sources(self):
        for reminder in (False, True):
            with self.subTest(reminder=reminder), patch.dict(sys.modules, maix=Mock()):
                player = sys.modules["maix"].audio.Player.return_value
                self.voice.stop.clear()
                player.play.side_effect = lambda chunk: self.voice.stop.set()
                if reminder:
                    self.voice.interrupt.set()
                    self.device.focus.ringing = True
                    self.device.sound.set()
                else:
                    self.voice.audio.put((1, bytes(1920)))
                self.voice.play()
                player.volume.assert_called_once_with(100)
                player.play.assert_called_once()


class TestFocus(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.f = Focus(self.events.append)
        self.f.command("start", 0)

    def count(self, kind):
        return sum(row["kind"] == kind for row in self.events)

    def remind(self, pose=READ):
        for i in range(0, 2400, 5):
            self.f.observe(pose, i)
        self.assertFalse(self.f.ringing)
        self.f.observe(pose, 2400)
        self.assertTrue(self.f.ringing)

    def test_continuous(self):
        self.remind(UP)
        self.f.command("dismiss", 2401)
        self.f.observe(UP, 2405)
        self.assertEqual(self.count("remind"), 1)
        self.f.observe(READ, 2410)
        self.f.observe(READ, 2415)
        self.assertEqual(self.f.duration, 5)
        self.assertFalse(self.f.alerted)

    def test_elapsed_independent_of_observations(self):
        self.assertEqual(self.f.status(3)["elapsed"], 3)
        self.assertEqual(self.f.status(3)["seconds"], 0)
        self.f.observe(READ, 5)
        self.f.observe(READ, 10)
        self.f.tick(50)
        self.assertEqual(self.f.status(50)["seconds"], 5)
        self.f.command("pause", 50)
        self.assertEqual(self.f.status(70)["elapsed"], 50)
        self.f.command("resume", 70)
        self.assertEqual(self.f.status(75)["elapsed"], 55)
        self.f.command("end", 75)
        self.assertEqual(self.f.status(80)["elapsed"], 0)

    def test_book(self):
        self.remind()
        self.f.command("book", 2400)
        for t, value in enumerate([CLOSED, READ, UNKNOWN, CLOSED], 1):
            self.f.observe(value, 2400 + t * 5)
            self.assertFalse(self.f.ringing)
        self.f.observe(CLOSED, 2425)
        self.assertEqual(self.count("book_closed"), 1)
        self.assertEqual(self.count("complete"), 0)
        self.f.tick(2660)
        self.assertEqual(self.count("deadline"), 0)

    def test_book_needs_open(self):
        self.remind(CLOSED)
        self.f.command("book", 2401)
        self.f.observe(CLOSED, 2405)
        self.f.observe(CLOSED, 2410)
        self.assertFalse(self.f.ringing)
        self.f.tick(2581)
        self.f.tick(2700)
        self.assertEqual(self.count("deadline"), 1)

    def test_cancel_on_away(self):
        self.remind()
        self.f.command("later", 2401)
        for t in (2405, 2410):
            self.f.observe(("away", "unknown", "unknown"), t)
        self.f.tick(2660)
        self.assertEqual(self.count("cancel"), 1)
        self.assertEqual(self.count("deadline"), 0)
        self.assertEqual(self.f.duration, 0)

    def test_pause_offline(self):
        for t in (0, 5, 40, 45):
            self.f.observe(READ, t)
        self.assertEqual(self.f.duration, 10)
        self.f.command("pause", 46)
        self.f.observe(READ, 48)
        self.f.command("resume", 5000)
        self.f.observe(READ, 5005)
        self.f.observe(READ, 5010)
        self.assertEqual(self.f.duration, 15)
        self.f.command("end", 5011)
        self.assertEqual(sum(e["seconds"] for e in self.events), 15)

    def test_invalid_response(self):
        self.assertEqual(decode('{"pose":"sitting","activity":"reading","book":"open"}'), READ)
        with self.assertRaises(ValueError):
            decode('{"pose":"sleeping","activity":"reading","book":"open"}')
        self.assertEqual(proposal("合书再提醒，最晚三分钟"), "book")
        self.assertEqual(proposal("不要合书再提醒"), "")
        self.assertEqual(proposal("三分钟后提醒"), "later")
        chunk = base64.b64encode(bytes(4)).decode()
        for event in [dict(type="response.output_audio.delta", delta=chunk),
                      dict(type="response.output.delta", kind="audio", audio=chunk)]:
            self.assertEqual(output(event), ("audio", bytes(4)))

    def test_drink(self):
        for t in range(0, 30, 5):
            self.f.observe(("sitting", "drink", "unknown"), t)
        self.assertEqual(self.count("drink"), 1)


class TestStore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.dict(os.environ, MODELBEST_API_KEY=""):
            self.device = Device(Path(tmp.name))
        self.addCleanup(self.device.db.close)
        self.code = self.device.code
        self.token = self.device.pair(self.code)["token"]

    def configure(self, key="example-test-value"):
        return self.device.request("/v1/map-key", self.token, {
            "device": self.device.device, "op": "save", "key": key
        })

    def test_key_configuration(self):
        self.assertEqual(self.device.status()["mapKey"], "missing")
        self.assertNotIn("start", dict(controls(self.device.status(), None)).values())
        with self.assertRaises(ValueError):
            self.device.control("start")
        with self.assertRaises(PermissionError):
            self.device.request("/v1/map-key", "", {})
        with self.assertRaises(ValueError):
            self.device.request("/v1/map-key", self.token, {"device": "other", "op": "save", "key": "wrong"})
        self.assertFalse(self.device.linked_key_path.exists())
        self.assertEqual(self.configure(), {"device": self.device.device, "mapKey": "paired"})
        self.assertIn("start", dict(controls(self.device.status(), None)).values())
        for invalid in ["", None, "bad key", "bad\nkey", "x" * 513]:
            with self.assertRaises(ValueError):
                self.configure(invalid)
        self.assertEqual(self.device.linked_key_path.read_text(), "example-test-value")
        view = self.device.request("/v1/sync", self.token, {"after": 0})
        self.assertNotIn("example-test-value", repr(view))
        self.assertEqual(view["events"], [])
        self.device.control("start")
        with self.assertRaises(ValueError):
            self.configure("replacement")
        self.device.control("end")
        self.configure("replacement")
        self.assertEqual(self.device.map_key, "replacement")
        self.device.request("/v1/map-key", self.token, {"device": self.device.device, "op": "clear"})
        self.assertFalse(self.device.linked_key_path.exists())
        self.assertFalse(self.device.map_key)

    def test_key_revocation(self):
        self.configure()
        self.device.control("start")
        self.device.request("/v1/forget", self.token, {})
        self.assertEqual(self.device.focus.mode, "paused")
        self.assertFalse(self.device.linked_key_path.exists())
        self.device.control("end")
        self.token = self.device.pair(self.device.code)["token"]
        self.configure()
        self.device.issue_code()
        self.device.pair(self.device.code)
        self.assertFalse(self.device.map_key)
        with self.assertRaises(PermissionError):
            self.configure()

    def test_slow_dns_error_and_recovery(self):
        self.configure()
        self.device.control("start")
        stop = threading.Event()
        observer = Observer(self.device, stop)
        frame = Mock()
        frame.to_jpeg.return_value.to_bytes.return_value = b"synthetic"
        try:
            started = time.monotonic()
            with patch("vision.time") as clock, patch("vision.classify") as classify, patch("builtins.print"):
                clock.monotonic.side_effect = [started, started + 40, started + 41, started + 42]
                classify.side_effect = [socket.gaierror(), READ]
                observer.sample(frame, started, False)
                self.wait_vision("offline")
                self.assertEqual(self.device.status()["visionError"], "域名解析失败")
                self.device.control("pause")
                self.device.control("resume")
                observer.sample(frame, started + 41, False)
                self.wait_vision("online")
                self.assertEqual(self.device.status()["visionError"], "")
        finally:
            stop.set()
            observer.thread.join(2)

    def test_camera_outage_discards_stale_results_but_keeps_session(self):
        self.configure()
        self.device.control("start")
        focus = self.device.focus
        stop = threading.Event()
        with patch("vision.threading.Thread"):
            observer = Observer(self.device, stop)
        focus.observe(READ, 10)
        focus.observe(READ, 15)
        observer.latest = (focus.generation, 16, b"old")
        observer.camera_changed(True, 17)
        self.assertIsNone(observer.latest)
        self.assertEqual(self.device.status()["vision"], "offline")
        self.assertTrue(observer.valid(focus.generation))
        observer.camera_changed(False, 20)
        self.assertFalse(observer.valid(focus.generation, 16))
        self.assertTrue(observer.valid(focus.generation, 20))
        self.assertEqual(self.device.status()["vision"], "waiting")
        focus.observe(READ, 20)
        self.assertEqual(focus.duration, 5)
        focus.observe(READ, 25)
        self.assertEqual(focus.duration, 10)

    def test_voice_sync_idempotent_and_separate_from_focus(self):
        self.configure()
        self.device.control("start")
        gen = self.device.focus.generation
        reminder = dict(tool_call_id="1", call=dict(name="set_reminder", arguments={"minutes": 10, "text": "休息"}))
        meal = dict(category="meal", text="牛肉面")
        water = dict(category="water", text="喝水300毫升")
        record = dict(tool_call_id="2", call=dict(name="save_record", arguments=dict(entries=[meal, water, meal])))
        for event in (reminder, reminder, record, record):
            tool_result(self.device, gen, "a", event, heard=True)
        conflict = dict(record, tool_call_id="1")
        self.assertIn("未保存", tool_result(self.device, gen, "a", conflict, heard=True)["content"])
        body = dict(after=0, voiceAfter=0)
        self.device.control("end")
        tool_result(self.device, gen, "b", reminder, heard=True)
        data = self.device.request("/v1/sync", self.token, body)
        self.assertEqual([e["kind"] for e in data["events"]], ["start", "end"])
        self.assertEqual([e["category"] for e in data["voiceActions"]], ["reminder", "meal", "water"])
        self.assertEqual(data["voiceActions"][0]["minutes"], 10)
        body["voiceAfter"] = data["voiceActions"][-1]["seq"]
        self.assertEqual(self.device.request("/v1/sync", self.token, body)["voiceActions"], [])
        self.assertEqual(self.device.request("/v1/sync", self.token, {"after": 0})["voiceActions"], [])

    def test_invalid_tool_cannot_write_record(self):
        self.configure()
        self.device.control("start")
        for minutes in [-1, 0, True, 1.2, 1441]:
            event = dict(tool_call_id="bad", call=dict(name="set_reminder", arguments=dict(minutes=minutes, text="休息")))
            result = tool_result(self.device, self.device.focus.generation, "a", event, heard=True)
            self.assertIn("未保存", result["content"])
        entries = [dict(category="meal", text="午饭"), dict(category="reminder", text="无效类别")]
        event = dict(tool_call_id="invalid", call=dict(name="save_record", arguments=dict(entries=entries)))
        result = tool_result(self.device, self.device.focus.generation, "a", event, heard=True)
        self.assertIn("未保存", result["content"])
        self.assertEqual(self.device.db.execute("select count(*) from voice_actions").fetchone()[0], 0)

    def wait_vision(self, expected):
        deadline = time.monotonic() + 2
        while self.device.status()["vision"] != expected and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(self.device.status()["vision"], expected)

    def test_local_and_simulated_keys(self):
        for simulated in [True, False]:
            with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MODELBEST_API_KEY="local-test"):
                device = Device(Path(tmp), simulated=simulated)
                try:
                    token = device.pair(device.code)["token"]
                    with self.assertRaises(ValueError):
                        device.request("/v1/map-key", token, {"device": device.device, "op": "save", "key": "test"})
                    self.assertEqual(device.map_key, "" if simulated else "local-test")
                finally:
                    device.db.close()

    def test_pair(self):
        with self.assertRaises(PermissionError):
            self.device.pair(self.code)
        with self.assertRaises(PermissionError):
            self.device.request("/v1/sync", "", {"after": 0})
        self.device.request("/v1/forget", self.token, {})
        with self.assertRaises(PermissionError):
            self.device.request("/v1/sync", self.token, {"after": 0})

    def test_retention_and_idempotent(self):
        self.configure()
        start = dict(op="start", task="test", id=str(uuid4()), session="", after=0)
        def sync(body):
            return self.device.request("/v1/sync", self.token, body)
        self.assertEqual(sync(start)["events"], sync(start)["events"])
        self.device.db.execute("UPDATE events SET ts=?", (int((time.time() - TTL - 1) * 1000),))
        self.device.cleanup()
        self.assertEqual(sync(dict(after=0))["events"], [])
        self.assertEqual(sync(dict(after=0))["high"], 1)
        self.device.control("end")
        self.assertEqual(sync(dict(after=1))["events"][0]["seq"], 2)

    def test_old_session(self):
        self.configure()
        self.device.control("start")
        with self.assertRaises(ValueError):
            self.device.request("/v1/sync", self.token, dict(op="end", id=str(uuid4()), after=0, session=""))
        self.assertEqual(self.device.status()["mode"], "running")

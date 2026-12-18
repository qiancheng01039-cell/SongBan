import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import preview_30fps as bench


def sample(t, busy=20):
    cpu = {"cpu": (200*t, (180-busy)*t), "cpu0": (100*t, (100-busy)*t), "cpu1": (100*t, 80*t)}
    return t, cpu, 255, 321, 38


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.frames = [(i+0.5)/30 for i in range(300)]
        self.stats = [sample(i) for i in range(11)]

    def test_smooth(self):
        result = bench.summarize(self.frames, self.stats, 10, 0)
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["p95_gap_ms"], 33.33)
        self.assertEqual(result["min_1s_fps"], 30)

    def test_missing_frames_even_with_good_average(self):
        del self.frames[90:95]
        result = bench.summarize(self.frames, self.stats, 10, 0)
        self.assertGreater(result["submitted_fps"], 29)
        self.assertEqual(set(result["failed"]), {"min_1s_fps", "no_100ms_stall"})

    def test_frozen_preview_and_incomplete_telemetry(self):
        result = bench.summarize([], self.stats[:4], 10, 1)
        self.assertFalse(result["sample_timing_ok"])
        self.assertEqual(result["min_1s_fps"], 0)
        self.assertIn("no_io_errors", result["failed"])
        self.assertIn("cpu_5s", result["failed"])

    def test_one_hot_core(self):
        result = bench.summarize(self.frames, [sample(i, 85) for i in range(11)], 10, 0)
        self.assertLess(result["peak_5s_pct"]["cpu"], 70)
        self.assertEqual(result["failed"], ["cpu_5s"])

    def test_memory_and_temperature(self):
        self.stats[3] = (3, sample(3)[1], 130, 140, 76)
        result = bench.summarize(self.frames, self.stats, 10, 0)
        self.assertEqual(set(result["failed"]), {"linux_free", "cmm_free", "temp"})

    def test_linux_counters(self):
        self.assertEqual(bench.stat_cpu(["cpu0 9 1 4 80 3 1 2 0 5 2", "intr 300"]),
                         {"cpu0": (100, 80)})

    def test_busy_marker(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "busy"
            with bench.board_busy(path):
                with self.assertRaises(FileExistsError), bench.board_busy(path):
                    self.fail("took over another marker")
            self.assertFalse(path.exists())
            with bench.board_busy(path):
                path.write_text("other")
            self.assertEqual(path.read_text(), "other")

    def test_capture_and_overlay(self):
        cam, screen, ui, image, err, app = (Mock() for _ in range(6))
        app.need_exit.return_value = False
        screen.show.return_value = ui.show.return_value = err.Err.ERR_NONE
        ticks = [0]
        def read():
            ticks[0] += 1
            return object()
        cam.read.side_effect = read
        def now():
            return ticks[0] / 30
        with patch.object(bench.time, "monotonic", now), patch.object(bench, "snapshot", lambda: sample(now())):
            result = bench.stage(cam, screen, ui, (app, image, err), 10)
        self.assertEqual(result["failed"], [])
        self.assertEqual(ui.show.call_count, 10)
        self.assertEqual(cam.read.call_count, screen.show.call_count)


if __name__ == "__main__":
    unittest.main()

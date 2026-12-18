"""松伴 MaixCAM2 预览基准。单文件运行，结果仅输出至控制台。"""

import json
import math
import os
import re
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

WIDTH, HEIGHT, FPS = 640, 480, 30
SECONDS = 60
WARMUP = 3
BUSY = Path("/maixapp/modelbest/run/busy")


@contextmanager
def board_busy(path=BUSY):
    # 与出厂应用共用 OTA 忙碌标记，绝不覆盖已经存在的标记。
    owner = str(os.getpid())
    with path.open("x") as f:
        f.write(owner)
        inode = os.fstat(f.fileno()).st_ino
    try:
        yield
    finally:
        try:
            if path.stat().st_ino == inode and path.read_text() == owner:
                path.unlink()
        except FileNotFoundError:
            pass


def stat_cpu(lines):
    samples = {}
    for line in lines:
        if not line.startswith("cpu"):
            break
        tag, *fields = line.split()
        ticks = list(map(int, fields[:8]))  # guest 已计入 user/nice
        samples[tag] = sum(ticks), ticks[3]
    return samples


def snapshot():
    with open("/proc/stat") as f:
        cpu = stat_cpu(f)
    mem = Path("/proc/meminfo").read_text()
    cmm = Path("/proc/ax_proc/mem_cmm_info").read_text()
    free = int(re.search(r"MemAvailable:\s*(\d+)", mem)[1]) / 1024
    remaining = int(re.search(r"remain\s*=\s*(\d+)\s*KB", cmm, re.I)[1]) / 1024
    temp = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    return time.monotonic(), cpu, free, remaining, temp


def summarize(times, stats, seconds, errors):
    """times 是成功提交给屏幕的帧时间，单位秒，相对本阶段起点。"""
    bins = [0] * seconds
    for t in times:
        bins[int(t)] += 1
    edges = [0.0] + times + [seconds]
    gaps = sorted((b - a) * 1000 for a, b in zip(edges, edges[1:]))
    peaks = {}
    sampling_ok = len(stats) == seconds + 1
    for first, last in zip(stats, stats[5:]):
        if abs(last[0] - first[0] - 5) > 0.25:
            sampling_ok = False
        for name in ("cpu", "cpu0", "cpu1"):
            total = last[1][name][0] - first[1][name][0]
            idle = last[1][name][1] - first[1][name][1]
            if total <= 0:
                sampling_ok = False
                continue
            peaks[name] = max(peaks.get(name, 0), 100 * (total - idle) / total)
    free = min(x[2] for x in stats)
    cmm = min(x[3] for x in stats)
    temp = max(x[4] for x in stats)
    rate = len(times) / seconds
    checks = {
        "avg_fps": rate >= 29, "min_1s_fps": min(bins) >= 27,
        "no_100ms_stall": gaps[-1] < 100, "no_io_errors": errors == 0,
        "cpu_5s": sampling_ok and len(peaks) == 3 and max(peaks.values()) <= 70,
        "linux_free": free >= 135, "cmm_free": cmm >= 154, "temp": temp < 75,
    }
    return {
        "seconds": seconds, "submitted_fps": round(rate, 2), "min_1s_fps": min(bins),
        "p95_gap_ms": round(gaps[math.ceil(0.95 * len(gaps)) - 1], 2),
        "max_gap_ms": round(gaps[-1], 2), "io_errors": errors,
        "peak_5s_pct": {name: round(v, 2) for name, v in peaks.items()},
        "min_available_mib": round(free, 2), "min_cmm_mib": round(cmm, 2),
        "max_soc_c": round(temp, 2), "sample_timing_ok": sampling_ok,
        "failed": [name for name, ok in checks.items() if not ok],
    }


def draw_timer(canvas, image, elapsed):
    canvas.draw_rect(16, 404, 318, 60, image.Color.from_rgba(10, 29, 33, 0.9), -1)
    canvas.draw_circle(42, 434, 6, image.Color.from_rgb(97, 227, 184), -1)
    text = "SongBan   %02d:%02d" % divmod(elapsed, 60)
    canvas.draw_string(62, 419, text, image.COLOR_WHITE, 1.6)


def stage(cam, screen, ui, sdk, seconds=SECONDS):
    app, image, err = sdk
    canvas = None
    if ui is not None:
        canvas = image.Image(WIDTH, HEIGHT, ui.format(), bg=image.Color.from_rgba(0, 0, 0, 0))
    def present():
        frame = cam.read()
        return frame is not None and screen.show(frame, image.Fit.FIT_FILL) == err.Err.ERR_NONE

    end = time.monotonic() + WARMUP
    while time.monotonic() < end:
        if app.need_exit():
            return None
        if not present():
            time.sleep(0.01)
    times, stats = [], [snapshot()]
    start = stats[0][0]
    errors, last_draw = 0, -1
    while True:
        if app.need_exit():
            return None
        now = time.monotonic() - start
        if now >= len(stats):
            stats.append(snapshot())
        if stats[-1][4] >= 75:
            raise RuntimeError("Stopped early: SoC reached 75 C")
        if now >= seconds:
            break
        if canvas is not None and int(now) != last_draw:
            last_draw = int(now)
            draw_timer(canvas, image, last_draw)
            if ui.show(canvas) != err.Err.ERR_NONE:
                errors += 1
        ok = present()
        t = time.monotonic() - start
        if ok and t < seconds:
            times.append(t)
        elif not ok:
            errors += 1
            time.sleep(0.01)
    return summarize(times, stats, seconds, errors)


def main():
    from maix import app, camera, display, err, image
    with board_busy(), ExitStack() as stack:
        screen = display.Display()
        stack.callback(screen.close)
        if (screen.width(), screen.height()) != (WIDTH, HEIGHT):
            raise RuntimeError("Expected a 640x480 MaixCAM2 display")
        cam = camera.Camera(WIDTH, HEIGHT, image.Format.FMT_YVU420SP, fps=FPS)
        stack.callback(cam.close)
        ui = None
        for phase in ("preview", "preview_timer"):
            if app.need_exit():
                return
            if phase == "preview_timer":
                ui = screen.add_channel()
                stack.callback(ui.close)
            print("START", phase, flush=True)
            report = stage(cam, screen, ui, (app, image, err))
            if report is None:
                print("CANCELLED", phase)
                return
            print("RESULT", phase, json.dumps(report), flush=True)


if __name__ == "__main__":
    main()

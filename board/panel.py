"""MaixCAM2 主显示层持续显示 NV21，第二层按需重绘状态和触控按钮。"""
import os
import socket
import stat
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from device import Device, serve
from vision import Observer
from voice import Voice

BUSY = Path("/maixapp/modelbest/run/busy")
POSE = {"sitting": "坐姿", "standing": "站姿", "away": "离开", "unknown": "待确认"}
ACTION = {"reading": "阅读", "writing": "书写", "computer": "电脑", "drink": "饮水",
          "phone": "手机", "unknown": ""}
VISION = {"offline": "观测中断", "waiting": "正在观察", "online": "观察中",
          "missing_key": "请配置 MAP 密钥", "idle": "本地预览"}


def _marker_info():
    entry = BUSY.lstat()
    if not stat.S_ISREG(entry.st_mode) or not 1 <= entry.st_size <= 12:
        return ""
    owner = BUSY.read_bytes()
    if not owner.isdigit():
        return ""
    return f"{owner.decode()} {entry.st_dev} {entry.st_ino} {entry.st_ctime_ns}"


def _owner_exited(pid):
    return Path("/proc/self").is_dir() and not (Path("/proc") / pid).exists()


@contextmanager
def busy(folder=None):
    # MaixVision 强制停止时可能跳过 finally。只回收与本应用凭据完全相符且进程已退出的标记。
    receipt = folder / "busy.owner" if folder is not None else None
    if receipt and receipt.is_file() and BUSY.exists():
        previous = receipt.read_text()
        if previous and _marker_info() == previous:
            pid = previous.split()[0]
            if _owner_exited(pid) and _marker_info() == previous:
                BUSY.unlink()
                print("[松伴] 上次调试已停止，已释放旧的松伴占用标记", flush=True)
    owner = str(os.getpid())
    with BUSY.open("x") as file:
        file.write(owner)
        inode = os.fstat(file.fileno()).st_ino
    try:
        if receipt:
            receipt.write_text(_marker_info())
        yield
    finally:
        if BUSY.exists() and BUSY.stat().st_ino == inode and BUSY.read_text() == owner:
            BUSY.unlink()
            if receipt:
                receipt.unlink(missing_ok=True)


def address():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
    except OSError:
        return "请连接无线网络"


def controls(state, pairing):
    if pairing:
        return [("刷新配对码", "pair"), ("关闭", "hide")]
    mode = state["mode"]
    if mode == "idle":
        if state.get("mapKey") == "missing":
            return [("配对与配置密钥", "pair"), ("退出", "quit")]
        return [("开始专注", "start"), ("配对", "pair"), ("退出", "quit")]
    if mode == "paused":
        if state.get("mapKey") == "missing":
            return [("结束", "end"), ("配对", "pair")]
        return [("继续", "resume"), ("结束", "end"), ("配对", "pair")]
    talk = ("停声", "talk") if state["voice"] in ("connecting", "talking") else ("对话", "talk")
    if state["ringing"]:
        return [("合书提醒", "book"), ("延后3分", "later"), ("知道了", "dismiss"), talk]
    return [("暂停", "pause"), talk, ("结束", "end"), ("已完成", "complete")]


def render(image, fmt, state, buttons, pairing):
    canvas = image.Image(640, 480, fmt, bg=image.Color.from_rgba(0, 0, 0, 0))
    dark = image.Color.from_rgba(9, 37, 34, 0.91)
    green = image.Color.from_rgb(15, 126, 103)
    mint = image.Color.from_rgb(166, 247, 215)

    def line(x, y, text, color=image.COLOR_WHITE):
        canvas.draw_string(x, y, text, color, font="sb", wrap=False)

    canvas.draw_rect(0, 0, 640, 62, dark, -1)
    line(18, 18, "松伴", mint)
    line(102, 18, state["task"][:13] or "学习专注")
    line(445, 18, "专注 %02d:%02d" % divmod(state["elapsed"], 60))
    if pairing:
        host, pin, code = pairing
        canvas.draw_rect(32, 85, 576, 294, dark, -1)
        line(54, 107, "电脑「我的设置」→「松果 CAM」", mint)
        line(54, 154, "地址  " + host)
        line(54, 203, "指纹  " + pin)
        line(54, 252, "配对码  " + code + "    3 分钟内有效", mint)
        line(54, 316, "配对后在电脑上发送面壁 MAP 密钥")
    else:
        canvas.draw_rect(0, 312, 640, 94, dark, -1)
        mode, voice = state["mode"], state["voice"]
        missing = state.get("mapKey") == "missing"
        title = "已暂停" if mode == "paused" else VISION[state["vision"]]
        if state["visionError"]:
            title = state["visionError"] + "，自动重试中"
        elif mode == "running":
            title += "   " + POSE[state["pose"]] + "  " + ACTION[state["activity"]]
            if state["pose"] in ("sitting", "standing"):
                title += "   同姿势 %02d:%02d" % divmod(state["seconds"], 60)
        line(16, 321, "请配置面壁 MAP 密钥" if missing else title, mint)
        if missing:
            note = "请先结束本轮专注，再配置密钥" if mode != "idle" else "电脑「我的设置」→「松果 CAM」→ 发送密钥"
        elif mode == "idle":
            note = "专注时每 5 秒发图至面壁，本地监听「你好，松伴」"
        elif mode == "paused":
            note = "继续后恢复观察"
        elif voice in ("connecting", "talking"):
            model = state["voiceModel"]
            if voice == "connecting":
                note = f"正在连接 {model}"
            elif model == "o5":
                note = "o5 对话中 · 可记事和设提醒 · 静默 60 秒结束"
            else:
                note = "o4.5 对话中 · 语音记事和定时提醒暂不可用"
        elif state["ringing"]:
            note = "休息一下吧，可约定合书再提醒，最晚三分钟"
        elif state["promise"]:
            note = ("等你合书，" if state["promise"] == "book" else "") + "最晚 %d 秒后提醒" % state["remaining"]
        elif state.get("wake") == "unavailable":
            note = "本地唤醒暂不可用，点「对话」开始"
        elif voice == "error":
            note = "对话中断，请重新唤醒或点「对话」"
        elif state.get("wake") == "listening":
            note = "说「你好，松伴」或点「对话」开启音视频"
        else:
            note = "正在准备本地唤醒，也可以点「对话」"
        if state["proposal"]:
            note = "点「合书提醒」确认" if state["proposal"] == "book" else "点「延后3分」确认"
        line(16, 363, note)
    width = 640 // len(buttons)
    for i, (label, _) in enumerate(buttons):
        left = width * i
        canvas.draw_rect(left + 2, 410, width - 4, 68, green if i == 0 else dark, -1)
        line(left + width // 2 - len(label) * 11, 430, label)
    return canvas


def open_touch(touchscreen):
    # 从桌面切换应用时，触摸设备偶尔尚未就绪。
    for attempt in range(4):
        try:
            return touchscreen.TouchScreen()
        except RuntimeError as error:
            if "Can't find touch screen device" not in str(error) or attempt == 3:
                raise
            time.sleep(0.25)


class CameraFeed:
    """相机由预览线程独占。短暂缺帧时继续处理触控，持续无帧时才重开。"""
    def __init__(self, cam, polls=40):
        self.cam = cam
        self.polls = max(1, polls)
        self.empty_since = None
        self.retry_at = 0
        self.retry_delay = 2
        self.offline = False

    def read(self):
        now = time.monotonic()
        if self.empty_since is not None and now >= self.retry_at:
            self.offline = True
            print("[松伴] 相机持续无帧，正在重新打开", flush=True)
            try:
                self.cam.close()
                self.cam.open()
            except RuntimeError as error:
                print(f"[松伴] 相机重开失败 {error}，{self.retry_delay} 秒后重试", flush=True)
            self.retry_at = time.monotonic() + self.retry_delay
            self.retry_delay = min(30, self.retry_delay * 2)
        if self.offline and not self.cam.is_opened():
            return None
        # 等下一帧期间允许视觉、触控和语音线程运行，空队列短暂重试。
        for attempt in range(self.polls):
            try:
                frame = self.cam.read(block=False)
            except RuntimeError as error:
                if "buffer empty: read camera failed" not in str(error).lower():
                    raise
                frame = None
            if frame is not None or attempt + 1 == self.polls:
                break
            time.sleep(0.002)

        if frame is None:
            if self.empty_since is None:
                self.empty_since = now
                self.retry_at = now + 2
                print("[松伴] 相机缓冲区暂时无帧，继续取帧", flush=True)
            self.offline = time.monotonic() - self.empty_since >= 1
        elif self.empty_since is not None:
            print(f"[松伴] 相机已恢复，间隔 {time.monotonic() - self.empty_since:.2f} 秒", flush=True)
            self.empty_since = None
            self.retry_delay = 2
            self.offline = False
        return frame


def run(folder, port):
    debug = os.getenv("MAIXVISION") == "1"
    if debug:
        # 避免热点把图传服务的 localhost 扩展成 localhost.mshome.net。
        os.environ["LOCALDOMAIN"] = ""
        print("[松伴] MaixVision 调试启动", flush=True)
    started = time.monotonic()
    from maix import app, camera, display, image, touchscreen
    with busy(folder), ExitStack() as stack:
        device = Device(folder)
        stack.callback(device.db.close)
        server = serve(folder, device, port)
        stack.callback(server.server_close)
        stack.callback(server.shutdown)
        image.load_font("sb", "/maixapp/share/font/sans.ttf", 22)
        screen = display.Display()
        stack.callback(screen.close)
        if (screen.width(), screen.height()) != (640, 480):
            raise RuntimeError("Expected 640x480")
        cam = camera.Camera(640, 480, image.Format.FMT_YVU420SP, fps=30, buff_num=5)
        stack.callback(cam.close)
        feed = CameraFeed(cam)
        layer = screen.add_channel()
        stack.callback(layer.close)
        touch = open_touch(touchscreen)
        stack.callback(touch.close)
        stop = threading.Event()
        observer = Observer(device, stop)
        voice = Voice(observer)
        buttons, previous = [], None
        pressed = False
        next_tick = 0
        first_frame = True
        fps_start, frames = None, 0
        exit_reason = "运行异常"
        try:
            print("[松伴] 进入预览循环", flush=True)
            while not app.need_exit():
                frame = feed.read()
                if frame is None:
                    time.sleep(0.01)
                else:
                    screen.show(frame, image.Fit.FIT_FILL)
                now = time.monotonic()
                if feed.offline != device.camera_offline:
                    observer.camera_changed(feed.offline, now)
                    next_tick = 0
                if first_frame and frame is not None:
                    print(f"[松伴] 首帧提交，启动耗时 {now - started:.2f} 秒", flush=True)
                    first_frame = False
                    fps_start = now
                if debug and fps_start is not None:
                    frames += int(frame is not None)
                    if now - fps_start >= 10:
                        print(f"[松伴] 预览提交 {frames / (now - fps_start):.1f} FPS，"
                              f"唤醒 {device.wake}，视觉 {device.vision}", flush=True)
                        fps_start, frames = now, 0
                x, y, down = touch.read()
                if down and not pressed and y >= 410 and buttons:
                    op = buttons[min(len(buttons) - 1, max(0, x * len(buttons) // 640))][1]
                    if op == "quit":
                        exit_reason = "屏幕退出按钮"
                        break
                    if op == "pair":
                        device.issue_code()
                    elif op == "hide":
                        with device.lock:
                            device.code = ""
                    elif op == "talk":
                        voice.toggle()
                    else:
                        try:
                            device.control(op)
                        except ValueError:
                            pass
                    next_tick = 0
                pressed = down
                if frame is not None:
                    observer.sample(frame, now, device.voice == "talking")
                    # 在下一次读取或重开相机之前归还底层帧缓冲区。
                    del frame
                if now < next_tick:
                    continue
                device.tick()
                state = device.status()
                pairing = (address(), server.pin, device.code) if device.code else None
                next_tick = now + 0.2
                if previous != (state, pairing):
                    buttons = controls(state, pairing)
                    layer.show(render(image, layer.format(), state, buttons, pairing))
                    previous = state, pairing
            else:
                exit_reason = "MaixPy 退出标记 app.need_exit()"
        except SystemExit:
            exit_reason = "进程退出请求 SystemExit"
            raise
        except KeyboardInterrupt:
            exit_reason = "运行被中断 KeyboardInterrupt"
            raise
        finally:
            print(f"[松伴] 退出原因 {exit_reason}，运行 {time.monotonic() - started:.1f} 秒", flush=True)
            stop.set()
            voice.interrupt.set()
            observer.thread.join(timeout=1)
            voice.worker.join(timeout=4)
            voice.speaker.join(timeout=2)
            if device.focus.mode != "idle":
                device.control("end")
    print("[松伴] 设备资源已释放", flush=True)

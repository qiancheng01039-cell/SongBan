"""python main.py 启动实机应用，--simulate 在本机演示。"""
import argparse
import getpass
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from device import Device, serve
from vision import save_key


def simulation(folder, port):
    device = Device(folder, simulated=True)
    try:
        server = serve(folder, device, port)
    except Exception:
        device.db.close()
        raise
    print(json.dumps(dict(host="127.0.0.1", port=server.server_port, pin=server.pin,
                          code=device.code)), flush=True)
    next_sample = 0
    closed_at = None
    try:
        while True:
            device.tick()
            now = time.monotonic()
            if now >= next_sample:
                with device.change() as focus:
                    if focus.promise != "book":
                        closed_at = None
                    elif closed_at is None:
                        closed_at = now + 3
                    closed = closed_at is not None and now >= closed_at
                    focus.observe(("sitting", "reading", "closed" if closed else "open"), now)
                next_sample = now + 1
            time.sleep(0.05)
    finally:
        server.shutdown()
        server.server_close()
        device.db.close()


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--configure", action="store_true", help="在松果终端配置个人 MAP 密钥")
    parser.add_argument("--port", type=int, default=8765)
    # 松果桌面会在没有启动参数时传入一个空字符串。
    args = parser.parse_args([] if argv == [""] else argv)
    if args.simulate:
        with tempfile.TemporaryDirectory(prefix="songban-sim-") as tmp:
            simulation(Path(tmp), args.port)
    else:
        os.umask(0o077)
        root = Path("/root/.local/share/songban")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if args.configure:
            if not sys.stdin.isatty():
                parser.error("请在板端交互终端中运行")
            key = getpass.getpass("MAP Key: ").strip()
            try:
                save_key(root / "map.key", key)
            except ValueError as error:
                parser.error(str(error))
        else:
            from panel import run
            run(root, args.port)


if __name__ == "__main__":
    main(sys.argv[1:])

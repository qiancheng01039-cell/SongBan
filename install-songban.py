"""在电脑热点提供松伴的本地扫码安装服务。"""
import argparse
import socket
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import qrcode
import yaml
from maixtool import app_deploy
from werkzeug.serving import make_server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="192.168.137.1")
    parser.add_argument("--port", type=int, default=8888)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--wait", action="store_true", help="等待电脑热点地址就绪")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    version = yaml.safe_load((root / "board/app.yaml").read_text(encoding="utf8"))["version"]
    package = root / f"SongBan-{version}-maixcam2.zip"
    if not package.is_file():
        raise FileNotFoundError(f"找不到松果安装包 {package.name}")
    app_deploy.release_path = str(package)
    url = f"http://{args.host}:{args.port}/?"
    qr = qrcode.QRCode(box_size=16, border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    picture = qr.make_image().convert("RGB")
    destination = root / "SongBan-install.png"
    if args.wait:
        picture.save(destination)
        end = time.monotonic() + 7200
        print(f"等待电脑热点地址 {args.host}，就绪后提供松伴 {version}。", flush=True)
        while True:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.bind((args.host, 0))
                break
            except OSError as error:
                if getattr(error, "winerror", None) != 10049 or time.monotonic() >= end:
                    raise
                time.sleep(2)
    try:
        server = make_server(args.host, args.port, app_deploy.app, threaded=True)
    except (OSError, SystemExit):
        with build_opener(ProxyHandler({})).open(url, timeout=4) as response:
            if response.read(package.stat().st_size + 1) != package.read_bytes():
                raise RuntimeError("安装端口已被占用，请指定其他端口")
        picture.save(destination)
        if not args.quiet:
            picture.show()
        return
    with server:
        picture.save(destination)
        print(f"松伴 {version} 安装服务已就绪，{url}，有效期两小时。", flush=True)
        if not args.quiet:
            picture.show()
            print("请在松果 CAM 的应用商店扫码安装。按 Ctrl+C 关闭服务。")
        server.timeout = 2
        expires = time.monotonic() + 7200
        while time.monotonic() < expires:
            server.handle_request()


if __name__ == "__main__":
    main()

"""松伴的视觉与语音连接共用域名解析结果，系统网络配置由设备管理。"""
import ipaddress
import socket
import subprocess
import threading
import time

MAP_HOST = "api.modelbest.cn"
_lock = threading.Lock()
_address = ""
_expires = 0
_stale_until = 0
_refreshing = False


def _resolve():
    # 板上 getaddrinfo 在热点 DNS 失效时会阻塞 40 秒，超出识别窗口。
    commands = [["getent", "ahostsv4", MAP_HOST]]
    commands.extend(["host", "-W", "1", "-R", "1", "-t", "A", MAP_HOST + ".", server]
                    for server in ("223.5.5.5", "223.6.6.6"))
    for command in commands:
        try:
            result = subprocess.run(command, capture_output=True, timeout=1.6, check=True)
        except (OSError, subprocess.SubprocessError):
            continue
        for line in result.stdout.decode("ascii", errors="ignore").splitlines():
            if command[0] == "host" and " has address " not in line:
                continue
            parts = line.split()
            if not parts:
                continue
            try:
                address = ipaddress.IPv4Address(parts[0] if command[0] == "getent" else parts[-1])
            except ValueError:
                continue
            if address.is_global:
                if command[0] == "host":
                    print("[松伴] 已使用备用 DNS 解析面壁域名", flush=True)
                return str(address)
    raise socket.gaierror("面壁域名解析失败")


def _remember(address):
    global _address, _expires, _stale_until
    now = time.monotonic()
    _address, _expires, _stale_until = address, now + 60, now + 300


def _refresh(previous):
    global _refreshing, _expires
    address = ""
    try:
        address = _resolve()
    except socket.gaierror:
        pass
    finally:
        with _lock:
            _refreshing = False
            if _address == previous:
                if address:
                    _remember(address)
                else:
                    _expires = min(time.monotonic() + 15, _stale_until)
                    print("[松伴] DNS 刷新失败，暂用上次地址并校验证书", flush=True)


def _endpoint():
    global _refreshing
    with _lock:
        now = time.monotonic()
        if not _address or now >= _stale_until:
            _remember(_resolve())
        elif now >= _expires and not _refreshing:
            # 刷新 DNS 时不阻塞正在进行的观察或对话，旧地址最长使用五分钟。
            _refreshing = True
            threading.Thread(target=_refresh, args=(_address,), daemon=True).start()
        return _address


def map_socket():
    global _address
    address = _endpoint()
    try:
        return socket.create_connection((address, 443), timeout=4)
    except OSError:
        with _lock:
            if address == _address:
                _address = ""
        raise

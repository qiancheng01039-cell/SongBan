# 松伴 SongBan 0.3.3 联调版

从 Guardian of Your Health v0.2.7 源码副本继续开发。学生在电脑输入本轮任务，松果 CAM 在书桌旁观察坐站、阅读或书写。连续坐或站 40 分钟后松果发声。学生可选择合书后再提醒，最多延后 3 分钟。桌面生成当天的专注日记，可在健康管家里询问下一轮的安排。

[下载 0.3.3](https://github.com/qiancheng01039-cell/SongBan/releases/tag/v0.3.3) · [用户手册 PDF](output/pdf/松伴SongBan-0.3.3-项目介绍、技术应用与用户手册.pdf) · [用户手册 Word](docs/松伴SongBan-0.3.3-项目介绍、技术应用与用户手册.docx) · [开发方案与资料](docs/开发方案与资料.md) · [实测数据](diagnostics/README.md)

## 语音记事与电脑提醒

推荐使用 [Windows x64 安装包](https://github.com/qiancheng01039-cell/SongBan/releases/download/v0.3.3/SongBan-0.3.3-setup.exe) 和 [松果 CAM 0.3.3](SongBan-0.3.3-maixcam2.zip)。升级后先检查已有连接。若尚未配对，在「我的设置 → 松果 CAM」配对。重新配对会使旧连接失效，并清除原配对下发的密钥，需要重新发送。

1. 进入专注，松果在本机监听「你好，松伴」。说出唤醒词或点「对话」，看到「o5 对话中」后再说具体内容。唤醒之前的麦克风音频仅在本地处理。专注期间持续向面壁发送视觉采样，对话中另发实时音频和画面。
2. 试说「20 分钟后提醒我起来休息」。电脑显示下一条提醒，到时发系统通知。支持 1 至 1440 分钟。请保持桌面松伴运行，可以最小化。退出后重新启动会补发已经接收的到期提醒。
3. 试说「我最近肩膀有点酸，今天喝了 300 毫升水」。松果可一次保存多项，电脑分别写入身体感受和饮水量。餐食、睡眠、心情、运动和随手记也会分类。没有明确容量的饮水只记为生活习惯。记录按口述当天归档，保留模型提取的描述，不推断诊断。
4. 连续 60 秒没有检测到人声，结束对话，恢复本地唤醒待命。可随时点「停声」。暂停或结束专注时停止监听。若 o5 建连失败，自动尝试 o4.5，本轮只支持对话，重新唤醒时再尝试 o5。
5. 电脑通过局域网每 2 秒拉取结构化记录，不接收原始音视频。电脑暂时离线时，松果最多保留 48 小时的待同步内容。同步后按原时间计算提醒，已经到期的会尽快补发。说完后可在电脑总览核对提醒和新增记录。

## 本机演示

1. 在 Windows 下载并完整解压 [Windows x64 压缩包](https://github.com/qiancheng01039-cell/SongBan/releases/download/v0.3.3/SongBan-0.3.3-win-x64.zip)，打开 `松伴 SongBan.exe`，或使用上方安装包。正式应用沿用旧版的应用身份及用户数据库。同机测试可按下方命令指定临时数据目录。
2. 在项目根目录执行 `python -B board/main.py --simulate`。需要 Python 3.8 及以上、OpenSSL 命令行。控制台会显示本机地址、端口、16 位证书指纹和 6 位一次性码。模拟端只监听本机，配对码 3 分钟有效。
3. 填完首次档案，在「我的设置 → 松果 CAM」输入 `127.0.0.1`、指纹和配对码。端口默认 8765。返回「今日总览」，输入任务并开始。12 秒后选择「合书再提醒」，等模拟合书后确认完成，在「今日专注日记」检查两次提醒和一次完成。
4. 模拟器采用加速计时，数据与真实记录分开。模拟记录不参与健康管家分析和备份。结束演示可在设置解除配对，然后按 Ctrl+C 停止模拟器。

在源码根目录隔离启动本地构建的桌面程序时，在 PowerShell 中执行以下命令。若使用下载的压缩包，请把第二行换成解压后的程序路径。

```powershell
$env:GUARDIAN_HEALTH_USER_DATA = Join-Path $env:TEMP ("songban-" + [guid]::NewGuid())
& '.\desktop\dist\win-unpacked\松伴 SongBan.exe'
```

## 在松果 CAM 上运行 0.3.3 安装包

板端包 [SongBan-0.3.3-maixcam2.zip](SongBan-0.3.3-maixcam2.zip) 内含 songban 文件夹，已兼容松果桌面传入的空启动参数。目标为松果软件 1.0.6、MaixPy 4.12.6，依赖板载的 OpenSSL、NumPy、websockets 15、webrtcvad、Maix-Speech 和 Python 标准库。系统维护的 /maixapp/modelbest 由原厂 OTA 使用。

1. 下载并解压[项目源码](https://github.com/qiancheng01039-cell/SongBan/archive/refs/tags/v0.3.3.zip)，或克隆本仓库。首次使用扫码安装服务时，执行 `python -m pip install "qrcode[pil]" PyYAML maixtool Werkzeug`。让松果连接电脑热点，断开 MaixVision。在项目根目录执行 `python -B -X utf8 install-songban.py --wait`，用松果应用商店扫描[安装二维码](SongBan-install.png)。安装服务默认使用电脑热点地址 192.168.137.1 和 8888 端口，持续两小时。若地址不同，请加 `--host 电脑局域网地址` 重新生成二维码。安装后打开「松伴」。
2. 在电脑「我的设置 → 松果 CAM」填写板端显示的地址、指纹和配对码。密钥配置入口在配对表单下方。若桌面模型使用面壁官方地址 `https://api.modelbest.cn/v1` 并已保存密钥，点「发送已保存的面壁密钥」。也可手动输入个人 MAP 密钥，点「发送到松果」。
3. 设备空闲时接收密钥，在本地以 0600 权限保存到 `/root/.local/share/songban/paired-map.key`，立即生效。密钥轮换后需要重新发送。在线解除配对、重新配对或点击「清除设备密钥」可清除这份副本。离线解除仅清除电脑端配对。使用 `python3 -B main.py --configure` 或 `MODELBEST_API_KEY` 单独配置的设备由板端管理密钥。
4. 在设备或电脑点「开始专注」后，板端会向面壁发送采样图。说「你好，松伴」或点「对话」开启音视频，静默 60 秒后回到本地监听，也可按「停声」。收到约定建议后按对应按钮确认。点「结束」仅结束本轮，点「已完成」记录用户确认。待机页「退出」释放设备。
5. 板端应用运行期间每分钟清理超过 48 小时的结构化事件，重新打开时先清理一次。电脑保持应用运行即可同步。电脑离线期间板端仍能进行观察并记录，前提是松果能连接面壁。应用退出后重新开启需重新开始专注。

## 编译与回归

```powershell
python -B -m unittest discover -s diagnostics -v
node desktop/scripts/test-voice-inbox.mjs
python -B -X utf8 verify-final-regressions.py
python -B -X utf8 verify-health-prototype.py
Set-Location desktop
npm.cmd ci
node -p "require('electron')"
npm.cmd run typecheck
npm.cmd run build:installer -- --x64 --publish never
node scripts/test-songban.mjs
node verify-packaged-interaction.mjs
node verify-desktop-agent.mjs "dist/win-unpacked/松伴 SongBan.exe"
```

HTML 原型测试使用 Python Playwright 自带 Chromium 和 Pillow。双端回归使用 Electron、临时数据目录和本机模拟器。网页直接打开时只展示原有健康功能，设备通信依赖 Electron 主进程。

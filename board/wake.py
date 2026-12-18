"""MaixCAM2 本地唤醒。原生录音等待期间让出 Python 解释器。"""
import ctypes as c
import os
from contextlib import contextmanager
from pathlib import Path

MODEL = b"/root/models/am_3332_192_int8.mud"
PHRASES = (b"ni3 hao3 song1 ban4", b"ni2 hao3 song1 ban4")
DEVICE_PCM, DEVICE_MIC, DECODER_KWS = 0, 1, 8
CN_PNYTONE = 2
_Callback = c.CFUNCTYPE(None, c.POINTER(c.c_float), c.c_int)


class _AcousticModel(c.Structure):
    # Maix-Speech ms_asr.h 中的 am_args_t，与 MaixCDK maix_nn_speech_maixcam2.cpp 对应。
    _fields_ = [("model", c.c_char_p), ("length", c.c_int), ("left", c.c_int),
                ("right", c.c_int), ("phone_type", c.c_int), ("agc", c.c_int)]


def _library():
    import maix
    path = Path(maix.__file__).resolve().parent / "dl_lib" / "libms_asr_ax630c.so"
    # CDLL 在 init/run 采集音频期间释放 GIL，回调时才重新获取。
    lib = c.CDLL(str(path))
    lib.ms_asr_init.argtypes = [c.c_int, c.c_char_p, c.POINTER(_AcousticModel), c.c_int]
    lib.ms_asr_init.restype = c.c_int
    lib.ms_asr_decoder_cfg.argtypes = [c.c_int, _Callback, c.c_void_p, c.c_int]
    lib.ms_asr_decoder_cfg.restype = c.c_int
    lib.ms_asr_run.argtypes = [c.c_int]
    lib.ms_asr_run.restype = c.c_int
    lib.ms_asr_deinit.argtypes = []
    lib.ms_asr_deinit.restype = None
    return lib


@contextmanager
def keyword_reader(on_keyword, pcm=None):
    """独占一个识别器，退出上下文后再把麦克风交给对话。pcm 仅用于合成音频测试。"""
    lib = _library()
    source, name = (DEVICE_MIC, b"hw:0,0") if pcm is None else (DEVICE_PCM, os.fsencode(pcm))
    model = _AcousticModel(MODEL, 192, 6, 6, CN_PNYTONE, 1)
    if lib.ms_asr_init(source, name, c.byref(model), 0) != 0:
        raise RuntimeError("初始化本地语音失败")
    try:
        n = len(PHRASES)
        words = (c.c_char_p * n)(*PHRASES)
        gates = (c.c_float * n)(*[0.1] * n)
        # MaixCAM2 的 KWS 接口以三个参数注册，第四个槽保存自动相似音开关。
        args = (c.c_size_t * 4)(c.addressof(words), c.addressof(gates), n, 1)

        @_Callback
        def callback(scores, count):
            if scores and count == n:
                on_keyword(max(scores[:count]))

        if lib.ms_asr_decoder_cfg(DECODER_KWS, callback, args, 3) != 0:
            raise RuntimeError("加载唤醒词失败")
        yield lib.ms_asr_run
    finally:
        # 回调及关键词数组的 Python 引用保留至原生识别器完全关闭。
        lib.ms_asr_deinit()

"""crop_engine.proc.full_speed: every crop-engine process opts out of Windows power throttling (EcoQoS), which kept the
daily update's crop runs on the efficiency cores at a low clock. python -m pytest crop_engine/tests"""
import os
import subprocess
import sys

import pytest

QUERY = "\n".join([
    "import ctypes",
    "from ctypes import wintypes",
    "import crop_engine",
    "class T(ctypes.Structure):",
    "    _fields_ = [('Version', wintypes.ULONG), ('ControlMask', wintypes.ULONG), ('StateMask', wintypes.ULONG)]",
    "k = ctypes.WinDLL('kernel32', use_last_error=True)",
    "k.GetCurrentProcess.restype = wintypes.HANDLE",
    "t = T(1, 0, 0)",
    "k.GetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]",
    "ok = k.GetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(t), ctypes.sizeof(t))",
    "assert ok, ctypes.get_last_error()",
    "print(t.ControlMask, t.StateMask)",
    "",
])


@pytest.mark.skipif(os.name != "nt", reason="Windows power throttling")
def test_importing_crop_engine_turns_power_throttling_off(tmp_path):
    script = tmp_path / "query.py"
    script.write_text(QUERY)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, cwd=root,
                         env={**os.environ, "PYTHONPATH": root})
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["1", "0"]          # execution speed controlled by the process, and not throttled


def test_full_speed_is_harmless_where_it_does_not_apply(monkeypatch):
    from crop_engine import proc
    if os.name != "nt":
        assert proc.full_speed() is False
    else:
        assert proc.full_speed() is True

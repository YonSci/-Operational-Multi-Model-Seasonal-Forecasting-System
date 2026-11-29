"""
Run a child process for at most a wall-clock deadline, and never leave anything it started running.

Used by crop_engine/run_all.py (each source, the regional outlook, the scenarios and nitrogen levels) and by
scripts/update_forecast.py (the crop outlook as a whole). Imports nothing heavy.

On Windows the child is started suspended, put in a job object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, then resumed:
every process it starts (the venv's python.exe is a launcher that starts a second python; ProcessPoolExecutor's
workers) is in the job from its first instruction. When the deadline passes the job is terminated, and when the child
ends on its own the job is closed, which ends anything it left behind. `taskkill /T` alone follows parent links, so a
worker whose parent had already exited was missed.

Why: on 26-27 Nov 2026 the management scenarios were stopped at the time limit (then with subprocess.run(timeout=...),
which killed only the launcher). Two of their ProcessPoolExecutor workers kept running for two days, holding
outputs/update_forecast.log open (it is their inherited stdout), and the next two daily runs failed on their first
line: run_update_forecast.bat could not append to the log.

If the job object cannot be made (an older Windows, or a parent job that forbids it), it falls back to taskkill /T.
Elsewhere the child gets its own session and the group is killed.
"""
import os
import signal
import subprocess
import time

POLL = 15     # s: how often a running child is checked against the deadline

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")

    CREATE_SUSPENDED = 0x00000004
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                      "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _BASIC_LIMIT(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class _EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BASIC_LIMIT), ("IoInfo", _IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.restype = ctypes.c_long
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]

    def _new_job():
        """A job that ends every process in it when its last handle closes; None if it cannot be made."""
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _EXTENDED_LIMIT()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _k32.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                                            ctypes.byref(info), ctypes.sizeof(info)):
            _k32.CloseHandle(job)
            return None
        return job


def start(cmd, **kw):
    """Popen(cmd) in its own process group, and on Windows in a kill-on-close job. Returns (process, job or None)."""
    if os.name != "nt":
        return subprocess.Popen(cmd, start_new_session=True, **kw), None
    job = _new_job()
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | (CREATE_SUSPENDED if job else 0)
    p = subprocess.Popen(cmd, creationflags=flags, **kw)
    if job:
        handle = wintypes.HANDLE(int(p._handle))
        if not _k32.AssignProcessToJobObject(job, handle):    # e.g. a parent job that does not allow nesting
            _k32.CloseHandle(job)
            job = None
        _ntdll.NtResumeProcess(handle)                          # resumed in every case: never left suspended
    return p, job


def stop(p, job):
    """End the child and everything it started, then wait for it."""
    if job:
        _k32.TerminateJobObject(job, 1)
    elif os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    p.wait()


def release(job):
    """Close the job: anything the child left running is ended (KILL_ON_JOB_CLOSE)."""
    if job:
        _k32.CloseHandle(job)


def full_speed():
    """Opt this process out of Windows power throttling (EcoQoS). Windows applies it to processes it judges to be in
    the background, such as the daily update started by Task Scheduler, and on a hybrid CPU (this PC's i7-1265U: 2
    performance and 8 efficiency cores) it keeps them on the efficiency cores at a low clock: a pure-Python loop runs
    2.5-3x slower. The crop runs took 700-1100 s of AquaCrop each on most nights and 120-290 s on others, and the crop
    step did not fit its time limit. Called on import of crop_engine, so every crop-engine process (each step and its
    pool workers) runs at full speed. Returns whether it was set (False elsewhere, or on a Windows without it)."""
    if os.name != "nt":
        return False
    try:
        class _THROTTLING(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]
        # PROCESS_POWER_THROTTLING_CURRENT_VERSION 1; EXECUTION_SPEED 1 controlled, its state 0: never throttled
        state = _THROTTLING(1, 1, 0)
        _k32.GetCurrentProcess.restype = wintypes.HANDLE
        _k32.SetProcessInformation.restype = wintypes.BOOL
        _k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        return bool(_k32.SetProcessInformation(_k32.GetCurrentProcess(), 4,              # ProcessPowerThrottling
                                               ctypes.byref(state), ctypes.sizeof(state)))
    except Exception:                    # called on import of crop_engine: it must never stop the engine from loading
        return False


def run_until(cmd, end, **kw):
    """Run `cmd` until it ends or the wall clock passes `end` (time.time(); None: no limit). Returns its exit code, or
    None when it was stopped. Either way nothing it started is left running (on Windows; elsewhere its process group).

    The deadline is wall-clock time, checked every POLL seconds: Windows wait timers pause while the PC is in sleep or
    Modern Standby, so on 24 Nov 2026 a 240-minute limit set at 14:13 had not expired at 20:10 (standby 17:42-19:57).
    After a standby the child is stopped at the first check."""
    p, job = start(cmd, **kw)
    try:
        while True:
            try:
                return p.wait(timeout=POLL)
            except subprocess.TimeoutExpired:
                if end is not None and time.time() >= end:
                    break
        stop(p, job)
        return None
    finally:
        release(job)

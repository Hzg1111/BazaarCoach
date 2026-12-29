"""Start and diagnose the private combat process. No game data is logged."""
from pathlib import Path
import os
import re
import subprocess
from threading import Thread


def system_dotnet():
    """Only machine-wide x64 installs. Never search the game directory or PATH."""
    if os.name != "nt":
        return None
    import winreg
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\dotnet\Setup\InstalledVersions\x64", 0, winreg.KEY_READ | view) as key:
                folder, _ = winreg.QueryValueEx(key, "InstallLocation")
            exe = Path(folder) / "dotnet.exe"
            if exe.is_absolute() and len(exe.drive) == 2 and exe.is_file():
                return exe
        except (OSError, TypeError, ValueError):
            pass
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion",
                            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            folder, _ = winreg.QueryValueEx(key, "ProgramFilesDir")
        exe = Path(folder) / "dotnet/dotnet.exe"
        if exe.is_absolute() and len(exe.drive) == 2 and exe.is_file():
            return exe
    except (OSError, TypeError, ValueError):
        pass
    return None


class HostFailure(ValueError):
    """Short, path-free HUD description. Stderr is only for local diagnostics."""
    def __init__(self, message, *, detail="", cet=False):
        super().__init__(message)
        self.detail = detail
        self.cet = cet


class Diagnostics:
    """Drain stderr concurrently so even a verbose fatal error cannot block stdout."""
    def __init__(self, process):
        self.process = process
        self.head = b""
        self.tail = b""
        self.reader = Thread(target=self._drain, daemon=True, name="Coach engine stderr")
        self.reader.start()

    def _drain(self):
        try:
            stream = self.process.stderr.buffer
            while chunk := stream.read1(4096):
                if len(self.head) < 1024:
                    take = 1024 - len(self.head)
                    self.head += chunk[:take]
                    chunk = chunk[take:]
                self.tail = (self.tail + chunk)[-1024:]
        except (ValueError, OSError):
            pass  # Closing a timed-out process can close the pipe first.

    def failure(self, timed_out=False):
        # Windows can report EINVAL / a broken pipe just before publishing the exit code.
        try:
            code = self.process.wait(timeout=0.8)
        except subprocess.TimeoutExpired:
            code = None
        if code is not None:
            self.reader.join(timeout=0.5)
        err = (self.head + self.tail).replace(b"\0", b"").decode("utf-8", "replace")
        err = re.sub(r"\x1b\[[0-9;]*m", "", err)
        err = " ".join(err.split())
        if len(err) > 1600:
            err = err[:1000] + " … " + err[-590:]
        # 0x80131506 is a generic CLR failure, not proof of a CET problem.
        cet = not timed_out and bool(re.search(
            r"windows\s+does(?:n't| not)\s+fully\s+support\s+cet\b", err, re.I))
        status = f"0x{code & 0xffffffff:08X}" if code is not None else "退出码未知"
        reason = "战斗引擎超时" if timed_out else "Windows CET 兼容错误" if cet else "战斗引擎意外退出"
        return HostFailure(f"{reason}（{status}）", detail=err, cet=cet)

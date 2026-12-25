"""What a person can do at a Windows PC, and nothing more: look, click, type.

Same contract as mac.py. The result is read from Notepad itself.
"""
import ctypes, os, platform, subprocess, time
from ctypes import wintypes
from pathlib import Path

import uiautomation as ui
from PIL import ImageGrab

EDITOR = "Notepad"
u32 = ctypes.windll.user32
ctypes.windll.shcore.SetProcessDpiAwareness(2)
ui.SetGlobalSearchTimeout(1)


def sh(command, timeout=120):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    return r.stdout.strip()


def pids(exe):
    out = subprocess.run(["tasklist", "/fi", f"imagename eq {exe}", "/fo", "csv", "/nh"],
                         capture_output=True, text=True).stdout
    return [int(l.split('","')[1]) for l in out.splitlines() if l.lower().startswith(f'"{exe.lower()}"')]


def kill(exe):
    subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True)


class KeyInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_void_p)]


class _Union(ctypes.Union):
    _fields_ = [("ki", KeyInput), ("pad", ctypes.c_byte * 32)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


def send(vk=0, scan=0, flags=0):
    e = Input(type=1, u=_Union(ki=KeyInput(vk, scan, flags, 0, None)))
    u32.SendInput(1, ctypes.byref(e), ctypes.sizeof(Input))


class Win:
    name = "Windows"
    type_new = f'Open {EDITOR} and type "hello from Hover" inside a new {EDITOR} document.'
    exe = Path(os.environ["LOCALAPPDATA"]) / "Hover" / "reflexdesk.exe"

    def os_version(self):
        return sh("(Get-CimInstance Win32_OperatingSystem).Caption") + f" ({platform.machine()})"

    def install(self, setup):
        signed = sh(f"(Get-AuthenticodeSignature '{Path(setup).resolve()}').Status")
        subprocess.run([str(Path(setup).resolve()), "/S"], check=True, timeout=180)
        if not self.exe.is_file():
            raise RuntimeError("the installer finished but Hover is not there")
        return {"trusted_by_os": signed == "Valid", "detail": [f"Signature: {signed}"]}

    def grant(self):
        """Windows asks for no permission here. Clear what a fresh machine puts
        in the way: the first-run privacy screen and the test runner's console."""
        sh(r"New-Item -Force HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE | "
           r"New-ItemProperty -Force -Name DisablePrivacyExperience -Value 1")
        for exe in ("WWAHost.exe", "UserOOBEBroker.exe", "CloudExperienceHostBroker.exe", "wsl.exe"):
            kill(exe)
        # The Arm image keeps opening an offer to install Linux, on top of
        # everything and eager for a key press. Point that program at nothing.
        sh(r"New-Item -Force 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\wsl.exe' | "
           r"New-ItemProperty -Force -Name Debugger -Value 'systray.exe'")
        sh("(New-Object -ComObject Shell.Application).MinimizeAll()")
        time.sleep(1.5)

    # Hover

    def start(self, profile):
        self.stop()
        env = dict(os.environ, HOVER_DATA_DIR=profile, HOVER_ENV_FILE="NUL")  # See mac.py on captures.
        subprocess.Popen([str(self.exe)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self):
        kill("reflexdesk.exe")
        time.sleep(0.5)

    def running(self):
        return bool(pids("reflexdesk.exe"))

    def _windows(self, pid):
        return [w for w in ui.GetRootControl().GetChildren() if w.ProcessId == pid]

    def controls(self):
        found = []
        for pid in pids("reflexdesk.exe")[:1]:
            for window in self._windows(pid):
                if not u32.IsWindowVisible(window.NativeWindowHandle):
                    continue
                for el, _ in ui.WalkControl(window, includeTop=False, maxDepth=25):
                    try:
                        r, kind = el.BoundingRectangle, el.ControlTypeName.replace("Control", "")
                        if r.width() > 1 and r.height() > 1 and not el.IsOffscreen:
                            found.append((kind, el.Name or "", (r.left, r.top, r.width(), r.height()), el.IsEnabled))
                    except Exception:  # The element went away while we looked.
                        continue
        return found

    def on_screen(self):
        """Visible windows, front to back."""
        names = {p: "Hover" for p in pids("reflexdesk.exe")} | {p: EDITOR for p in pids("notepad.exe")}
        out, h = [], u32.GetTopWindow(None)
        while h:
            r, pid = wintypes.RECT(), wintypes.DWORD()
            u32.GetWindowRect(h, ctypes.byref(r))
            u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if u32.IsWindowVisible(h) and not u32.IsIconic(h) and r.right - r.left > 1:
                out.append((names.get(pid.value, f"pid {pid.value}"), 0, 1.0,
                            (r.left, r.top, r.right - r.left, r.bottom - r.top), pid.value))
            h = u32.GetWindow(h, 2)
        return out

    def system_prompt(self):
        return None

    def summon(self):
        for vk in (0x11, 0x12, 0x20):  # Ctrl+Alt+Space, the shortcut in the docs
            send(vk)
            time.sleep(0.03)
        for vk in (0x20, 0x12, 0x11):
            send(vk, flags=2)

    # Hands

    def click(self, box):
        x, y = int(box[0] + box[2] / 2), int(box[1] + box[3] / 2)
        u32.SetCursorPos(x, y)
        time.sleep(0.06)
        u32.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.06)
        u32.mouse_event(4, 0, 0, 0, 0)

    def write(self, text):
        for ch in text:
            send(scan=ord(ch), flags=4)
            send(scan=ord(ch), flags=6)
            time.sleep(0.02)

    def enter(self):
        send(0x0D)
        send(0x0D, flags=2)

    def shot(self, path):
        ImageGrab.grab().save(path)

    # The target app

    def close_editor(self):
        kill("notepad.exe")
        sh(r"Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "
           r"$env:LOCALAPPDATA\Packages\Microsoft.WindowsNotepad_8wekyb3d8bbwe\LocalState\TabState")

    def open_blank(self):
        self.close_editor()
        subprocess.Popen(["notepad.exe"])

    def open_long(self):
        self.close_editor()
        path = Path(os.environ["TEMP"]) / "hover-lab-scroll.txt"
        path.write_text("".join(f"Line {i}\n" for i in range(1, 400)))
        subprocess.Popen(["notepad.exe", str(path)])

    def _editor(self):
        for pid in pids("notepad.exe"):
            for window in self._windows(pid):
                for el, _ in ui.WalkControl(window, maxDepth=12):
                    if el.ControlTypeName in ("DocumentControl", "EditControl"):
                        return el
        return None

    def focus_editor(self):
        el = self._editor()
        if el:
            el.GetTopLevelControl().SetActive()

    def editor_open(self):
        return self._editor() is not None

    def editor_text(self):
        el = self._editor()
        if el is None:
            return None
        pattern = el.GetPattern(ui.PatternId.TextPattern)
        if pattern:
            return pattern.DocumentRange.GetText(-1).rstrip("\r\n")
        pattern = el.GetPattern(ui.PatternId.ValuePattern)
        return pattern.Value if pattern else None

    def editor_parts(self):
        """Everything the document window exposes, to see what changed and when."""
        out = []
        for pid in pids("notepad.exe"):
            for window in self._windows(pid):
                for el, _ in ui.WalkControl(window, includeTop=True, maxDepth=12):
                    r = el.BoundingRectangle
                    out.append(str((el.ControlTypeName, el.Name, (r.left, r.top, r.width(), r.height()))))
        return out

    def editor_scroll(self):
        el = self._editor()
        pattern = el and el.GetPattern(ui.PatternId.ScrollPattern)
        if pattern and pattern.VerticalScrollPercent >= 0:
            return float(pattern.VerticalScrollPercent)
        if el:  # Classic Notepad has a Win32 scroll bar and no scroll pattern.
            return float(u32.GetScrollPos(el.NativeWindowHandle, 1))
        return None

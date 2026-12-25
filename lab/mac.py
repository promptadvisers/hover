"""What a person can do at a Mac, and nothing more: look, click, type.

Hover is driven through its own windows with real mouse and key events. The
result is read from the target app, never from what Hover says about itself.
"""
import os, signal, subprocess, time
from pathlib import Path

import Quartz as Q
from ApplicationServices import (AXIsProcessTrusted, AXUIElementCopyAttributeValue,
    AXUIElementCreateApplication, AXUIElementCreateSystemWide, AXUIElementSetAttributeValue,
    AXUIElementSetMessagingTimeout, AXValueGetValue,
    kAXValueCGPointType, kAXValueCGSizeType)

APP = "/Applications/Hover.app"
BUNDLE = "app.reflexdesk.desktop"
TCC = "/Library/Application Support/com.apple.TCC/TCC.db"
EDITOR = "TextEdit"
SCROLL_FILE = "/tmp/hover-lab-scroll.txt"


def sh(*cmd, check=False, timeout=60):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode:
        raise RuntimeError(f"{cmd[0]} failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout.strip()


def pids(name):
    return [int(p) for p in sh("pgrep", "-x", name).split()]


# One unresponsive app must not stall the whole test.
AXUIElementSetMessagingTimeout(AXUIElementCreateSystemWide(), 1.0)


def attr(el, name):
    err, value = AXUIElementCopyAttributeValue(el, name, None)
    return value if err == 0 else None


def rect(el):
    p, s = attr(el, "AXPosition"), attr(el, "AXSize")
    if p is None or s is None:
        return None
    _, p = AXValueGetValue(p, kAXValueCGPointType, None)
    _, s = AXValueGetValue(s, kAXValueCGSizeType, None)
    return (p.x, p.y, s.width, s.height)


def walk(el, depth=0):
    yield el
    if depth < 40:
        for child in attr(el, "AXChildren") or []:
            yield from walk(child, depth + 1)


def label(el):
    for name in ("AXTitle", "AXDescription", "AXValue"):
        v = attr(el, name)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


class Mac:
    name = "macOS"
    type_new = f'Open {EDITOR} and type "hello from Hover" inside a new {EDITOR} document.'

    def os_version(self):
        return "macOS " + sh("sw_vers", "-productVersion")

    def install(self, dmg):
        out = sh("hdiutil", "attach", "-nobrowse", "-readonly", str(dmg), check=True, timeout=120)
        mount = next(l.split("\t")[-1] for l in out.splitlines() if "/Volumes/" in l)
        sh("rm", "-rf", APP)
        sh("ditto", f"{mount}/Hover.app", APP, check=True, timeout=120)
        sh("hdiutil", "detach", mount, "-force")
        r = subprocess.run(["spctl", "-a", "-vv", APP], capture_output=True, text=True)
        return {"trusted_by_os": r.returncode == 0, "detail": r.stderr.strip().splitlines()[:3]}

    def grant(self):
        """Give the installed app the switches a person turns on in System
        Settings. Only possible on a disposable machine without SIP."""
        if "disabled" not in sh("csrutil", "status"):
            raise RuntimeError("System Integrity Protection is on. Refusing to touch permissions.")
        if not AXIsProcessTrusted():
            raise RuntimeError("The test runner itself cannot read other apps on this machine.")
        req = subprocess.run(["codesign", "-d", "-r-", APP], capture_output=True, text=True)
        rule = next(l[len("designated => "):] for l in (req.stdout + req.stderr).splitlines()
                    if l.startswith("designated => "))
        subprocess.run(["csreq", "-r-", "-b", "/tmp/hover.req"], input=rule, text=True, check=True)
        blob = Path("/tmp/hover.req").read_bytes().hex()
        for service in ("Accessibility", "ScreenCapture", "ListenEvent", "PostEvent"):
            sh("sudo", "-n", "sqlite3", TCC,
               "INSERT OR REPLACE INTO access (service,client,client_type,auth_value,auth_reason,"
               f"auth_version,csreq,flags) VALUES('kTCCService{service}','{BUNDLE}',0,2,4,1,X'{blob}',0);",
               check=True)
        sh("sudo", "-n", "pkill", "-x", "tccd")
        time.sleep(1)

    # Hover

    def start(self, profile):
        self.stop()
        # Never set HOVER_ALLOW_CAPTURE here. It makes Hover see its own bar and
        # card in its screen checks, and it then discards every approved action.
        # Screenshots will not show Hover. The log records what it said instead.
        env = ["--env", f"HOVER_DATA_DIR={profile}", "--env", "HOVER_ENV_FILE=/dev/null"]
        sh("open", "-n", *env, "-a", APP, check=True)

    def stop(self):
        for p in pids("reflexdesk"):
            os.kill(p, signal.SIGKILL)
        time.sleep(0.5)

    def running(self):
        return bool(pids("reflexdesk"))

    def controls(self):
        """Every visible control in Hover's windows: (role, label, rect, enabled)."""
        found = []
        for pid in pids("reflexdesk")[:1]:
            for window in attr(AXUIElementCreateApplication(pid), "AXWindows") or []:
                for el in walk(window):
                    box = rect(el)
                    if box and box[2] > 1 and box[3] > 1:
                        found.append((attr(el, "AXRole"), label(el), box, attr(el, "AXEnabled") is not False))
        return found

    def on_screen(self):
        """Hover windows the window server is really drawing, front to back."""
        out = []
        options = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
        for w in Q.CGWindowListCopyWindowInfo(options, Q.kCGNullWindowID):
            b = w["kCGWindowBounds"]
            out.append((w.get("kCGWindowOwnerName"), w.get("kCGWindowLayer"), w.get("kCGWindowAlpha"),
                        (b["X"], b["Y"], b["Width"], b["Height"]), w.get("kCGWindowOwnerPID")))
        return out

    def system_prompt(self):
        """A dialog macOS itself put on screen, as (what it asks, Allow button)."""
        skip = {"Hover", EDITOR, "Window Server", "Dock", "Control Center", "Spotlight", "Finder",
                "SystemUIServer", "Terminal", "TextInputMenuAgent"}
        for pid in {w[4] for w in self.on_screen() if w[0] not in skip}:
            words, allow = [], None
            for window in attr(AXUIElementCreateApplication(pid), "AXWindows") or []:
                for el in walk(window):
                    role, text = attr(el, "AXRole"), label(el)
                    if role == "AXButton" and text in ("Allow", "OK"):
                        allow = rect(el)
                    elif role == "AXStaticText" and text:
                        words.append(text)
            if allow:
                return " ".join(words)[:200], allow
        return None

    def summon(self):
        self.key(49, Q.kCGEventFlagMaskAlternate)  # Option+Space, the shortcut in the docs

    # Hands

    def click(self, box):
        at = (box[0] + box[2] / 2, box[1] + box[3] / 2)
        for kind in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, kind, at, Q.kCGMouseButtonLeft))
            time.sleep(0.06)

    def key(self, code, flags=0):
        for down in (True, False):
            e = Q.CGEventCreateKeyboardEvent(None, code, down)
            Q.CGEventSetFlags(e, flags)
            Q.CGEventPost(Q.kCGHIDEventTap, e)
            time.sleep(0.03)

    def write(self, text):
        for ch in text:
            for down in (True, False):
                e = Q.CGEventCreateKeyboardEvent(None, 0, down)
                Q.CGEventSetFlags(e, 0)
                Q.CGEventKeyboardSetUnicodeString(e, len(ch), ch)
                Q.CGEventPost(Q.kCGHIDEventTap, e)
            time.sleep(0.02)

    def enter(self):
        self.key(36)

    def shot(self, path):
        sh("screencapture", "-x", str(path))

    # The target app

    def close_editor(self):
        for p in pids(EDITOR):
            os.kill(p, signal.SIGKILL)
        home = Path.home() / "Library"
        sh("rm", "-rf", str(home / "Containers/com.apple.TextEdit/Data/Library/Autosave Information"),
           str(home / "Saved Application State/com.apple.TextEdit.savedState"))
        for key, kind, value in (("ApplePersistenceIgnoreState", "-bool", "YES"), ("RichText", "-int", "0"),
                                 ("NSShowAppCentricOpenPanelInsteadOfUntitledFile", "-bool", "NO"),
                                 ("NSAutomaticCapitalizationEnabled", "-bool", "NO")):
            sh("defaults", "write", "com.apple.TextEdit", key, kind, value)
        time.sleep(0.5)

    def open_blank(self):
        self.close_editor()
        sh("open", "-a", EDITOR)

    def open_long(self):
        self.close_editor()
        Path(SCROLL_FILE).write_text("".join(f"Line {i}\n" for i in range(1, 400)))
        sh("open", "-a", EDITOR, SCROLL_FILE)

    def focus_editor(self):
        for p in pids(EDITOR)[:1]:
            AXUIElementSetAttributeValue(AXUIElementCreateApplication(p), "AXFrontmost", True)

    def _editor(self, role):
        for p in pids(EDITOR)[:1]:
            for window in attr(AXUIElementCreateApplication(p), "AXWindows") or []:
                for el in walk(window):
                    if attr(el, "AXRole") == role:
                        yield el

    def editor_open(self):
        return bool(pids(EDITOR)) and any(True for _ in self._editor("AXTextArea"))

    def editor_text(self):
        return next((attr(el, "AXValue") or "" for el in self._editor("AXTextArea")), None)

    def editor_parts(self):
        """Everything the document window exposes, to see what changed and when."""
        out = []
        for p in pids(EDITOR)[:1]:
            for window in attr(AXUIElementCreateApplication(p), "AXWindows") or []:
                for el in walk(window):
                    out.append((attr(el, "AXRole"), attr(el, "AXSubrole"), attr(el, "AXTitle"),
                                attr(el, "AXDescription"), attr(el, "AXEnabled"), rect(el)))
        return [str(x) for x in out]

    def editor_scroll(self):
        return next((float(attr(el, "AXValue") or 0) for el in self._editor("AXScrollBar")
                     if attr(el, "AXOrientation") == "AXVerticalOrientation"), None)

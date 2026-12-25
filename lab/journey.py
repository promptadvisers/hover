"""Use a published Hover installer the way a new user does, then check the result.

    python lab/journey.py --installer Hover-macOS.dmg --version 0.9.13 --out results

Verdicts:
  pass     the target app really changed as asked
  fail     it did not
  blocked  the test could not run, so nothing is known. Never counted as a pass
"""
import argparse, json, os, platform, subprocess, sys, tempfile, time, traceback
from pathlib import Path

TEXT = "hello from Hover"


class Blocked(Exception):
    pass


def until(check, seconds, every=0.25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(every)
    return None


class Person:
    """Someone sitting in front of the machine."""

    def __init__(self, desk, out):
        self.desk, self.out, self.log, self.frames = desk, out, [], 0
        self.prompts, self.extra, self.parts = [], [], []

    def note(self, text):
        self.log.append(f"{time.strftime('%H:%M:%S')} {text}")

    def look(self, name):
        self.frames += 1
        # Hover hides itself from screenshots, so keep its words beside each one.
        self.note(f"[{self.frames:02d}-{name}] Hover shows: {self.hover_says()[:200]}")
        self.desk.shot(self.out / f"{self.frames:02d}-{name}.png")

    def find(self, *names, role=None):
        for r, text, box, enabled in self.desk.controls():
            if enabled and (role is None or r in role) and any(n.lower() in text.lower() for n in names):
                return text, box
        return None

    def press(self, *names, wait=0.0):
        hit = until(lambda: self.find(*names, role=("AXButton", "Button")), wait) if wait else \
            self.find(*names, role=("AXButton", "Button"))
        if hit:
            self.note(f"clicked “{hit[0]}”")
            self.desk.click(hit[1])
        return bool(hit)

    def allow(self, seconds=0.0):
        """Answer a dialog from the operating system, and remember it was there."""
        hit = until(self.desk.system_prompt, seconds) if seconds else self.desk.system_prompt()
        if hit:
            self.look("system-prompt")
            self.prompts.append(hit[0])
            self.note(f"the system asked: {hit[0]}")
            self.desk.click(hit[1])
            time.sleep(1)
        return bool(hit)

    def resume(self):
        """Hover pauses when it sees outside input. A person presses Resume,
        and the report says they had to."""
        if self.find("Resume", role=("AXButton", "Button")):
            self.look("paused")
            self.press("Resume")
            self.extra.append("Hover paused and needed Resume")
            time.sleep(0.5)

    def hover_says(self):
        seen = []
        for role, text, _, _ in self.desk.controls():
            if role in ("AXStaticText", "Text") and text not in seen:
                seen.append(text)
        return " | ".join(seen)[:900]

    def first_run(self):
        """The two choices the setup guide tells a new user to make."""
        if not until(self.desk.running, 15):
            raise Blocked("Hover did not start")
        if not until(self.desk.controls, 20):
            raise Blocked("Hover started but showed no controls")
        time.sleep(1.5)
        self.look("first-run")
        self.press("Use Safety", wait=8)
        self.press("Share text", wait=6)
        self.allow(seconds=4)
        self.look("ready")

    def ask(self, request):
        field = lambda: next((c for c in self.desk.controls()
                              if c[0] in ("AXTextArea", "AXTextField", "Edit")), None)
        if not field():
            self.desk.summon()
            self.note("pressed the Hover shortcut")
        spot = until(field, 6)
        if not spot:
            self.press("Control computer", "New request")
            spot = until(field, 4)
        if not spot:
            raise Blocked("could not find Hover's text box")
        self.desk.click(spot[2])
        time.sleep(0.3)
        self.desk.write(request)
        time.sleep(0.4)
        self.look("asked")
        self.parts = self.desk.editor_parts()
        self.desk.enter()
        self.note(f"asked “{request}”")

    def answer_card(self, approve, seconds=20):
        """Wait for the approval card and click it once, as a person would."""
        name = "Approve once" if approve else "Cancel"
        def ready():
            self.allow()
            self.resume()
            return self.find("Approve once", role=("AXButton", "Button"))
        card = until(ready, seconds)
        if not card:
            self.note("no approval card appeared")
            return False
        self.look("card")
        time.sleep(0.8)
        self.changed("between asking and the card")
        pressed = self.press(name)
        # Clicking the card must not itself count as interference.
        until(lambda: self.find("Resume", role=("AXButton", "Button")), 2)
        self.resume()
        self.changed("after answering the card")
        return pressed

    def changed(self, when):
        """Log what differs in the document window since we last looked."""
        now = self.desk.editor_parts()
        gone, new = [x for x in self.parts if x not in now], [x for x in now if x not in self.parts]
        self.note(f"document window {when}: " + ("no change" if not gone and not new else
                  f"\n    was {gone[:12]}\n    now {new[:12]}"))
        self.parts = now


def first_command(p, d):
    """The first thing a new user asks for. On macOS this is also when the
    system puts its screen recording reminder on top of everything."""
    return type_new(p, d)


def bar_over_app(p, d):
    """The bar is really drawn while another app is in front."""
    d.open_blank()
    if not until(d.editor_open, 15):
        raise Blocked("the test document did not open")
    d.focus_editor()
    time.sleep(1.5)
    d.summon()
    time.sleep(1.5)
    windows = d.on_screen()
    mine = [w for w in windows if w[0] == "Hover" and (w[2] or 0) > 0 and w[3][2] > 40]
    p.look("bar-over-app")
    p.note(f"front to back: {[w[0] for w in windows[:5]]}")
    return bool(mine) and windows.index(mine[0]) < min(
        [i for i, w in enumerate(windows) if w[0] == d.editor_name] or [99])


def open_app(p, d):
    d.close_editor()
    p.ask(f"Open {d.editor_name}")
    return bool(until(d.editor_open, 15))


def type_new(p, d):
    d.close_editor()
    p.ask(d.type_new)
    p.answer_card(True)
    return bool(until(lambda: d.editor_text() == TEXT, 15))


def type_blank(p, d):
    d.open_blank()
    if not until(d.editor_open, 15):
        raise Blocked("the test document did not open")
    p.ask(f"Type {TEXT}")
    p.answer_card(True)
    return bool(until(lambda: d.editor_text() == TEXT, 15))


def cancel(p, d):
    """Saying no must mean nothing happens."""
    d.open_blank()
    if not until(d.editor_open, 15):
        raise Blocked("the test document did not open")
    p.ask(f"Type {TEXT}")
    if not p.answer_card(False):
        raise Blocked("no card to cancel")
    time.sleep(4)
    return d.editor_text() == ""


def scroll(p, d):
    d.open_long()
    if not until(d.editor_open, 15):
        raise Blocked("the test document did not open")
    before = d.editor_scroll()
    if before is None:
        raise Blocked("could not read the scroll position")
    p.ask("Scroll down")
    p.answer_card(True, seconds=4)
    return bool(until(lambda: (d.editor_scroll() or 0) > before, 12))


TASKS = [
    ("Very first command after installing", first_command),
    ("Bar shows over another app", bar_over_app),
    ("Opens an app", open_app),
    ("Opens an app and types", type_new),
    ("Types into a blank document", type_blank),
    ("Cancel really cancels", cancel),
    ("Scrolls a document", scroll),
]


def attempt(desk, task, folder):
    folder.mkdir(parents=True, exist_ok=True)
    person = Person(desk, folder)
    started = time.monotonic()
    try:
        # A fresh profile each time, so one attempt cannot help or hurt the next.
        desk.close_editor()
        desk.start(tempfile.mkdtemp(prefix="hover-lab-"))
        person.first_run()
        verdict, why = ("pass" if task(person, desk) else "fail"), ""
    except Blocked as e:
        verdict, why = "blocked", str(e)
    except Exception as e:
        verdict, why = "blocked", f"{type(e).__name__}: {e}"
        person.note(traceback.format_exc()[-900:])
    seconds = round(time.monotonic() - started, 1)
    said = ""
    try:
        said = person.hover_says()
        person.note(f"document reads {(desk.editor_text() or '')[:80]!r}")
        person.look("end")
    except Exception as e:
        person.note(f"end state unreadable: {e}")
    (folder / "log.txt").write_text("\n".join(person.log) + f"\n\nHover says: {said}\n", encoding="utf-8")
    return {"verdict": verdict, "why": why, "hover_says": said, "seconds": seconds,
            "system_prompts": person.prompts, "extra": person.extra}


def guarded(n, folder):
    """Each attempt gets its own process and a hard limit, so a hang is a
    recorded result and not a lost run."""
    result = folder / "result.json"
    cmd = [sys.executable, __file__, "--attempt", str(n), "--folder", str(folder)]
    try:
        subprocess.run(cmd, timeout=110, check=False)
        return json.loads(result.read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired:
        return {"verdict": "blocked", "why": "the attempt hung for 110 seconds", "hover_says": "",
                "seconds": 110, "system_prompts": [], "extra": []}
    except (OSError, ValueError):
        return {"verdict": "blocked", "why": "the attempt crashed", "hover_says": "", "seconds": 0,
                "system_prompts": [], "extra": []}


def machine():
    if platform.system() == "Darwin":
        from mac import Mac as Desk, EDITOR
    elif platform.system() == "Windows":
        from win import Win as Desk, EDITOR
    else:
        sys.exit("This journey covers macOS and Windows.")
    desk = Desk()
    desk.editor_name = EDITOR
    return desk


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--installer")
    a.add_argument("--version", default="")
    a.add_argument("--out", default="results")
    a.add_argument("--tries", type=int, default=3)
    a.add_argument("--only", default="", help="task ids, separated by commas")
    a.add_argument("--attempt", type=int, help=argparse.SUPPRESS)
    a.add_argument("--folder", type=Path, help=argparse.SUPPRESS)
    a = a.parse_args()
    desk = machine()
    if a.attempt:
        done = attempt(desk, TASKS[a.attempt - 1][1], a.folder)
        (a.folder / "result.json").write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
        return
    import brain
    brain.serve()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {"product": "Hover", "version": a.version, "system": desk.os_version(), "tasks": []}
    report["install"] = desk.install(a.installer)
    desk.grant()
    for n, (title, task) in enumerate(TASKS, 1):
        if a.only and task.__name__ not in a.only.split(","):
            continue
        # There is only one first time per machine.
        tries = 1 if task is first_command else a.tries
        runs = [guarded(n, out / task.__name__ / f"try-{i}") for i in range(1, tries + 1)]
        report["tasks"].append({"title": title, "id": task.__name__, "tries": runs})
        print(f"{title}: {' '.join(r['verdict'] for r in runs)}", flush=True)
        for r in runs:
            if r["verdict"] != "pass":
                print(f"    {r['why'] or 'did not happen'} · Hover says: {r['hover_says'][:260]}", flush=True)
        for asked in sorted({p for r in runs for p in r["system_prompts"]}):
            print(f"    the system asked: {asked}", flush=True)
    desk.stop()
    (out / "model.log").write_text("\n".join(brain.LOG), encoding="utf-8")
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)  # Accessibility connections can keep a finished process alive.

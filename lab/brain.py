"""A stand-in for a local model, on the port where Ollama normally listens.

It always gives the obviously right answer. If Hover still fails, the fault is
in Hover and not in a model having a bad day. It cannot show whether real
models cope with Hover's prompts. That needs a separate run with a real one.
"""
import json, re, socket, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = []


def after(prompt, name):
    """The JSON value that follows a label in Hover's prompt."""
    at = prompt.rfind(name)
    if at < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(prompt[at + len(name):].lstrip())[0]
    except ValueError:
        return None


def next_move(prompt):
    goal = after(prompt, "User goal:") or ""
    done = after(prompt, "Actions already taken in this run:") or []
    screen = after(prompt, "Current screen:") or {}
    text = re.search(r'type ["“]?(.+?)["”]?(?: (?:inside|in|into) .*)?$', goal.rstrip("."), re.I)
    app = re.match(r"(?:open|launch) (\w+)", goal, re.I)
    typed = any("typ" in str(a).lower() for a in done)
    if app and not done and app[1].lower() not in str(screen.get("app", "")).lower():
        return {"action": "open_app", "app": app[1], "reason": "Opening the app"}
    if text and not typed:
        for el in screen.get("elements", []):
            role = str(el[3]).lower()
            if any(r in role for r in ("text area", "textarea", "textbox", "document", "edit", "text field", "textfield")):
                return {"action": "type", "target": el[0], "goal": f"Type into {el[1] or 'the document'}",
                        "text": text[1], "submit": False, "reason": "Typing"}
        return {"action": "wait", "ms": 700, "reason": "Waiting for the document"}
    if goal.lower().startswith("scroll") and not done:
        return {"action": "scroll", "direction": "down", "reason": "Scrolling"}
    return {"action": "done", "answer": "Finished."}


def reply(prompt):
    if "Decide the SINGLE best next action" in prompt:
        return next_move(prompt)
    if '"choice":"one option key"' in prompt:
        options = after(prompt, "Options:") or {}
        goal = str(after(prompt, "Goal:") or "").lower()
        real = [k for k in options if k not in ("escalate_planner", "none")]
        if goal.startswith("type"):
            real.sort(key=lambda k: not re.search(r"text|document|edit", str(options[k]), re.I))
        elif goal.startswith("scroll"):
            real.sort(key=lambda k: "scroll" not in (k + str(options[k])).lower())
        return {"choice": real[0] if real else "escalate_planner", "confidence": 0.95, "external": 0.05,
                "injection": 0.0, "previous": 1.0, "clarity": 2.0}
    return {"answer": "OK"}


class Handler(BaseHTTPRequestHandler):
    def _send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send({"object": "list", "data": [{"id": "qwen3:0.6b", "object": "model"}],
                    "models": [{"name": "qwen3:0.6b", "model": "qwen3:0.6b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        parts = []
        for m in body.get("messages", []):
            c = m.get("content")
            parts += [c] if isinstance(c, str) else [p.get("text", "") for p in c or []]
        prompt = "\n".join(parts)
        answer = json.dumps(reply(prompt))
        LOG.append(f"ASKED {prompt[-1500:]}\nANSWERED {answer}\n")
        self._send({"id": "lab", "object": "chat.completion", "model": body.get("model", ""),
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": answer}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})

    def log_message(self, *_):
        pass


class Server(ThreadingHTTPServer):
    def server_bind(self):
        # The default looks up this machine's name on the local network, which
        # makes macOS ask the user about "devices on local networks".
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = "localhost", self.server_address[1]


def serve(port=11434):
    server = Server(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USAGE = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}


@dataclass(frozen=True, slots=True)
class Call:
    model: str
    tools: int
    text: str
    messages: list
    names: frozenset


class StubModel(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.calls = []
        self.answer = lambda model, asked: f"answer by {model}"
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.send_json({"object": "list", "data": []})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        request = json.loads(self.rfile.read(length))
        model = request["model"]
        asked = [
            str(message["content"])
            for message in request["messages"]
            if message["role"] == "user"
        ]
        tools = request.get("tools") or []
        names = frozenset(tool["function"]["name"] for tool in tools)
        self.server.calls.append(
            Call(model, len(tools), asked[-1], request["messages"], names)
        )
        said = self.server.answer(model, asked[-1])
        if said is None:
            self.send_error(400)
            return
        answer = {"role": "assistant"}
        answer |= said if isinstance(said, dict) else {"content": said}
        reason = "tool_calls" if "tool_calls" in answer else "stop"
        if not request.get("stream"):
            choice = {"index": 0, "message": answer, "finish_reason": reason}
            self.send_json(
                {"object": "chat.completion", "choices": [choice], "usage": USAGE}
            )
            return
        chunks = [
            {"choices": [{"index": 0, "delta": answer, "finish_reason": None}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]},
            {"choices": [], "usage": USAGE},
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for chunk in chunks:
            chunk |= {"id": "invented", "object": "chat.completion.chunk"}
            chunk["model"] = model
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.close_connection = True

    def send_json(self, body):
        payload = json.dumps({"id": "invented", "model": "invented"} | body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

"""Tiny fake Ollama server for tests/demos (NOT a language model).

It echoes the first retrieved source for chat prompts and writes a short
sectioned explanation for explanation prompts. With HALLUCINATE=1 the first
attempt deliberately includes an invented score, year and name so the grounding
guard can be exercised; a retry ("previous attempt") comes back clean.
"""
import json, os, re, sys
from http.server import BaseHTTPRequestHandler, HTTPServer


def chat_answer(prompt: str) -> str:
    srcs = re.findall(r"^\[(\d+)\] \(([^)]*)\) (.+)\n?(.*)$", prompt.split("SOURCES", 1)[-1], re.M)
    if not srcs:
        return "**General background (not from the archive):** This is a general explanation."
    n, _meta, title, excerpt = srcs[0]
    text = f"**From the sources:** {title} [{n}]. {excerpt.split('. ')[0].strip()} [{n}]."
    if os.environ.get("HALLUCINATE") == "1":
        text += " Manchester United were beaten 7-0 by Arsenal in 1999 [1]. Gary Neville said \"this is the worst team I have ever seen\" [1]."
    text += "\n**Analysis:** This suggests the story is still developing.\n**Not confirmed:** The sources do not give further detail.\n\n**Sources:** 1. Invented"
    return text


def explain_answer(prompt: str) -> str:
    material = prompt.split("PUBLISHER MATERIAL:", 1)[1].split("END OF PUBLISHER MATERIAL")[0].strip()
    first = re.split(r"(?<=[.!?])\s+", material)[0]
    out = f"## What happened?\n{first}\n\n## Why does it matter?\nIt may affect readers who follow this story.\n"
    if os.environ.get("HALLUCINATE") == "1" and "previous attempt" not in prompt:
        out += "\n## Background\nThe club paid 85 million in 2012 under Sir Alex Ferguson.\n"
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, obj, code=200):
        data = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        self._send({"models": [{"name": os.environ.get("OLLAMA_MODEL", "gemma3:1b")}]})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body.get("prompt", "")
        if os.environ.get("FAIL") == "1":
            return self._send({"error": "boom"}, 500)
        text = explain_answer(prompt) if "PUBLISHER MATERIAL:" in prompt else chat_answer(prompt)
        self._send({"response": text, "done": True})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 11500), Handler).serve_forever()

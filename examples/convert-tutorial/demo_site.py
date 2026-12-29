"""A tiny shop to record and load test. Run: python demo_site.py"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

PORT = 8000
PASSWORD = "s3cret-pass"


def page(title, body):
    return f"""<html><head><title>{title}</title></head><body>
<h1>{title}</h1>{body}</body></html>""".encode()


class Shop(BaseHTTPRequestHandler):
    def _reply(self, status, body=b"", headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, body):
        self._reply(200, body, [("Content-Type", "text/html")])

    def _signed_in(self):
        return "session=ok" in self.headers.get("Cookie", "")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            self._html(page("Shop", '<a href="/login">Sign in</a>'))
        elif path == "/login":
            self._html(
                page(
                    "Sign in",
                    '<form method="post" action="/login">'
                    '<label>Email <input name="email"></label>'
                    '<label>Password <input name="password" type="password"></label>'
                    "<button>Log in</button></form>",
                )
            )
        elif path == "/basket":
            if not self._signed_in():
                return self._reply(302, headers=[("Location", "/login")])
            self._html(
                page(
                    "Basket",
                    '<p id="items">Loading</p><script>'
                    "fetch('/api/basket').then(r => r.json()).then(d =>"
                    " document.getElementById('items').textContent ="
                    " d.items.length + ' items')</script>",
                )
            )
        elif path == "/api/basket":
            if not self._signed_in():
                return self._reply(401)
            body = json.dumps({"items": ["tea", "cake"]}).encode()
            self._reply(200, body, [("Content-Type", "application/json")])
        else:
            self._reply(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode())
        if self.path == "/login" and form.get("password") == [PASSWORD]:
            # Sign-in redirects to the basket, as many real sites do
            self._reply(
                302,
                headers=[
                    ("Location", "/basket"),
                    ("Set-Cookie", "session=ok; Path=/"),
                ],
            )
        else:
            self._reply(403, page("Wrong password", ""))

    def log_message(self, fmt, *args):
        print(f"{self.command} {self.path} -> {args[1]}")


print(f"Shop on http://127.0.0.1:{PORT}/  (password: {PASSWORD})")
ThreadingHTTPServer(("127.0.0.1", PORT), Shop).serve_forever()

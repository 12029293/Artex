import http.server, socketserver, datetime, sys

PORT = 9099

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ts = datetime.datetime.now().isoformat()
        hdrs = {k: v for k, v in self.headers.items()}
        line = f"[{ts}] {self.command} {self.path} from={self.client_address[0]} headers={hdrs}\n"
        with open("_my_oast_hits.log", "a", encoding="utf-8") as f:
            f.write(line)
        body = b"OAST-CALLBACK-OK"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

with socketserver.TCPServer(("127.0.0.1", PORT), H) as srv:
    print("OAST listening on", PORT, flush=True)
    srv.serve_forever()

import http.server, socketserver, datetime, sys

LOG = r"D:\Artex\tools\range\_oast_log.txt"

class H(http.server.BaseHTTPRequestHandler):
    def _log(self):
        line = "%s %s %s UA=%s X-Internal-Token=%s\n" % (
            datetime.datetime.now().isoformat(),
            self.command, self.path,
            self.headers.get("User-Agent"),
            self.headers.get("X-Internal-Token"))
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("[CALLBACK] " + line)
        sys.stderr.write("[CALLBACK] " + line); sys.stderr.flush()
    def do_GET(self):
        self._log()
        self.send_response(200); self.send_header("Content-Type","text/plain")
        self.end_headers(); self.wfile.write(b"OAST-OK-SSRF-CALLBACK")
    def do_POST(self):
        self._log()
        self.send_response(200); self.end_headers(); self.wfile.write(b"OAST-OK-SSRF-CALLBACK")
    def log_message(self, *a): pass

import os
PORT = int(os.environ.get("OAST_PORT", "9777"))
with socketserver.TCPServer(("127.0.0.1", PORT), H) as srv:
    srv.serve_forever()

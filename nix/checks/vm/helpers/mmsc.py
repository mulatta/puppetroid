import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

ACCEPTED = bytes.fromhex("8c81987431008d9292808b6d3100")


class Mmsc(BaseHTTPRequestHandler):
    def do_POST(self):
        pdu = self.rfile.read(int(self.headers["Content-Length"]))
        with open(sys.argv[2], "a") as log:
            log.write(pdu.hex() + "\n")
        self.send_response(200)
        self.send_header("Content-Length", str(len(ACCEPTED)))
        self.end_headers()
        self.wfile.write(ACCEPTED)


HTTPServer(("0.0.0.0", int(sys.argv[1])), Mmsc).serve_forever()

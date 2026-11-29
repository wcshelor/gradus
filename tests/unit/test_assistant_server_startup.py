import contextlib
import io
import json
import re
import socket
import socketserver
import threading
import time
import urllib.request

from gradus.app import assistant_server


def _start_server(port=0):
    buf = io.StringIO()

    def target():
        with contextlib.redirect_stdout(buf):
            assistant_server.run_server(port)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    deadline = time.time() + 5.0
    while time.time() < deadline and "URL:" not in buf.getvalue():
        time.sleep(0.05)
    output = buf.getvalue()
    match = re.search(r"http://127\.0\.0\.1:(\d+)/", output)
    assert match, output
    port = int(match.group(1))
    return thread, buf, port


def _stop_server(thread):
    assistant_server.shutdown_server()
    thread.join(timeout=5.0)
    assert not thread.is_alive()


def test_normal_startup_port_zero_reports_bound_url():
    thread, buf, port = _start_server(0)
    try:
        output = buf.getvalue()
        assert "Gradus assistant demo:" in output
        assert f"URL: http://127.0.0.1:{port}/" in output
        assert port != 0
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as response:
            data = json.loads(response.read())
        assert data == {"status": "ok", "service": "gradus-assistant-demo"}
    finally:
        _stop_server(thread)


def test_already_running_gradus_instance():
    thread, buf, port = _start_server(0)
    try:
        url = f"http://127.0.0.1:{port}/"
        second_buf = io.StringIO()
        with contextlib.redirect_stdout(second_buf):
            assistant_server.run_server(port)
        second_output = second_buf.getvalue()
        assert "already running" in second_output.lower()
        assert url in second_output
        assert "not terminated" in second_output.lower()
        # First instance remains healthy.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as response:
            assert response.status == 200
    finally:
        _stop_server(thread)


def test_unrelated_listener_is_not_gradus():
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.recv(1024)
            self.request.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")

    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    listener_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    listener_thread.start()
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assistant_server.run_server(port)
        output = buf.getvalue()
        assert "already in use" in output.lower()
        assert "already running" not in output.lower()
        assert "not terminated" in output.lower()
    finally:
        httpd.shutdown()
        httpd.server_close()
        listener_thread.join(timeout=5.0)


def test_graceful_shutdown_releases_port_and_restart():
    thread, buf, port = _start_server(0)
    _stop_server(thread)

    # The released port must be bindable again immediately.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))

    # Restart on the same port and verify it serves.
    thread2, buf2, port2 = _start_server(port)
    try:
        assert port2 == port
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as response:
            data = json.loads(response.read())
        assert data["service"] == "gradus-assistant-demo"
    finally:
        _stop_server(thread2)
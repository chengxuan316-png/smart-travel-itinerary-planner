"""Calls to the gateway share kept-alive connections, and still work when the
gateway closes them (idle timeout, restart). Uses a real local HTTP server,
since connection reuse is invisible to a mock transport."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import settings
from app.llm import gateway

REPLY = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode()


class FakeGateway:
    def __init__(self):
        self.ports = []          # client port of each request: one port per TCP connection
        self.close_after = False  # drop the connection after answering, without saying so
        self.delay = 0.0
        self.active = 0           # requests being answered right now
        self.most_active = 0
        self.lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"   # keep-alive, like the real gateway

            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers["Content-Length"]))
                with fake.lock:
                    fake.ports.append(self.client_address[1])
                    fake.active += 1
                    fake.most_active = max(fake.most_active, fake.active)
                time.sleep(fake.delay)
                with fake.lock:
                    fake.active -= 1
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(REPLY)))
                self.end_headers()
                self.wfile.write(REPLY)
                if fake.close_after:
                    self.close_connection = True

            def log_message(self, *_):
                pass

        ThreadingHTTPServer.request_queue_size = 128  # many connections at once in the limit tests
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"


@pytest.fixture
def fake(monkeypatch):
    server = FakeGateway()
    monkeypatch.setattr(settings, "llm_gateway_url", server.url)
    monkeypatch.setattr(settings, "llm_gateway_key", "sk-gw-test")
    yield server
    server.server.shutdown()


def ask(timeout=5.0):
    return gateway.chat([{"role": "user", "content": "hi"}], "deepseek-flash", timeout=timeout)


def test_consecutive_calls_reuse_one_connection(fake):
    for _ in range(4):
        assert ask().message["content"] == "ok"
    assert len(fake.ports) == 4 and len(set(fake.ports)) == 1


def test_a_connection_the_gateway_closed_is_replaced_not_failed(fake):
    fake.close_after = True   # what an idle timeout or a restart looks like from here
    for _ in range(3):
        assert ask().message["content"] == "ok"
        time.sleep(0.1)
    assert len(set(fake.ports)) == 3


def test_concurrent_calls_each_get_a_connection(fake):
    fake.delay = 0.2
    results = []
    threads = [threading.Thread(target=lambda: results.append(ask())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 4 and len(set(fake.ports)) == 4
    ask()  # and afterwards they are kept for reuse
    assert len(set(fake.ports)) == 4


def test_each_call_keeps_its_own_timeout_on_the_shared_client(fake):
    assert ask(timeout=5.0)          # opens the shared client with a long-timeout call first
    fake.delay = 1.0
    with pytest.raises(gateway.GatewayUnavailable, match="timed out"):
        ask(timeout=0.3)


# ---- the pool's limits: configured on the transport, which owns the pool.
# Given to httpx.Client next to a transport they were silently ignored once,
# and the pool ran on httpx's defaults (100 connections, 20 idle, 5 s).

def burst(n):
    results = []
    threads = [threading.Thread(target=lambda: results.append(ask())) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == n


def test_the_pool_is_built_with_the_configured_limits():
    pool = gateway._http_client()._transport._pool
    assert pool._max_connections == 32
    assert pool._max_keepalive_connections == 8
    assert pool._keepalive_expiry == 15.0


def test_no_more_than_32_requests_are_open_at_once(fake):
    fake.delay = 0.3
    burst(40)
    assert fake.most_active == 32


def test_at_most_8_idle_connections_are_kept(fake):
    fake.delay = 0.2
    burst(12)
    first = set(fake.ports)
    assert len(first) == 12
    fake.ports.clear()
    burst(12)                        # 8 kept from the first burst, 4 new
    assert len(set(fake.ports) & first) == 8


def test_an_idle_connection_is_dropped_after_the_keepalive_expiry(fake, monkeypatch):
    monkeypatch.setattr(gateway, "_KEEPALIVE_SECONDS", 0.3)
    gateway.close()                  # rebuild the pool with the short expiry
    ask()
    time.sleep(0.1)
    ask()                            # within the expiry: the same connection
    time.sleep(0.6)
    ask()                            # past it: a new one
    assert len(set(fake.ports[:2])) == 1 and fake.ports[2] != fake.ports[1]

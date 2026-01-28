import json
import queue
import socket
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, Response, jsonify, render_template, request

# Allow importing the receiver utilities from the parent folder (Software/)
_SOFTWARE_DIR = Path(__file__).resolve().parents[1]
if str(_SOFTWARE_DIR) not in sys.path:
    sys.path.insert(0, str(_SOFTWARE_DIR))

import udp_receiver  # noqa: E402


app = Flask(
    __name__,
    template_folder=str(Path(__file__).parent / "templates"),
    static_folder=str(Path(__file__).parent / "static"),
)


@dataclass
class ReceiverConfig:
    bind: str = "0.0.0.0"
    port: int = 5001
    window: int = 1024
    fft_bins: int = 64
    fft_every: int = 1
    timeout_s: float = 1.0


class PubSub:
    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=32)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass

    def publish(self, msg: Dict[str, Any]) -> None:
        with self._lock:
            subscribers = list(self._subscribers)

        for q in subscribers:
            try:
                q.put_nowait(msg)
            except queue.Full:
                # Drop oldest so we keep the stream moving.
                try:
                    _ = q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass


class UdpFeatureReceiver:
    def __init__(self, cfg: ReceiverConfig, pubsub: PubSub):
        self.cfg = cfg
        self.pubsub = pubsub
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sock: Optional[socket.socket] = None

        self._lock = threading.Lock()
        self._running = False

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True

        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="udp-feature-receiver", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        th = self._thread
        if th is not None:
            th.join(timeout=1.5)

        with self._lock:
            self._running = False

    def _run(self) -> None:
        assembler = udp_receiver.WindowAssembler(self.cfg.window)

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(self.cfg.timeout_s)
        sock.bind((self.cfg.bind, self.cfg.port))
        self._sock = sock

        rx_windows = 0

        while not self._stop.is_set():
            try:
                data, _addr = sock.recvfrom(udp_receiver.MAX_UDP_PACKET)
            except socket.timeout:
                continue
            except OSError:
                # socket closed
                break

            pkt = udp_receiver.decode_raw_audio_packet(data)
            if pkt is None:
                continue
            if pkt.get("packet_type") != 0x01:
                continue

            window = assembler.push(pkt["node_id"], pkt["sequence"], pkt["sample_rate"], pkt["samples"])
            if window is None:
                continue

            rx_windows += 1

            rms, peak, zcr, energy = udp_receiver.compute_features(window)

            fft_mag = None
            if self.cfg.fft_bins > 0 and self.cfg.fft_every > 0 and (rx_windows % self.cfg.fft_every == 0):
                fft_mag_arr = udp_receiver.compute_fft_mag(window, self.cfg.fft_bins)
                if fft_mag_arr is not None:
                    # Make it JSON-friendly.
                    fft_mag = [float(x) for x in fft_mag_arr]

            payload: Dict[str, Any] = {
                "ts_ms": int(time.time() * 1000),
                "node_id": int(pkt["node_id"]),
                "sequence": int(pkt["sequence"]),
                "sample_rate": int(pkt["sample_rate"]),
                "window": int(self.cfg.window),
                "rms": float(rms),
                "peak": float(peak),
                "zcr": float(zcr),
                "energy": float(energy),
                "fft_mag": fft_mag,
            }

            self.pubsub.publish(payload)

        try:
            sock.close()
        except Exception:
            pass


PUBSUB = PubSub()
RECEIVER_CFG = ReceiverConfig()
RECEIVER = UdpFeatureReceiver(RECEIVER_CFG, PUBSUB)


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def api_status():
    return jsonify(
        {
            "running": RECEIVER.is_running(),
            "udp_bind": RECEIVER_CFG.bind,
            "udp_port": RECEIVER_CFG.port,
            "window": RECEIVER_CFG.window,
            "fft_bins": RECEIVER_CFG.fft_bins,
            "fft_every": RECEIVER_CFG.fft_every,
        }
    )


@app.post("/api/start")
def api_start():
    body = request.get_json(silent=True) or {}

    # Allow overriding UDP params from the UI.
    RECEIVER_CFG.bind = str(body.get("bind", RECEIVER_CFG.bind))
    RECEIVER_CFG.port = int(body.get("port", RECEIVER_CFG.port))
    RECEIVER_CFG.window = int(body.get("window", RECEIVER_CFG.window))
    RECEIVER_CFG.fft_bins = int(body.get("fft_bins", RECEIVER_CFG.fft_bins))
    RECEIVER_CFG.fft_every = int(body.get("fft_every", RECEIVER_CFG.fft_every))

    RECEIVER.start()
    return jsonify({"ok": True, "running": True})


@app.post("/api/stop")
def api_stop():
    RECEIVER.stop()
    return jsonify({"ok": True, "running": False})


@app.get("/api/stream")
def api_stream():
    q = PUBSUB.subscribe()

    def gen():
        try:
            # Quick initial ping so the client marks the stream as open.
            yield "event: hello\ndata: {}\n\n"

            while True:
                try:
                    msg = q.get(timeout=1.0)
                except queue.Empty:
                    # Keep-alive to prevent proxies/timeouts and to allow clean disconnect.
                    yield ": keepalive\n\n"
                    continue

                yield "data: " + json.dumps(msg) + "\n\n"
        except GeneratorExit:
            return
        finally:
            PUBSUB.unsubscribe(q)

    resp = Response(gen(), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


if __name__ == "__main__":
    # Dev server
    app.run(host="0.0.0.0", port=8000, debug=True, threaded=True)

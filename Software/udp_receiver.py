#!/usr/bin/env python3
"""udp_receiver.py

UDP raw-audio receiver for the updated STM32 (Cube/NetX Duo) sender.

STM32 packet format (little-endian):
  node_id (u8)
  packet_type (u8)
  sequence (u16)
  sample_rate (u16)
  sample_count (u16)
  samples (sample_count * int16)

The STM32 currently splits a 1024-sample window into multiple smaller UDP packets
(e.g., 512+512). This receiver re-assembles chunks in order (by sequence) into a
full analysis window and performs feature extraction on the Python side.
"""

import argparse
import socket
import struct
import sys
import time
from datetime import datetime

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None


HEADER_STRUCT = struct.Struct('<BBHHH')
HEADER_SIZE = HEADER_STRUCT.size
MAX_UDP_PACKET = 65535


def ts():
    return datetime.now().strftime('%H:%M:%S.%f')[:-3]


def decode_raw_audio_packet(data: bytes):
    if not data:
        return None
    if len(data) < HEADER_SIZE:
        return None

    try:
        node_id, pkt_type, seq, sample_rate, sample_count = HEADER_STRUCT.unpack_from(data, 0)
    except struct.error:
        return None

    payload_bytes = len(data) - HEADER_SIZE
    inferred_count = payload_bytes // 2

    if sample_count == 0 or sample_count > inferred_count:
        sample_count = inferred_count

    if sample_count <= 0:
        return None

    expected_bytes = HEADER_SIZE + (sample_count * 2)
    if len(data) < expected_bytes:
        return None

    if np is not None:
        samples = np.frombuffer(data, dtype='<i2', offset=HEADER_SIZE, count=sample_count)
    else:
        samples = struct.unpack_from(f'<{sample_count}h', data, HEADER_SIZE)

    return {
        'node_id': node_id,
        'packet_type': pkt_type,
        'sequence': seq,
        'sample_rate': sample_rate,
        'sample_count': sample_count,
        'samples': samples,
    }


def compute_features(samples):
    """Compute RMS, peak, ZCR, energy from int16 samples."""
    if np is None:
        if not samples:
            return 0.0, 0.0, 0.0, 0.0
        s = [float(x) for x in samples]
        peak = max(abs(x) for x in s) / 32768.0
        energy = sum((x / 32768.0) ** 2 for x in s)
        rms = (energy / len(s)) ** 0.5
        zcr = 0.0
        for a, b in zip(s, s[1:]):
            if (a >= 0) != (b >= 0):
                zcr += 1.0
        zcr /= max(1, (len(s) - 1))
        return rms, peak, zcr, energy

    if samples.size == 0:
        return 0.0, 0.0, 0.0, 0.0

    x = samples.astype(np.float32)
    x *= (1.0 / 32768.0)
    abs_x = np.abs(x)
    peak = float(abs_x.max(initial=0.0))
    energy = float(np.dot(x, x))
    rms = float(np.sqrt(energy / x.size))
    if x.size >= 2:
        zcr = float(np.mean(np.signbit(x[:-1]) != np.signbit(x[1:])))
    else:
        zcr = 0.0
    return rms, peak, zcr, energy


def compute_fft_mag(samples, bins: int):
    if np is None or bins <= 0:
        return None
    if samples.size == 0:
        return None
    x = samples.astype(np.float32)
    x *= (1.0 / 32768.0)
    mag = np.abs(np.fft.rfft(x))
    mag *= (1.0 / x.size)
    return mag[:bins]


def dominant_freq(fft_mag, sample_rate: int):
    if np is None or fft_mag is None or fft_mag.size == 0:
        return 0.0, 0.0
    if fft_mag.size <= 1:
        return 0.0, float(fft_mag[0])
    idx = int(np.argmax(fft_mag[1:]) + 1)
    n = (fft_mag.size - 1) * 2
    freq = float(idx * sample_rate / n) if n > 0 else 0.0
    return freq, float(fft_mag[idx])


class WindowAssembler:
    def __init__(self, window_samples: int):
        self.window_samples = int(window_samples)
        self._states = {}

    def push(self, node_id: int, seq: int, sample_rate: int, samples):
        st = self._states.get(node_id)
        if st is None or st['sample_rate'] != sample_rate or st['pos'] >= self.window_samples:
            st = {
                'sample_rate': sample_rate,
                'pos': 0,
                'last_seq': None,
                'buf': np.empty(self.window_samples, dtype=np.int16) if np is not None else [],
            }
            self._states[node_id] = st

        # Sequence continuity check: if we miss a packet, reset the window.
        if st['last_seq'] is not None:
            expected = (st['last_seq'] + 1) & 0xFFFF
            if seq != expected:
                st['pos'] = 0
        st['last_seq'] = seq

        if np is None:
            st['buf'].extend(samples)
            if len(st['buf']) >= self.window_samples:
                window = st['buf'][: self.window_samples]
                st['buf'] = st['buf'][self.window_samples :]
                return window
            return None

        # NumPy fast path
        s = samples
        remaining = self.window_samples - st['pos']
        take = s.size if s.size < remaining else remaining
        st['buf'][st['pos'] : st['pos'] + take] = s[:take]
        st['pos'] += take

        if st['pos'] >= self.window_samples:
            st['pos'] = 0
            return st['buf'].copy()

        return None


def main():
    ap = argparse.ArgumentParser(description='UDP raw-audio receiver + Python feature extraction')
    ap.add_argument('--bind', default='0.0.0.0')
    ap.add_argument('--port', type=int, default=5001)
    ap.add_argument('--window', type=int, default=1024, help='Analysis window size in samples (default: 1024)')
    ap.add_argument('--fft-bins', type=int, default=32, help='Compute FFT and keep first N bins (default: 32)')
    ap.add_argument('--fft-every', type=int, default=1, help='Compute FFT once every N windows (default: 1)')
    ap.add_argument('--stats-every', type=int, default=50, help='Print stats every N windows (default: 50)')
    ap.add_argument('--quiet', action='store_true', help='Suppress per-window printing')
    ap.add_argument('--timeout', type=float, default=2.0)
    args = ap.parse_args()

    if np is None:
        print('[WARN] NumPy not available; processing will be slow.')

    assembler = WindowAssembler(args.window)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(args.timeout)
    sock.bind((args.bind, args.port))

    print(f'[{ts()}] Listening on {args.bind}:{args.port} (window={args.window} samples)')
    print(f'[{ts()}] Header={HEADER_SIZE} bytes; expecting raw audio packets')

    rx_packets = 0
    rx_windows = 0
    dropped_packets = 0
    last_print = time.time()
    rms_sum = 0.0
    peak_max = 0.0

    try:
        while True:
            try:
                data, addr = sock.recvfrom(MAX_UDP_PACKET)
            except socket.timeout:
                # Don't spam too hard.
                if time.time() - last_print > 2.0:
                    print(f'[{ts()}] Waiting for UDP packets...')
                    last_print = time.time()
                continue

            if not data:
                # Remove null UDP packets.
                continue

            rx_packets += 1
            pkt = decode_raw_audio_packet(data)
            if pkt is None:
                continue

            # Only accept raw-samples packet type 0x01.
            if pkt['packet_type'] != 0x01:
                continue

            window = assembler.push(pkt['node_id'], pkt['sequence'], pkt['sample_rate'], pkt['samples'])
            if window is None:
                continue

            rx_windows += 1

            if np is not None and not isinstance(window, np.ndarray):
                window = np.asarray(window, dtype=np.int16)

            rms, peak, zcr, energy = compute_features(window)
            rms_sum += rms
            if peak > peak_max:
                peak_max = peak

            dom_f = None
            dom_m = None
            fft_enabled = args.fft_bins > 0 and args.fft_every > 0 and np is not None
            if fft_enabled and (rx_windows % args.fft_every == 0):
                mag = compute_fft_mag(window, args.fft_bins)
                dom_f, dom_m = dominant_freq(mag, pkt['sample_rate'])

            if not args.quiet:
                dom_text = "n/a"
                if dom_f is not None and dom_m is not None:
                    dom_text = f"{dom_f:7.1f}Hz({dom_m:.5f})"

                print(
                    f'[{ts()}] {addr[0]} Node:{pkt["node_id"]:02X} '
                    f'Fs:{pkt["sample_rate"]:<5d} Win:{args.window:<5d} '
                    f'RMS:{rms:.6f} Peak:{peak:.6f} ZCR:{zcr:.6f} E:{energy:.6f} '
                    f'Dom:{dom_text}'
                )

            if args.stats_every > 0 and (rx_windows % args.stats_every == 0):
                avg_rms = rms_sum / rx_windows if rx_windows else 0.0
                print('--- Stats ---')
                print(f'  packets: {rx_packets}')
                print(f'  windows: {rx_windows}')
                print(f'  dropped_packets: {dropped_packets}')
                print(f'  avg_rms: {avg_rms:.6f}')
                print(f'  max_peak: {peak_max:.6f}')

    except KeyboardInterrupt:
        print(f'\n[{ts()}] packets={rx_packets} windows={rx_windows}')
    except BrokenPipeError:
        try:
            sys.stdout.close()
        finally:
            return
    finally:
        sock.close()


if __name__ == '__main__':
    main()

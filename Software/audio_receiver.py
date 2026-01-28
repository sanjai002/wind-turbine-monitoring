#!/usr/bin/env python3
"""audio_receiver.py

STM32 raw-audio UDP receiver.

Receives raw PCM int16 samples over UDP, computes fast audio features in Python,
and (optionally) forwards raw frames or computed features.

Expected packet header (little-endian):
    node_id (u8)
    packet_type (u8)
    sequence (u16)
    sample_rate (u16)
    sample_count (u16)
    samples (sample_count * int16)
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

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

FFT_BINS_DEFAULT = 32

HEADER_FORMAT = '<BBHHH'  # node_id, packet_type, sequence, sample_rate, sample_count
HEADER_STRUCT = struct.Struct(HEADER_FORMAT)
HEADER_SIZE = HEADER_STRUCT.size

MAX_UDP_PACKET = 65535

# ANSI color codes
class Colors:
    HEADER = '\033[95m'
    OKBLUE = '\033[94m'
    OKCYAN = '\033[96m'
    OKGREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'

def format_timestamp():
    """Return formatted timestamp"""
    return datetime.now().strftime('%H:%M:%S.%f')[:-3]

def decode_packet(data: bytes):
    """Decode a raw-audio UDP packet.

    Returns a dict with header fields and a NumPy view over samples when NumPy is available.
    """
    if len(data) < HEADER_SIZE:
        return None

    try:
        node_id, pkt_type, sequence, sample_rate, sample_count = HEADER_STRUCT.unpack_from(data, 0)
    except struct.error:
        return None

    payload_bytes = len(data) - HEADER_SIZE
    if payload_bytes < 0:
        return None

    # If sample_count is missing/zero or inconsistent, infer from payload length.
    inferred_count = payload_bytes // 2
    if sample_count == 0 or sample_count > inferred_count:
        sample_count = inferred_count

    expected_bytes = HEADER_SIZE + (sample_count * 2)
    if len(data) < expected_bytes:
        return None

    if np is not None:
        samples = np.frombuffer(data, dtype='<i2', offset=HEADER_SIZE, count=sample_count)
    else:
        # Fallback: unpack into a Python tuple (slow).
        samples = struct.unpack_from(f'<{sample_count}h', data, HEADER_SIZE)

    return {
        'node_id': node_id,
        'packet_type': pkt_type,
        'sequence': sequence,
        'sample_rate': sample_rate,
        'sample_count': sample_count,
        'samples': samples,
        'raw': data[:expected_bytes],
    }


def compute_features(samples):
    """Compute fast audio features from int16 samples."""
    if np is None:
        # Minimal, slower fallback.
        if not samples:
            return 0.0, 0.0, 0.0, 0.0
        s = [float(x) for x in samples]
        peak = max(abs(x) for x in s)
        energy = sum(x * x for x in s)
        rms = (energy / len(s)) ** 0.5
        zcr = 0.0
        for a, b in zip(s, s[1:]):
            if (a >= 0) != (b >= 0):
                zcr += 1.0
        zcr /= max(1, (len(s) - 1))
        return rms / 32768.0, peak / 32768.0, zcr, energy / (32768.0 * 32768.0)

    if samples.size == 0:
        return 0.0, 0.0, 0.0, 0.0

    x = samples.astype(np.float32)
    x *= (1.0 / 32768.0)
    abs_x = np.abs(x)
    peak = float(abs_x.max(initial=0.0))
    energy = float(np.dot(x, x))
    rms = float(np.sqrt(energy / x.size))
    # Zero-crossing rate: fraction of sign changes.
    if x.size >= 2:
        zcr = float(np.mean(np.signbit(x[:-1]) != np.signbit(x[1:])))
    else:
        zcr = 0.0
    return rms, peak, zcr, energy

def compute_fft_magnitude(samples, bins: int):
    """Compute FFT magnitude for the first N bins."""
    if np is None:
        return []
    if samples.size == 0:
        return []

    x = samples.astype(np.float32)
    x *= (1.0 / 32768.0)
    fft = np.fft.rfft(x)
    mag = np.abs(fft)
    # Normalize (roughly) to independent-of-length scaling.
    mag *= (1.0 / x.size)
    return mag[:bins]


def find_dominant_frequency(fft_mag, sample_rate: int):
    """Find the frequency with maximum magnitude"""
    if fft_mag is None:
        return 0, 0

    if np is None:
        return 0, 0

    if fft_mag.size == 0:
        return 0, 0

    if fft_mag.size <= 1:
        return 0, float(fft_mag[0])

    # Skip DC component.
    idx = int(np.argmax(fft_mag[1:]) + 1)
    max_mag = float(fft_mag[idx])
    # rfft bins correspond to k * Fs / N.
    n = (fft_mag.size - 1) * 2
    freq = float(idx * sample_rate / n) if n > 0 else 0.0
    return freq, max_mag


FEATURE_PACKET_STRUCT = struct.Struct('<2sBHHLfffff')
FEATURE_PACKET_MAGIC = b'AF'


def parse_hostport(value: str):
    host, port_str = value.rsplit(':', 1)
    return host, int(port_str)

def main():
    parser = argparse.ArgumentParser(description='STM32 raw-audio UDP receiver + fast feature extraction')
    parser.add_argument('--bind', default='0.0.0.0', help='Bind address (default: 0.0.0.0)')
    parser.add_argument('--port', type=int, default=5001, help='UDP listen port (default: 5001)')
    parser.add_argument('--fft-bins', type=int, default=FFT_BINS_DEFAULT, help=f'FFT bins to compute (default: {FFT_BINS_DEFAULT})')
    parser.add_argument('--fft-every', type=int, default=1, help='Compute FFT once every N packets (default: 1)')
    parser.add_argument('--forward-raw', type=parse_hostport, default=None, metavar='HOST:PORT', help='Forward raw packet bytes to HOST:PORT')
    parser.add_argument('--forward-features', type=parse_hostport, default=None, metavar='HOST:PORT', help='Forward computed features to HOST:PORT')
    parser.add_argument('--stats-every', type=int, default=100, help='Print statistics every N packets (default: 100)')
    parser.add_argument('--quiet', action='store_true', help='Suppress per-packet printing (still prints stats)')
    args = parser.parse_args()

    if np is None:
        print(f"{Colors.WARNING}Warning: NumPy not available; processing will be slow.{Colors.ENDC}")

    # Create UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(2.0)
    
    HOST = args.bind
    PORT = args.port

    forward_raw_sock = None
    forward_raw_addr = None
    if args.forward_raw is not None:
        forward_raw_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        forward_raw_addr = args.forward_raw

    forward_feat_sock = None
    forward_feat_addr = None
    if args.forward_features is not None:
        forward_feat_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        forward_feat_addr = args.forward_features
    
    try:
        sock.bind((HOST, PORT))
        print(f"{Colors.BOLD}{Colors.OKGREEN}╔══════════════════════════════════════════════════════════════════════╗{Colors.ENDC}")
        print(f"{Colors.BOLD}{Colors.OKGREEN}║   STM32 Audio + FFT Receiver - Port {PORT}                          ║{Colors.ENDC}")
        print(f"{Colors.BOLD}{Colors.OKGREEN}╚══════════════════════════════════════════════════════════════════════╝{Colors.ENDC}\n")
        print(f"{Colors.OKCYAN}[{format_timestamp()}]{Colors.ENDC} Listening for UDP packets...")
        print(f"{Colors.OKCYAN}[{format_timestamp()}]{Colors.ENDC} Header size: {HEADER_SIZE} bytes; variable sample_count supported\n")
        
        packet_count = 0
        last_seq = None
        dropped_count = 0
        start_time = time.time()
        
        # Statistics
        rms_sum = 0.0
        peak_max = 0.0
        
        while True:
            # Receive data
            try:
                data, addr = sock.recvfrom(MAX_UDP_PACKET)
            except socket.timeout:
                print(f"{Colors.OKCYAN}[{format_timestamp()}]{Colors.ENDC} Waiting for UDP packets...", flush=True)
                continue
            packet_count += 1
            
            # Decode packet
            packet = decode_packet(data)
            
            if packet:
                # Check for dropped packets
                dropped = 0
                status = f"{Colors.OKGREEN}✓{Colors.ENDC}"
                
                if last_seq is not None:
                    expected = (last_seq + 1) & 0xFFFF  # Handle 16-bit wraparound
                    if packet['sequence'] != expected:
                        dropped = (packet['sequence'] - expected) & 0xFFFF
                        if dropped > 1000:  # Probably wrapped around
                            dropped = 1
                        dropped_count += dropped
                        status = f"{Colors.WARNING}⚠ DROPPED: {dropped}{Colors.ENDC}"
                
                last_seq = packet['sequence']

                # Compute features locally (fast path)
                rms, peak, zcr, energy = compute_features(packet['samples'])

                # Update statistics
                rms_sum += rms
                if peak > peak_max:
                    peak_max = peak

                dom_freq, dom_mag = 0.0, 0.0
                if args.fft_bins > 0 and args.fft_every > 0 and (packet_count % args.fft_every == 0):
                    fft_mag = compute_fft_magnitude(packet['samples'], args.fft_bins)
                    dom_freq, dom_mag = find_dominant_frequency(fft_mag, packet['sample_rate'])

                if forward_raw_sock is not None:
                    # Forward raw packet including node_id in header.
                    forward_raw_sock.sendto(packet['raw'], forward_raw_addr)

                if forward_feat_sock is not None:
                    feat_pkt = FEATURE_PACKET_STRUCT.pack(
                        FEATURE_PACKET_MAGIC,
                        packet['node_id'],
                        packet['sequence'],
                        packet['sample_rate'],
                        packet['sample_count'],
                        rms,
                        peak,
                        zcr,
                        energy,
                        float(dom_freq),
                    )
                    forward_feat_sock.sendto(feat_pkt, forward_feat_addr)
                
                # Display packet data (compact view)
                if not args.quiet:
                    timestamp = format_timestamp()
                    print(
                        f"{Colors.OKCYAN}{timestamp}{Colors.ENDC} "
                        f"Node:{packet['node_id']:<3d} "
                        f"Seq:{packet['sequence']:<5d} "
                        f"N:{packet['sample_count']:<5d} Fs:{packet['sample_rate']:<5d} | "
                        f"RMS:{rms:<7.5f} Peak:{peak:<7.5f} ZCR:{zcr:<7.5f} | "
                        f"Dom:{dom_freq:7.1f}Hz({dom_mag:.5f}) "
                        f"{status}"
                    )
                
                # Show statistics
                if args.stats_every > 0 and packet_count % args.stats_every == 0:
                    elapsed = time.time() - start_time
                    rate = packet_count / elapsed if elapsed > 0 else 0
                    avg_rms = rms_sum / packet_count
                    
                    print(f"\n{Colors.BOLD}{Colors.OKBLUE}═══ Statistics ═══{Colors.ENDC}")
                    print(f"  Total packets: {packet_count}")
                    print(f"  Dropped: {dropped_count}")
                    print(f"  Rate: {rate:.1f} pkt/s")
                    print(f"  Avg RMS: {avg_rms:.6f}")
                    print(f"  Max Peak: {peak_max:.6f}")
                    print(f"{Colors.BOLD}{Colors.OKBLUE}═════════════════{Colors.ENDC}\n")
                
            else:
                # Wrong packet size
                print(
                    f"{Colors.FAIL}[{format_timestamp()}] ERROR: Received {len(data)} bytes (need >= {HEADER_SIZE}) from {addr[0]}{Colors.ENDC}",
                    flush=True,
                )
                
    except KeyboardInterrupt:
        elapsed = time.time() - start_time
        print(f"\n\n{Colors.BOLD}{Colors.OKGREEN}═══════════════════════════════════════════════════════════{Colors.ENDC}")
        print(f"{Colors.BOLD}Session Summary:{Colors.ENDC}")
        print(f"  Duration: {elapsed:.1f} seconds")
        print(f"  Total packets: {packet_count}")
        print(f"  Dropped packets: {dropped_count}")
        print(f"  Average rate: {packet_count/elapsed:.1f} pkt/s" if elapsed > 0 else "")
        if packet_count > 0:
            print(f"  Average RMS: {rms_sum/packet_count:.6f}")
            print(f"  Max Peak: {peak_max:.6f}")
        print(f"{Colors.BOLD}{Colors.OKGREEN}═══════════════════════════════════════════════════════════{Colors.ENDC}\n")
        
    except Exception as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        import traceback
        traceback.print_exc()
        
    finally:
        sock.close()
        if forward_raw_sock is not None:
            forward_raw_sock.close()
        if forward_feat_sock is not None:
            forward_feat_sock.close()

if __name__ == "__main__":
    print(f"\n{Colors.BOLD}Raw Audio Packet Receiver (features computed in Python){Colors.ENDC}")
    print("Packet Header (little-endian):")
    print("  - Node ID:      1 byte")
    print("  - Packet Type:  1 byte")
    print("  - Sequence:     2 bytes (uint16)")
    print("  - Sample Rate:  2 bytes (uint16)")
    print("  - Sample Count: 2 bytes (uint16)")
    print("  - Audio Data:   sample_count * 2 bytes (int16 PCM)")
    print()
    
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{Colors.WARNING}Interrupted by user{Colors.ENDC}")
        sys.exit(0)
    except BrokenPipeError:
        # Allow piping to tools like `head` without noisy stack traces.
        try:
            sys.stdout.close()
        finally:
            sys.exit(0)

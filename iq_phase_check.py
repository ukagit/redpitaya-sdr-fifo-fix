#!/usr/bin/env python3
"""Read one second of SDR IQ and compare eight phase-increment groups."""
import argparse
import socket
import struct
import time
import numpy as np

RATES = {20000: 0, 100000: 2}

def command(sock, value):
    sock.sendall(struct.pack("<I", value))

def receive_iq(host, port, rate, lo):
    with socket.create_connection((host, port), timeout=5) as control:
        command(control, 0)
        command(control, lo)
        command(control, 0x10000000 | RATES[rate])
        time.sleep(0.2)
        with socket.create_connection((host, port), timeout=5) as data:
            command(data, 1)
            raw = bytearray()
            target = rate * 8
            while len(raw) < target:
                block = data.recv(target - len(raw))
                if not block:
                    raise ConnectionError("IQ connection closed early")
                raw.extend(block)
    return np.frombuffer(raw, dtype="<c8")

def analyse(iq, fs):
    phase = np.degrees(np.angle(iq[1:] * np.conj(iq[:-1])))
    window = np.hanning(len(iq))
    spectrum = np.fft.fftshift(np.fft.fft(iq * window))
    freq = np.fft.fftshift(np.fft.fftfreq(len(iq), 1 / fs))
    db = 20 * np.log10(np.maximum(np.abs(spectrum) / window.sum(), 1e-15))
    return phase, freq, db

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="Red Pitaya host or IP address")
    parser.add_argument("--port", type=int, default=1001)
    parser.add_argument("--rate", type=int, choices=RATES, default=100000)
    parser.add_argument("--lo", type=int, default=7002300)
    parser.add_argument("--plot", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.lo <= 60000000:
        parser.error("LO must be 0..60 MHz")
    iq = receive_iq(args.host, args.port, args.rate, args.lo)
    phase, freq, db = analyse(iq, args.rate)
    print("Group | mean phase increment (deg) | phase std (deg) | mean IQ magnitude")
    for k in range(8):
        p = phase[k::8]
        print(f"{k:5d} | {np.mean(p):24.6f} | {np.std(p):15.6f} | {np.mean(np.abs(iq[k::8])):.9e}")
    peak = np.argmax(db)
    print(f"Samples: {len(iq)}; IQ peak: {freq[peak]:.1f} Hz; level: {db[peak]:.2f} dB re 1")
    if args.plot:
        import matplotlib.pyplot as plt
        plt.plot((args.lo + freq) / 1e6, db)
        plt.xlabel("Nominal RF frequency (MHz)")
        plt.ylabel("FFT amplitude (dB re 1)")
        plt.grid()
        plt.show()

if __name__ == "__main__":
    main()

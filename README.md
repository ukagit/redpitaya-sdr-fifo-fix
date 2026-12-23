# Red Pitaya SDR: FIFO access workaround for Ubuntu/glibc

**HamLab SDR 0.3.1 — bench-tested workaround, 23 December 2026**

## Problem

The standard `sdr_transceiver` application produced periodic spurious signals in the received IQ stream on a STEMlab 125-14 running Ubuntu. With a single RF tone, the spurs were spaced by one eighth of the IQ sample rate:

| RX IQ rate | Spur spacing | Approximate relative spur level before fix |
| --- | ---: | ---: |
| 20 kS/s | 2.5 kHz | -18 to -21 dBc |
| 100 kS/s | 12.5 kHz | -18 dBc |

The issue occurred with both a FY6900 external signal generator and a Red Pitaya TX/RX loopback. Gqrx reproduced the same spurs independently of our Python client.

Analysis of the received complex samples showed that the magnitude was nearly constant, but every eighth sample had a large phase error. For a nominal 7.003 MHz external tone, LO 7.002300 MHz and 100 kS/s, the observed IQ frequency was about 524–526 Hz (a relative reference oscillator offset was observed).

## Test system

- STEMlab 125-14 v1.1, Zynq XC7Z010 (`z10_125`), 512 MB RAM.
- Ubuntu 24.04.4 LTS, ARM hard-float, glibc 2.39, GCC 13.3.0.
- Red Pitaya `profiles` utility version `3.00-57-e00665135`.
- Stock application: `/opt/redpitaya/www/apps/sdr_transceiver/sdr-transceiver`.
- TCP ports 1001 and 1002; complex little-endian float32 I/Q samples.
- Tested: RX at 20 and 100 kS/s, TX at 20 kS/s.

The exact FPGA build revision and source commit of the installed binary were not independently identified.

## Diagnosis

Disassembling the installed executable with `objdump -d` showed that `rx_data_handler` calls the dynamically linked `memcpy` with a length of 16,384 bytes immediately before `send()`. The TX handler also calls `memcpy` for 16,384-byte transfers. `readelf -Ws` confirms the binary imports `memcpy@GLIBC_2.4`.

This is consistent with the previously reported issue with ordinary memory-copy operations on a memory-mapped FIFO. Unlike RAM, FIFO reads can have side effects, so the order and width of accesses matter. This is **not a claim that glibc is defective for ordinary RAM copies**.

Relevant prior discussion: [Red Pitaya forum, 13 April 2024](https://forum.redpitaya.com/viewtopic.php?start=100&t=531) — thanks to fbalakirev and Pavel Demin for the discussion of FIFO access order when using glibc instead of musl.

The exact failing instruction sequence inside the ARM glibc implementation was not traced.

## Workaround

`fifo_copy.c` is a small process-local shared library. With `LD_PRELOAD`, it replaces aligned 16 KiB `memcpy` calls with sequential volatile 32-bit accesses and ARM `dmb sy` barriers. Other copies are forwarded to libc (with a conservative bootstrap fallback).

The original SDR binary, FPGA bitstream, system libc and read-only vendor application directory are unchanged.

### Build and use on the Red Pitaya

Copy `fifo_copy.c` and `start_sdr_transceiver` into `/root/hamlab-sdr/` on the board, then as root:

```sh
cd /root/hamlab-sdr
gcc -O2 -fPIC -shared -fno-builtin fifo_copy.c -o libfifo_copy.so -ldl
chmod +x start_sdr_transceiver
```

The tested source may emit a harmless compiler warning about the ignored return value of its diagnostic `write()`.

Disconnect TX hardware other than the intended terminated bench setup. Close all SDR clients and any stock instrument web pages before switching FPGA applications or restarting the server.

```sh
./start_sdr_transceiver stop
./start_sdr_transceiver start
./start_sdr_transceiver show
```

The launcher asks Bazaar to load the normal SDR configuration, stops only its two identified Linux processes, and relaunches them with the preload library. Both ports must report `FIFO FIX ACTIVE`. FPGA programming is still handled by the stock application.

Logs: `/root/hamlab-sdr/sdr-1.log` and `sdr-2.log`.
To return to the stock application, stop with this helper and start the regular SDR application through Bazaar or the original web interface. Do not start a second application while the SDR is active.

### Verify with a single tone

Feed a small sinusoidal signal into IN1 (LV, suitable 50-ohm termination). Leave the transmitter disconnected. With RX clients stopped, run on a computer with Python and NumPy:

```sh
python3 iq_phase_check.py <red-pitaya-host> --rate 100000 --lo 7002300
python3 iq_phase_check.py <red-pitaya-host> --rate 20000 --lo 7002300
```

Optional `--plot` requires Matplotlib. The diagnostic script is a freshly reconstructed minimal example of the tested IQ protocol and analysis; it has been checked with synthetic samples, not run as this exact file on the board.

## Results

Measured mean phase increment by sample index modulo eight, in degrees (100 kS/s):

| Group | Stock | With workaround |
| ---: | ---: | ---: |
| 0 | 61.397850 | 1.899169 |
| 1 | 1.881659 | 1.880801 |
| 2 | 1.888740 | 1.895273 |
| 3 | 1.890376 | 1.901314 |
| 4 | 1.884254 | 1.883405 |
| 5 | 1.884585 | 1.893719 |
| 6 | 1.882343 | 1.893276 |
| 7 | -57.630600 | 1.895241 |

The spread of group means fell from 119.03 degrees to 0.0205 degrees. Periodic Fs/8 spurs were no longer discernible in the subsequent RX spectra, without interpolating or otherwise correcting IQ samples on the client.

TX/RX loopback at 20 kS/s:

| TX amplitude (normalized) | Measured RX tone (dB relative to numerical amplitude 1) | Expected change from 0.05 | Measured change |
| ---: | ---: | ---: | ---: |
| 0.050 | -45.80 | 0 dB | 0 dB |
| 0.025 | -51.90 | -6.02 dB | -6.10 dB |
| 0.005 | -66.75 | -20.00 dB | -20.95 dB |

Two simultaneous tones at +700 and +730 Hz were resolved; residual third-order products were approximately 46 dB below the tones (estimated from the display). These are not calibrated RF power measurements. A `top` snapshot showed roughly 6% CPU and 1.2 MiB resident memory for the corrected transceiver process during the lab test. This is not a full-system or maximum-rate benchmark.

The user also confirmed a successful board reboot, corrected server startup and subsequent two-tone spectrum test.

## Scope and limitations

- This is a **bench-tested workaround** for the described application and hardware/software combination. It is not a general-purpose replacement for libc `memcpy`.
- It intercepts all aligned 16 KiB calls in each preloaded process, including TX calls. It should not be placed in a system-wide preload configuration.
- The second TCP channel was launched with the workaround, but the reported RF tests were performed on port 1001. Higher IQ rates and other FPGA applications have not been qualified.
- The sequential accesses trade throughput for order. A long-term upstream solution would ideally use explicit ordered FIFO/MMIO access in the server itself, restricted to the relevant hardware transfer.
- TCP short-read/write handling is a separate issue and is not changed by this workaround.
- Starting the original app directly via its web page does not load this library. After a reboot, run the supplied launcher again. Avoid other open Red Pitaya instrument tabs that might change the FPGA configuration.

References: [original SDR transceiver project](https://pavel-demin.github.io/red-pitaya-notes/sdr-transceiver/) · [prior forum discussion](https://forum.redpitaya.com/viewtopic.php?start=100&t=531) · [Linux device I/O documentation](https://www.kernel.org/doc/html/latest/driver-api/device-io.html).

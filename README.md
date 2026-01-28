# Wind Turbine – Live Audio Features Dashboard

This repo contains:
- A Python UDP receiver that ingests raw PCM audio packets from an STM32 device.
- A Flask web dashboard that computes basic audio features (RMS/Peak/ZCR/Energy + optional FFT magnitude) and plots them live in the browser.
- An STM32 firmware workspace/vendor drop under `stm32/`.

## Quick start (dashboard)

### 1) Create a Python venv

From the repo root:

```bash
python3 -m venv Software/.venv
Software/.venv/bin/python -m pip install -r Software/app/requirements.txt
```

### 2) Run the Flask app

```bash
Software/.venv/bin/python Software/app/app.py
```

Open: http://localhost:8000

### 3) Send UDP packets from the STM32

The dashboard listens for UDP raw-audio packets on port `5001` by default.
You can change the port and analysis window from the UI.

Packet format expected matches `Software/udp_receiver.py`.

## CLI receiver (no dashboard)

If you want to verify UDP reception and feature extraction without the web UI:

```bash
Software/.venv/bin/python Software/udp_receiver.py --port 5001
```

## Folder layout

- `Software/udp_receiver.py`: UDP packet decoder + window assembler + feature extraction.
- `Software/audio_receiver.py`: Alternate receiver/forwarder for raw packets and computed features.
- `Software/app/`: Flask dashboard (HTML/JS/CSS + server-sent events stream).
- `stm32/`: Firmware notes + STWINBX1_WIFI-main vendor workspace.

## Notes for GitHub

- `.gitignore` excludes Python/Node caches and common embedded build outputs.
- `stm32/STWINBX1_WIFI-main/` contains third-party ST files with their own licenses/README.


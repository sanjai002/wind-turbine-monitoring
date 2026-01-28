# Live Audio Features Dashboard

Flask dashboard that receives STM32 UDP raw-audio packets, computes features, and plots them live with Chart.js.

## Setup

### 1) Python

```bash
cd Software/app
../.venv/bin/python -m pip install -r requirements.txt
```

### 2) Frontend vendor JS (Chart.js)

This app is designed to run fully offline.

- The required JS files are already bundled in `static/vendor/`:
	- `static/vendor/chart.min.js`
	- `static/vendor/chartjs-plugin-streaming.min.js`

Only run the commands below if you want to refresh/update the vendor files (requires internet):

```bash
cd Software/app
npm install
npm run vendor
```

## Run

```bash
cd Software/app
../.venv/bin/python app.py
```

Open: http://localhost:8000

## UDP input

The receiver listens on UDP port `5001` by default (configurable in the UI). It expects the STM32 packet format used by `Software/udp_receiver.py`.

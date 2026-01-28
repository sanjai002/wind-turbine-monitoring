/* global Chart */

let evtSource = null;
let lastMsg = null;

function setStatus(text) {
  const el = document.getElementById('status');
  if (el) el.textContent = text;
}

function nowMs() {
  return Date.now();
}

function makeRealtimeChart(canvasId, label, color) {
  const ctx = document.getElementById(canvasId);
  return new Chart(ctx, {
    type: 'line',
    data: {
      datasets: [
        {
          label,
          borderColor: color,
          backgroundColor: 'rgba(0,0,0,0)',
          pointRadius: 0,
          borderWidth: 2,
          tension: 0.2,
          data: [],
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { intersect: false, mode: 'nearest' },
      scales: {
        x: {
          type: 'realtime',
          realtime: {
            duration: 20000,
            refresh: 250,
            delay: 600,
            onRefresh: (chart) => {
              if (!lastMsg) return;
              // Avoid pushing the same sample repeatedly; the refresh timer runs
              // independently of the UDP/SSE message rate.
              if (chart.$lastTs === lastMsg.ts_ms) return;
              const x = lastMsg.ts_ms || nowMs();
              const y = lastMsg[label.toLowerCase()];
              if (typeof y !== 'number') return;
              chart.data.datasets[0].data.push({ x, y });
              chart.$lastTs = lastMsg.ts_ms;
            },
          },
          grid: { color: 'rgba(255,255,255,0.06)' },
          ticks: { color: 'rgba(255,255,255,0.6)' },
        },
        y: {
          grid: { color: 'rgba(255,255,255,0.06)' },
          ticks: { color: 'rgba(255,255,255,0.6)' },
        },
      },
      plugins: {
        legend: { display: false },
      },
    },
  });
}

function makeFftChart() {
  const ctx = document.getElementById('fftChart');
  return new Chart(ctx, {
    type: 'line',
    data: {
      datasets: [
        {
          label: 'FFT Mag',
          borderColor: '#60a5fa',
          backgroundColor: 'rgba(0,0,0,0)',
          pointRadius: 0,
          borderWidth: 2,
          tension: 0.05,
          data: [],
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      parsing: false,
      scales: {
        x: {
          type: 'linear',
          title: { display: true, text: 'Hz', color: 'rgba(255,255,255,0.75)' },
          grid: { color: 'rgba(255,255,255,0.06)' },
          ticks: { color: 'rgba(255,255,255,0.6)' },
        },
        y: {
          title: { display: true, text: 'Magnitude', color: 'rgba(255,255,255,0.75)' },
          grid: { color: 'rgba(255,255,255,0.06)' },
          ticks: { color: 'rgba(255,255,255,0.6)' },
        },
      },
      plugins: {
        legend: { display: false },
      },
    },
  });
}

async function postJson(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.json();
}

function openStream(fftChart) {
  if (evtSource) return;
  setStatus('Connecting…');

  evtSource = new EventSource('/api/stream');
  evtSource.onopen = () => setStatus('Streaming');
  evtSource.onerror = () => setStatus('Stream error (check receiver)');

  evtSource.onmessage = (ev) => {
    if (!ev.data) return;

    try {
      lastMsg = JSON.parse(ev.data);
    } catch {
      return;
    }

    // Update FFT chart immediately on each message.
    if (lastMsg && Array.isArray(lastMsg.fft_mag) && lastMsg.fft_mag.length > 0) {
      const fs = lastMsg.sample_rate || 0;
      const n = lastMsg.window || 0;
      const mags = lastMsg.fft_mag;

      const pts = [];
      for (let k = 0; k < mags.length; k++) {
        const hz = n > 0 ? (k * fs) / n : k;
        pts.push({ x: hz, y: mags[k] });
      }

      fftChart.data.datasets[0].data = pts;
      fftChart.update('none');
    }
  };
}

function closeStream() {
  if (!evtSource) return;
  evtSource.close();
  evtSource = null;
  setStatus('Stopped');
}

async function refreshStatusButtons() {
  const res = await fetch('/api/status');
  const st = await res.json();

  const startBtn = document.getElementById('startBtn');
  const stopBtn = document.getElementById('stopBtn');
  if (st.running) {
    startBtn.disabled = true;
    stopBtn.disabled = false;
    setStatus('Running');
  } else {
    startBtn.disabled = false;
    stopBtn.disabled = true;
  }
}

window.addEventListener('DOMContentLoaded', async () => {
  // Charts
  const rmsChart = makeRealtimeChart('rmsChart', 'RMS', '#2dd4bf');
  const peakChart = makeRealtimeChart('peakChart', 'Peak', '#f97316');
  const zcrChart = makeRealtimeChart('zcrChart', 'ZCR', '#a78bfa');
  const fftChart = makeFftChart();

  // Buttons
  const startBtn = document.getElementById('startBtn');
  const stopBtn = document.getElementById('stopBtn');

  startBtn.addEventListener('click', async () => {
    const port = Number(document.getElementById('udpPort').value || 5001);
    const windowSize = Number(document.getElementById('window').value || 1024);
    const fftBins = Number(document.getElementById('fftBins').value || 64);

    try {
      setStatus('Starting receiver…');
      await postJson('/api/start', { port, window: windowSize, fft_bins: fftBins, fft_every: 1 });
      await refreshStatusButtons();
      openStream(fftChart);
      setStatus('Streaming');
    } catch (e) {
      setStatus(`Start failed: ${e.message}`);
    }
  });

  stopBtn.addEventListener('click', async () => {
    try {
      setStatus('Stopping…');
      closeStream();
      await postJson('/api/stop', {});
      await refreshStatusButtons();
    } catch (e) {
      setStatus(`Stop failed: ${e.message}`);
    }
  });

  // Initial
  await refreshStatusButtons();
});

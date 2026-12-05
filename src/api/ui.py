MODAL_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>NVDA Market Intelligence — Live Replay Console</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }
    .container { max-width: 780px; margin: 0 auto; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px; margin-bottom: 18px; }
    h1 { font-size: 1.35rem; margin: 0 0 6px; color: #38bdf8; }
    .sub { color: #94a3b8; font-size: 0.9rem; margin-bottom: 14px; }
    .btn { background: #2563eb; color: #fff; border: none; padding: 10px 16px; border-radius: 8px; cursor: pointer; font-weight: 600; }
    .btn-sec { background: #334155; }
    .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 12px; }
    .stat { background: #0f172a; padding: 12px; border-radius: 8px; border: 1px solid #334155; }
    .stat-label { font-size: 0.75rem; color: #94a3b8; text-transform: uppercase; }
    .stat-val { font-size: 1.15rem; font-weight: 700; margin-top: 4px; }
    .up { color: #4ade80; } .down { color: #f87171; }
    dialog { background: #1e293b; color: #f8fafc; border: 1px solid #475569; border-radius: 12px; padding: 22px; width: 420px; max-width: 92vw; }
    dialog::backdrop { background: rgba(2, 6, 23, 0.78); }
    label { display: block; font-size: 0.85rem; margin: 10px 0 4px; color: #cbd5e1; }
    input { width: 100%; box-sizing: border-box; padding: 9px 10px; border-radius: 6px; border: 1px solid #475569; background: #0f172a; color: #fff; }
    pre { background: #0f172a; padding: 12px; border-radius: 8px; overflow-x: auto; font-size: 0.82rem; border: 1px solid #334155; }
  </style>
</head>
<body>
<div class="container">
  <div class="card" style="display:flex;justify-content:space-between;align-items:center;">
    <div>
      <h1>NVDA Market Intelligence Service (22i-2386)</h1>
      <div class="sub">Autonomous Next-Session Direction & Drift-Aware MLOps Agent</div>
    </div>
    <button class="btn" onclick="document.getElementById('cfgModal').showModal()">Connect Central API</button>
  </div>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <strong>Live Prediction & Agent Telemetry</strong>
      <button class="btn btn-sec" onclick="refreshAll()">Refresh</button>
    </div>
    <div class="grid">
      <div class="stat"><div class="stat-label">Direction</div><div id="dir" class="stat-val">—</div></div>
      <div class="stat"><div class="stat-label">P(Close Higher)</div><div id="prob" class="stat-val">—</div></div>
      <div class="stat"><div class="stat-label">Model / Drift</div><div id="mdl" class="stat-val">—</div></div>
    </div>
    <h4 style="margin:16px 0 6px;color:#94a3b8;">Latest Prediction Payload</h4>
    <pre id="predBox">Waiting for first event...</pre>
    <h4 style="margin:14px 0 6px;color:#94a3b8;">Agent Status</h4>
    <pre id="agentBox">Loading...</pre>
  </div>
</div>
<dialog id="cfgModal">
  <h3 style="margin-top:0;color:#38bdf8;">Connect Instructor Machine</h3>
  <p style="font-size:0.85rem;color:#94a3b8;">Paste the Central Market API URL, Session ID, and Token to stream live replay predictions.</p>
  <form onsubmit="connectServer(event)">
    <label>Central Machine URL (MARKET_API_URL)</label>
    <input id="apiUrl" type="url" placeholder="http://192.168.1.50:9000" required />
    <label>Session ID (SESSION_ID)</label>
    <input id="sessId" type="text" placeholder="replay-session-01" required />
    <label>Bearer Token (MARKET_API_TOKEN)</label>
    <input id="apiTok" type="password" placeholder="Paste token" required />
    <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:16px;">
      <button type="button" class="btn btn-sec" onclick="document.getElementById('cfgModal').close()">Cancel</button>
      <button type="submit" class="btn">Start Live Replay</button>
    </div>
  </form>
</dialog>
<script>
window.addEventListener('DOMContentLoaded', () => {
  document.getElementById('cfgModal').showModal();
  refreshAll();
  setInterval(refreshAll, 4000);
});
async function connectServer(e) {
  e.preventDefault();
  const res = await fetch('/configure/replay', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      market_api_url: document.getElementById('apiUrl').value.trim(),
      session_id: document.getElementById('sessId').value.trim(),
      market_api_token: document.getElementById('apiTok').value.trim()
    })
  });
  const data = await res.json();
  document.getElementById('cfgModal').close();
  refreshAll();
  alert('Connected: ' + JSON.stringify(data));
}
async function refreshAll() {
  try {
    const a = await (await fetch('/agent/status')).json();
    document.getElementById('agentBox').textContent = JSON.stringify(a, null, 2);
    document.getElementById('mdl').textContent = (a.model_version || 'nvda-v1') + (a.drift_detected ? ' (DRIFT)' : ' (OK)');
  } catch (e) {}
  try {
    const r = await fetch('/prediction/latest');
    if (r.ok) {
      const p = await r.json();
      document.getElementById('predBox').textContent = JSON.stringify(p, null, 2);
      const d = document.getElementById('dir');
      d.textContent = p.direction || p.status || '—';
      d.className = 'stat-val ' + (p.direction === 'UP' ? 'up' : 'down');
      document.getElementById('prob').textContent = p.probability_up != null ? (p.probability_up * 100).toFixed(2) + '%' : 'ABSTAIN';
    }
  } catch (e) {}
}
</script>
</body>
</html>"""

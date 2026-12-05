MODAL_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>NVDA Market Intelligence</title>
  <style>
    * { box-sizing: border-box; }
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0d1117; color: #e6edf3; margin: 0; padding: 0; }
    .topbar { background: #161b22; border-bottom: 1px solid #30363d; padding: 14px 28px; display: flex; justify-content: space-between; align-items: center; }
    .brand { font-size: 1.05rem; font-weight: 700; display: flex; align-items: center; gap: 8px; }
    .sub { font-size: 0.78rem; color: #8b949e; margin-top: 3px; }
    .btn-primary { background: #1f6feb; color: #fff; border: none; padding: 9px 16px; border-radius: 6px; font-weight: 600; font-size: 0.85rem; cursor: pointer; }
    .btn-primary:hover { background: #388bfd; }
    .btn-sec { background: #21262d; color: #c9d1d9; border: 1px solid #30363d; padding: 8px 14px; border-radius: 6px; cursor: pointer; }
    .wrap { max-width: 1180px; margin: 26px auto; padding: 0 24px; }
    .cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 22px; }
    .card { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 18px 20px; }
    .card-title { font-size: 0.72rem; letter-spacing: 0.06em; color: #8b949e; font-weight: 600; text-transform: uppercase; margin-bottom: 10px; }
    .big { font-size: 1.75rem; font-weight: 800; line-height: 1.1; margin-bottom: 8px; }
    .up { color: #3fb950; } .down { color: #f85149; } .warn { color: #d29922; }
    .meta { font-size: 0.82rem; color: #c9d1d9; line-height: 1.5; }
    .muted { color: #8b949e; }
    .badge { display: inline-block; background: #21262d; border: 1px solid #30363d; padding: 1px 7px; border-radius: 4px; font-size: 0.74rem; font-weight: 600; }
    .bar-bg { height: 5px; background: #21262d; border-radius: 3px; margin: 8px 0; overflow: hidden; }
    .bar-fill { height: 100%; background: #1f6feb; width: 50%; }
    table { width: 100%; border-collapse: collapse; font-size: 0.83rem; }
    th { text-align: left; color: #8b949e; font-weight: 600; padding: 10px 12px; border-bottom: 1px solid #30363d; font-size: 0.76rem; }
    td { padding: 10px 12px; border-bottom: 1px solid #21262d; color: #c9d1d9; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.78rem; }
    dialog { background: #161b22; color: #e6edf3; border: 1px solid #30363d; border-radius: 10px; padding: 22px; width: 420px; max-width: 92vw; }
    dialog::backdrop { background: rgba(1, 4, 9, 0.78); }
    label { display: block; font-size: 0.82rem; color: #8b949e; margin: 12px 0 4px; }
    input { width: 100%; padding: 9px 10px; background: #0d1117; border: 1px solid #30363d; border-radius: 6px; color: #e6edf3; }
  </style>
</head>
<body>
  <div class="topbar">
    <div>
      <div class="brand">📈 NVDA Market Intelligence</div>
      <div class="sub" id="topSub">Roll 22i-2386 • mode offline • waiting for market server</div>
    </div>
    <button class="btn-primary" onclick="document.getElementById('connModal').showModal()">Connect to market server</button>
  </div>

  <div class="wrap">
    <div class="cards">
      <div class="card">
        <div class="card-title">Latest Decision</div>
        <div class="big up" id="cDir">—</div>
        <div class="meta"><strong id="cProb">P(UP) —</strong> • <span class="badge" id="cReason">OK</span></div>
        <div class="bar-bg"><div class="bar-fill" id="cBar"></div></div>
        <div class="meta muted" id="cDates">as_of — → —</div>
      </div>

      <div class="card">
        <div class="card-title">Agent</div>
        <div class="big" style="font-size:1.45rem;" id="cState">IDLE</div>
        <div class="meta">last action <strong id="cAct">—</strong></div>
        <div class="meta">event <strong id="cEvt">—</strong></div>
        <div class="meta">phase <strong id="cPhase">WAITING</strong></div>
      </div>

      <div class="card">
        <div class="card-title">Model</div>
        <div class="big" style="font-size:1.45rem;" id="cModel">nvda-v1</div>
        <div class="meta">retraining <strong id="cRetrain">no</strong></div>
        <div class="meta">drift <strong id="cDrift" class="up">OK</strong></div>
      </div>

      <div class="card">
        <div class="card-title">Submissions</div>
        <div class="big" id="cSubCount">0</div>
        <div class="meta">abstained <strong id="cAbst">0</strong> • failures <strong id="cFail">0</strong></div>
        <div class="meta">last receipt <span class="mono" id="cRcpt">—</span></div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Recent Decisions</div>
      <table>
        <thead>
          <tr>
            <th>event</th>
            <th>as_of → target</th>
            <th>status</th>
            <th>direction</th>
            <th>P(UP)</th>
            <th>model</th>
            <th>drift</th>
            <th>receipt</th>
          </tr>
        </thead>
        <tbody id="decRows">
          <tr><td colspan="8" class="muted">No decisions recorded yet. Click "Connect to market server" to start live replay.</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <dialog id="connModal">
    <h3 style="margin:0 0 6px;font-size:1.05rem;">Connect to market server</h3>
    <p style="margin:0 0 12px;font-size:0.82rem;color:#8b949e;">Enter the instructor central URL, session ID, and bearer token.</p>
    <form onsubmit="submitConnect(event)">
      <label>Market API URL</label>
      <input id="mUrl" type="url" placeholder="http://192.168.1.50:9000" required />
      <label>Session ID</label>
      <input id="mSess" type="text" placeholder="demo-01" required />
      <label>Bearer Token</label>
      <input id="mTok" type="password" placeholder="Paste MARKET_API_TOKEN" required />
      <div style="display:flex;justify-content:flex-end;gap:10px;margin-top:18px;">
        <button type="button" class="btn-sec" onclick="document.getElementById('connModal').close()">Cancel</button>
        <button type="submit" class="btn-primary">Connect</button>
      </div>
    </form>
  </dialog>

  <script>
    async function submitConnect(e) {
      e.preventDefault();
      await fetch('/configure/replay', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          market_api_url: document.getElementById('mUrl').value.trim(),
          session_id: document.getElementById('mSess').value.trim(),
          market_api_token: document.getElementById('mTok').value.trim()
        })
      });
      document.getElementById('connModal').close();
      loadDashboard();
    }

    async function loadDashboard() {
      try {
        const s = await (await fetch('/agent/status')).json();
        document.getElementById('cState').textContent = (s.state || 'IDLE').toUpperCase();
        document.getElementById('cAct').textContent = s.last_action || '—';
        document.getElementById('cEvt').textContent = s.last_event_id || '—';
        document.getElementById('cPhase').textContent = s.phase || (s.state === 'LISTENING' ? 'OPEN' : 'READY');
        document.getElementById('cModel').textContent = s.model_version || 'nvda-v1';
        const dEl = document.getElementById('cDrift');
        dEl.textContent = s.drift_detected ? 'DETECTED' : 'OK';
        dEl.className = s.drift_detected ? 'warn' : 'up';
        document.getElementById('cRcpt').textContent = s.last_receipt_id ? s.last_receipt_id.slice(0, 14) + '...' : '—';
        if (s.market_api_url) {
          document.getElementById('topSub').textContent = `Roll ${s.roll_no || '22i-2386'} • mode replay • connected to ${s.market_api_url} • session ${s.session_id || ''}`;
        }
      } catch (e) {}

      try {
        const r = await fetch('/prediction/latest');
        if (r.ok) {
          const p = await r.json();
          const dir = p.direction || p.status || '—';
          const dEl = document.getElementById('cDir');
          dEl.textContent = dir;
          dEl.className = 'big ' + (dir === 'UP' ? 'up' : 'down');
          const pct = p.probability_up != null ? (p.probability_up * 100).toFixed(1) + '%' : 'ABSTAIN';
          document.getElementById('cProb').textContent = 'P(UP) ' + pct;
          document.getElementById('cReason').textContent = p.reason_code || 'OK';
          document.getElementById('cBar').style.width = p.probability_up != null ? (p.probability_up * 100) + '%' : '0%';
          document.getElementById('cDates').textContent = `as_of ${p.as_of || '—'} → ${p.target_date || '—'}`;
        }
      } catch (e) {}

      try {
        const rows = await (await fetch('/predictions/recent')).json();
        if (Array.isArray(rows) && rows.length > 0) {
          document.getElementById('cSubCount').textContent = rows.length;
          document.getElementById('cAbst').textContent = rows.filter(x => x.status === 'ABSTAINED').length;
          document.getElementById('cFail').textContent = rows.filter(x => x.receipt === 'FAILED').length;
          document.getElementById('decRows').innerHTML = rows.map(r => `
            <tr>
              <td class="mono">${r.event_id || '—'}</td>
              <td class="mono">${r.as_of || '—'} → ${r.target_date || '—'}</td>
              <td>${r.status || '—'}</td>
              <td class="${r.direction === 'UP' ? 'up' : 'down'}"><strong>${r.direction || '—'}</strong></td>
              <td>${r.probability_up != null ? (r.probability_up * 100).toFixed(1) + '%' : '—'}</td>
              <td class="mono">${r.model_version || 'nvda-v1'}</td>
              <td>${r.drift_detected ? '⚠️' : ''}</td>
              <td class="mono">${r.receipt || '—'}</td>
            </tr>`).join('');
        }
      } catch (e) {}
    }

    window.addEventListener('DOMContentLoaded', () => {
      loadDashboard();
      setInterval(loadDashboard, 3000);
    });
  </script>
</body>
</html>"""

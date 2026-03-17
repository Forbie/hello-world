'use strict';

const API = 'http://localhost:5000';

// ── State ──────────────────────────────────────────────────
let allAgents = [];
let sortCol = 'accuracy_score';
let sortDir = 'asc';
let chart = null;

// ── Helpers ────────────────────────────────────────────────
const fmt = {
  num: n => n == null ? '–' : Number(n).toLocaleString('nb-NO'),
  pct: n => n == null ? '–' : (n > 0 ? '+' : '') + Number(n).toFixed(2) + ' %',
  price: n => n == null ? '–' : Number(n).toLocaleString('nb-NO', { style: 'currency', currency: 'NOK', maximumFractionDigits: 0 }),
};

function deltaClass(v) {
  if (v == null) return '';
  if (Math.abs(v) <= 2) return 'delta delta-neutral';
  return v > 0 ? 'delta delta-pos' : 'delta delta-neg';
}

function showToast(msg, duration = 3000) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  setTimeout(() => t.classList.add('hidden'), duration);
}

// ── API calls ──────────────────────────────────────────────
async function fetchJSON(path) {
  const resp = await fetch(API + path);
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}

async function loadSummary() {
  try {
    const s = await fetchJSON('/api/summary');
    document.getElementById('total-listings').textContent = fmt.num(s.total_listings);
    document.getElementById('avg-delta').textContent = fmt.pct(s.avg_market_delta);
    document.getElementById('agent-count').textContent = fmt.num(s.agent_count);
    document.getElementById('agency-count').textContent = fmt.num(s.agency_count);
  } catch (e) {
    console.warn('Summary load failed', e);
  }
}

async function loadAgents() {
  try {
    allAgents = await fetchJSON('/api/agents?min_listings=1');
    renderAgentTable();
    renderChart();
  } catch (e) {
    document.getElementById('agent-tbody').innerHTML =
      '<tr><td colspan="7" class="loading">Kunne ikke laste data. Er backend oppe?</td></tr>';
  }
}

async function loadListings() {
  try {
    const rows = await fetchJSON('/api/listings?limit=30');
    const tbody = document.getElementById('listings-tbody');
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="loading">Ingen salg ennå.</td></tr>';
      return;
    }
    tbody.innerHTML = rows.map(r => `
      <tr>
        <td>${r.address || '–'}</td>
        <td>${r.municipality || '–'}</td>
        <td class="num-col">${fmt.price(r.asking_price)}</td>
        <td class="num-col">${fmt.price(r.sold_price)}</td>
        <td class="num-col"><span class="${deltaClass(r.delta_percent)}">${fmt.pct(r.delta_percent)}</span></td>
        <td>${r.agent_name || '–'}</td>
        <td>${r.agency_name || '–'}</td>
      </tr>`).join('');
  } catch (e) {
    document.getElementById('listings-tbody').innerHTML =
      '<tr><td colspan="7" class="loading">Feil ved lasting.</td></tr>';
  }
}

// ── Render agent table ─────────────────────────────────────
function renderAgentTable() {
  const query = document.getElementById('search-input').value.toLowerCase();
  const filtered = allAgents.filter(a =>
    !query ||
    (a.agent_name || '').toLowerCase().includes(query) ||
    (a.agency_name || '').toLowerCase().includes(query)
  );

  const sorted = [...filtered].sort((a, b) => {
    let av = a[sortCol], bv = b[sortCol];
    if (av == null) av = sortDir === 'asc' ? Infinity : -Infinity;
    if (bv == null) bv = sortDir === 'asc' ? Infinity : -Infinity;
    if (typeof av === 'string') return sortDir === 'asc' ? av.localeCompare(bv, 'nb') : bv.localeCompare(av, 'nb');
    return sortDir === 'asc' ? av - bv : bv - av;
  });

  const maxAcc = Math.max(...filtered.map(a => a.accuracy_score || 0), 1);

  const tbody = document.getElementById('agent-tbody');
  if (!sorted.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="loading">Ingen resultater.</td></tr>';
    return;
  }

  tbody.innerHTML = sorted.map((a, i) => {
    const accPct = Math.max(0, 100 - ((a.accuracy_score || 0) / maxAcc * 100));
    return `<tr>
      <td class="rank-col">${i + 1}</td>
      <td>${a.agent_name || '–'}</td>
      <td>${a.agency_name || '–'}</td>
      <td class="num-col">${fmt.num(a.listing_count)}</td>
      <td class="num-col"><span class="${deltaClass(a.avg_delta)}">${fmt.pct(a.avg_delta)}</span></td>
      <td class="num-col">
        <div class="acc-bar-wrap">
          <span>${a.accuracy_score != null ? a.accuracy_score.toFixed(2) + ' %' : '–'}</span>
          <div class="acc-bar"><div class="acc-bar-fill" style="width:${accPct.toFixed(1)}%"></div></div>
        </div>
      </td>
      <td class="num-col">${fmt.pct(a.min_delta)} / ${fmt.pct(a.max_delta)}</td>
    </tr>`;
  }).join('');
}

// ── Chart ──────────────────────────────────────────────────
function renderChart() {
  const top10 = [...allAgents]
    .filter(a => a.accuracy_score != null)
    .sort((a, b) => a.accuracy_score - b.accuracy_score)
    .slice(0, 10);

  const labels = top10.map(a => a.agent_name || 'Ukjent');
  const deltas = top10.map(a => a.avg_delta);
  const colors = deltas.map(d =>
    Math.abs(d) <= 2 ? '#b45309' : d > 0 ? '#0d7a48' : '#c0392b'
  );

  const ctx = document.getElementById('agentChart').getContext('2d');
  if (chart) chart.destroy();

  chart = new Chart(ctx, {
    type: 'bar',
    data: {
      labels,
      datasets: [{
        label: 'Snitt avvik %',
        data: deltas,
        backgroundColor: colors,
        borderRadius: 4,
        borderSkipped: false,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: ctx => ` ${ctx.parsed.y > 0 ? '+' : ''}${ctx.parsed.y.toFixed(2)} %`,
          },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { font: { size: 12 } } },
        y: {
          grid: { color: '#e2e2de' },
          ticks: {
            callback: v => (v > 0 ? '+' : '') + v + ' %',
            font: { size: 11 },
          },
        },
      },
    },
  });
}

// ── Sort headers ───────────────────────────────────────────
document.querySelectorAll('#agent-table th[data-col]').forEach(th => {
  th.addEventListener('click', () => {
    const col = th.dataset.col;
    if (sortCol === col) {
      sortDir = sortDir === 'asc' ? 'desc' : 'asc';
    } else {
      sortCol = col;
      sortDir = 'asc';
    }
    document.querySelectorAll('#agent-table th').forEach(h => {
      h.classList.remove('sort-asc', 'sort-desc');
    });
    th.classList.add(sortDir === 'asc' ? 'sort-asc' : 'sort-desc');
    renderAgentTable();
  });
});

// ── Search ─────────────────────────────────────────────────
document.getElementById('search-input').addEventListener('input', renderAgentTable);

// ── Buttons ────────────────────────────────────────────────
document.getElementById('seed-btn').addEventListener('click', async () => {
  showToast('Laster inn demo-data…');
  try {
    const r = await fetch(API + '/api/seed', { method: 'POST' });
    const j = await r.json();
    showToast(`Lagt til ${j.seeded} demo-boliger.`);
    await Promise.all([loadSummary(), loadAgents(), loadListings()]);
  } catch (e) {
    showToast('Feil: ' + e.message);
  }
});

document.getElementById('scrape-btn').addEventListener('click', async () => {
  showToast('Starter skraping av Finn.no…', 5000);
  try {
    const r = await fetch(API + '/api/scrape', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pages: 3 }),
    });
    const j = await r.json();
    if (j.status === 'already_running') {
      showToast('Skraping kjører allerede.');
    } else {
      showToast('Skraping startet (dette tar noen minutter)…', 10000);
      setTimeout(async () => {
        await Promise.all([loadSummary(), loadAgents(), loadListings()]);
        showToast('Data oppdatert.');
      }, 30000);
    }
  } catch (e) {
    showToast('Feil: ' + e.message);
  }
});

// ── Init ───────────────────────────────────────────────────
(async () => {
  await Promise.all([loadSummary(), loadAgents(), loadListings()]);
})();

// Pool Comparison — Build pools, simulate, compare metrics

let allAttendees = [];
let poolA = new Set();
let poolB = new Set();
let results = null;

// --- Load attendees from API ---

async function loadAttendees() {
    try {
        const resp = await fetch('/api/attendees');
        if (!resp.ok) throw new Error('Failed to load attendees');
        allAttendees = await resp.json();

        // Pre-populate Pool A with currently admitted agents
        for (const a of allAttendees) {
            if (a.current_status === 'admitted' && !a.exited) {
                poolA.add(a.id);
            }
        }
        // Pool B starts as a copy of Pool A
        poolB = new Set(poolA);

        renderAll();
    } catch (e) {
        console.error('Failed to load attendees:', e);
    }
}

// --- Pool operations ---

function addToPool(id, pool) {
    if (pool === 'a') {
        poolA.add(id);
    } else {
        poolB.add(id);
    }
    results = null;
    renderAll();
}

function removeFromPool(id, pool) {
    if (pool === 'a') {
        poolA.delete(id);
    } else {
        poolB.delete(id);
    }
    results = null;
    renderAll();
}

// --- Simulation ---

async function runComparison() {
    const btn = document.getElementById('simulate-btn');
    const numTicks = parseInt(document.getElementById('ticks-input').value) || 10;

    btn.textContent = 'Running...';
    btn.classList.add('running');
    btn.disabled = true;

    try {
        const resp = await fetch('/api/compare', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                pool_a: Array.from(poolA),
                pool_b: Array.from(poolB),
                num_ticks: numTicks,
            }),
        });

        if (!resp.ok) throw new Error('Comparison failed');
        results = await resp.json();
        renderAll();
    } catch (e) {
        console.error('Comparison failed:', e);
        results = null;
    } finally {
        btn.textContent = 'Simulate';
        btn.classList.remove('running');
        btn.disabled = false;
    }
}

// --- Rendering ---

function renderAll() {
    renderAvailableList();
    renderPoolList('a');
    renderPoolList('b');
    renderMetrics();
}

function renderAvailableList() {
    const container = document.getElementById('available-list');
    const search = (document.getElementById('search-input').value || '').toLowerCase();

    let filtered = allAttendees;
    if (search) {
        filtered = allAttendees.filter(a =>
            a.name.toLowerCase().includes(search) ||
            (a.title || '').toLowerCase().includes(search) ||
            (a.company || '').toLowerCase().includes(search) ||
            (a.interests || []).some(i => i.toLowerCase().includes(search))
        );
    }

    document.getElementById('available-count').textContent = filtered.length;

    let html = '';
    for (const a of filtered) {
        const inA = poolA.has(a.id);
        const inB = poolB.has(a.id);

        let statusClass = 'status-' + a.current_status;
        let statusText = a.current_status;
        if (a.exited) {
            statusClass = 'status-rejected';
            statusText = 'exited';
        }

        html += `<div class="available-person">
            <span class="status-badge ${statusClass}">${statusText}</span>
            <span class="person-name" title="${a.title || ''}${a.company ? ' @ ' + a.company : ''}">${a.name}</span>
            <span class="person-detail">${(a.interests || []).slice(0, 2).join(', ')}</span>
            <div class="add-buttons">
                <button class="add-btn add-a" onclick="addToPool('${a.id}', 'a')" ${inA ? 'disabled style="opacity:0.3"' : ''}>+A</button>
                <button class="add-btn add-b" onclick="addToPool('${a.id}', 'b')" ${inB ? 'disabled style="opacity:0.3"' : ''}>+B</button>
            </div>
        </div>`;
    }
    container.innerHTML = html || '<div style="color:var(--text-muted);padding:20px;text-align:center;font-size:12px;">No attendees found</div>';
}

function renderPoolList(pool) {
    const poolSet = pool === 'a' ? poolA : poolB;
    const containerId = pool === 'a' ? 'pool-a-list' : 'pool-b-list';
    const countId = pool === 'a' ? 'pool-a-count' : 'pool-b-count';
    const container = document.getElementById(containerId);

    document.getElementById(countId).textContent = poolSet.size + ' people';

    if (poolSet.size === 0) {
        container.innerHTML = '<div style="color:var(--text-muted);padding:16px;text-align:center;font-size:12px;">Empty pool</div>';
        return;
    }

    let html = '';
    for (const id of poolSet) {
        const a = allAttendees.find(att => att.id === id);
        if (!a) continue;

        const personality = a.personality ? a.personality.charAt(0).toUpperCase() : '';

        html += `<div class="pool-person">
            <span class="person-name">${a.name}</span>
            <span class="person-meta">${personality}</span>
            <span class="remove-btn" onclick="removeFromPool('${a.id}', '${pool}')">&times;</span>
        </div>`;
    }
    container.innerHTML = html;
}

function renderMetrics() {
    const metricsA = document.getElementById('metrics-a');
    const metricsB = document.getElementById('metrics-b');

    if (!results) {
        metricsA.innerHTML = '<div class="metrics-empty">Run simulation to see predictions</div>';
        metricsB.innerHTML = '<div class="metrics-empty">Run simulation to see predictions</div>';
        return;
    }

    const a = results.pool_a.metrics;
    const b = results.pool_b.metrics;

    metricsA.innerHTML = buildMetricsHTML(a, b);
    metricsB.innerHTML = buildMetricsHTML(b, a);
}

function buildMetricsHTML(mine, theirs) {
    const rows = [
        { label: 'Satisfaction', key: 'avg_satisfaction', fmt: pct, higherBetter: true },
        { label: 'Crowd Energy', key: 'crowd_energy', fmt: pct, higherBetter: true },
        { label: 'Vibe', key: 'vibe', fmt: v => v.toUpperCase(), higherBetter: null },
        { label: 'Exits', key: 'exits', fmt: v => v, higherBetter: false },
        { label: 'Conversations', key: 'conversations', fmt: v => v, higherBetter: true },
        { label: 'At-Risk', key: 'at_risk', fmt: v => v, higherBetter: false },
        { label: 'Avg Quality', key: 'avg_convo_quality', fmt: pct, higherBetter: true },
    ];

    let html = '';
    for (const r of rows) {
        const myVal = mine[r.key];
        const theirVal = theirs[r.key];
        let cls = 'neutral';

        if (r.higherBetter !== null && myVal !== theirVal) {
            if (r.higherBetter) {
                cls = myVal > theirVal ? 'better' : 'worse';
            } else {
                cls = myVal < theirVal ? 'better' : 'worse';
            }
        }

        // Special handling for vibe comparison
        if (r.key === 'vibe') {
            const vibeOrder = ['dead', 'cold', 'cooling', 'warming', 'buzzing'];
            const myRank = vibeOrder.indexOf(myVal);
            const theirRank = vibeOrder.indexOf(theirVal);
            if (myRank > theirRank) cls = 'better';
            else if (myRank < theirRank) cls = 'worse';
            else cls = 'neutral';
        }

        html += `<div class="metric-row">
            <span class="label">${r.label}</span>
            <span class="value ${cls}">${r.fmt(myVal)}</span>
        </div>`;
    }
    return html;
}

function pct(v) {
    return Math.round(v * 100) + '%';
}

// --- Search ---

document.getElementById('search-input').addEventListener('input', () => {
    renderAvailableList();
});

// --- Init ---

loadAttendees();

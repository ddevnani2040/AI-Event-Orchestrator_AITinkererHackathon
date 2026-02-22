// The Bouncer — WebSocket client & DOM updater

let ws = null;
let state = {};
let reconnectTimer = null;

// --- WebSocket Connection ---

function connect() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${protocol}//${window.location.host}/ws`);

    ws.onopen = () => {
        console.log('WebSocket connected');
        if (reconnectTimer) {
            clearTimeout(reconnectTimer);
            reconnectTimer = null;
        }
    };

    ws.onmessage = (event) => {
        try {
            const data = JSON.parse(event.data);
            if (data.type === 'state_update') {
                state = data;
                render(data);
            }
        } catch (e) {
            console.error('Failed to parse message:', e);
        }
    };

    ws.onclose = () => {
        console.log('WebSocket disconnected, reconnecting...');
        reconnectTimer = setTimeout(connect, 2000);
    };

    ws.onerror = (err) => {
        console.error('WebSocket error:', err);
        ws.close();
    };
}

function send(action, params) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action, ...params }));
    }
}

// --- Actions ---

function startSimulation() {
    const seedCount = parseInt(document.getElementById('seed-count').value) || 30;
    const warmupTicks = parseInt(document.getElementById('warmup-ticks').value) || 6;
    const maxCapacity = parseInt(document.getElementById('max-capacity').value) || 60;

    document.getElementById('start-btn').disabled = true;
    document.getElementById('start-btn').textContent = 'Starting...';

    send('start', {
        auto_seed_count: seedCount,
        warmup_ticks: warmupTicks,
        max_capacity: maxCapacity,
    });
}

function doAdmit() { send('admit'); }
function doReject() { send('reject'); }
function doToggle() { send('toggle'); }

// --- Keyboard Shortcuts ---

document.addEventListener('keydown', (e) => {
    // Don't trigger when typing in inputs
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;

    switch (e.key.toLowerCase()) {
        case 'a':
            doAdmit();
            break;
        case 'r':
            doReject();
            break;
        case ' ':
            e.preventDefault();
            doToggle();
            break;
    }
});

// --- Render ---

function render(data) {
    // Switch screens
    const setupScreen = document.getElementById('setup-screen');
    const dashboard = document.getElementById('dashboard');
    const hints = document.getElementById('keyboard-hints');

    if (data.phase === 'setup') {
        setupScreen.style.display = '';
        dashboard.style.display = 'none';
        hints.style.display = 'none';
    } else {
        setupScreen.style.display = 'none';
        dashboard.style.display = '';
        hints.style.display = '';
    }

    renderHeader(data);
    renderRoomHealth(data.room);
    renderAttendee(data.current_attendee, data.bouncer_step);
    renderPeople(data.agents);
    renderConversations(data.conversations);
    renderIntel(data);
    renderEventLog(data.event_log);
}

function renderHeader(data) {
    document.getElementById('tick').textContent = data.tick;
    document.getElementById('room-count').textContent = data.room.size;
    document.getElementById('room-max').textContent = data.room.max;
    document.getElementById('queue-count').textContent = data.room.queue;
    document.getElementById('event-type').textContent = formatEventType(data.event_type);

    // Play/Pause badge
    const playState = document.getElementById('play-state');
    if (data.paused) {
        playState.textContent = 'PAUSED';
        playState.className = 'badge badge-paused';
    } else {
        playState.textContent = 'PLAYING';
        playState.className = 'badge badge-playing';
    }

    // Phase badge
    const phaseBadge = document.getElementById('phase-badge');
    phaseBadge.textContent = data.phase.replace('_', ' ').toUpperCase();
}

function renderRoomHealth(room) {
    const satPct = Math.round(room.satisfaction * 100);
    const energyPct = Math.round(room.crowd_energy * 100);

    setBar('health-sat', satPct, satPct > 60 ? 'var(--bar-green)' : satPct > 35 ? 'var(--bar-orange)' : 'var(--bar-red)');
    document.getElementById('health-sat-val').textContent = satPct + '%';

    setBar('health-energy', energyPct, energyPct > 50 ? 'var(--bar-blue)' : energyPct > 25 ? 'var(--bar-orange)' : 'var(--bar-red)');
    document.getElementById('health-energy-val').textContent = energyPct + '%';

    // Vibe
    const vibeEl = document.getElementById('vibe-state');
    vibeEl.textContent = room.vibe.toUpperCase();
    vibeEl.className = 'vibe-' + room.vibe;

    document.getElementById('exit-count').textContent = room.exits;
    document.getElementById('at-risk-count').textContent = room.at_risk;

    // Metrics cards
    const convoRatio = Math.round((room.convo_ratio || 0) * 100);
    const idleRatio = Math.round((room.idle_ratio || 0) * 100);
    const convoQuality = Math.round((room.avg_convo_quality || 0) * 100);
    const contactRate = Math.round((room.avg_contact_likelihood || 0) * 100);

    const convoEl = document.getElementById('m-convo-ratio');
    convoEl.textContent = convoRatio + '%';
    convoEl.className = 'metric-value' + (convoRatio > 60 ? '' : convoRatio > 30 ? ' warning' : ' danger');

    const idleEl = document.getElementById('m-idle-ratio');
    idleEl.textContent = idleRatio + '%';
    idleEl.className = 'metric-value' + (idleRatio < 15 ? '' : idleRatio < 30 ? ' warning' : ' danger');

    document.getElementById('m-convo-quality').textContent = convoQuality + '%';
    document.getElementById('m-contact-rate').textContent = contactRate + '%';
}

function renderAttendee(att, step) {
    const card = document.getElementById('attendee-card');
    const addTitle = document.getElementById('addition-title');
    const addText = document.getElementById('addition-text');
    const scoresTitle = document.getElementById('scores-title');
    const scoresSection = document.getElementById('scores-section');
    const actions = document.getElementById('bouncer-actions');
    const stepIndicator = document.getElementById('bouncer-step-indicator');

    if (!att) {
        card.className = 'attendee-card empty';
        document.getElementById('att-name').textContent = 'Queue empty';
        document.getElementById('att-role').textContent = '';
        document.getElementById('att-interests').textContent = '';
        document.getElementById('att-goals').textContent = '';
        document.getElementById('att-style').textContent = '';
        addTitle.style.display = 'none';
        addText.textContent = '';
        scoresTitle.style.display = 'none';
        scoresSection.style.display = 'none';
        actions.style.display = 'none';
        stepIndicator.textContent = '';
        return;
    }

    card.className = 'attendee-card active';
    document.getElementById('att-name').textContent = att.name;
    document.getElementById('att-role').innerHTML = `<strong>${att.title}</strong>${att.company ? ' @ ' + att.company : ''}`;
    document.getElementById('att-interests').innerHTML = att.interests?.length
        ? `Interests: ${att.interests.join(', ')}`
        : '';
    document.getElementById('att-goals').innerHTML = att.goals?.length
        ? `Goals: ${att.goals.join(', ')}`
        : '';
    document.getElementById('att-style').innerHTML = `${capitalize(att.personality)} / ${capitalize(att.style)}`;

    // Addition
    if (att.addition) {
        addTitle.style.display = '';
        addText.textContent = att.addition;
    } else {
        addTitle.style.display = 'none';
        addText.textContent = '';
    }

    // Scores
    if (att.scores) {
        scoresTitle.style.display = '';
        scoresSection.style.display = '';
        setBar('score-fit', Math.round(att.scores.fit * 100));
        document.getElementById('score-fit-val').textContent = Math.round(att.scores.fit * 100);
        setBar('score-div', Math.round(att.scores.diversity * 100));
        document.getElementById('score-div-val').textContent = Math.round(att.scores.diversity * 100);
        setBar('score-inf', Math.round(att.scores.influence * 100));
        document.getElementById('score-inf-val').textContent = Math.round(att.scores.influence * 100);
        const needScore = att.scores.room_need || att.scores.vibe || 0;
        setBar('score-need', Math.round(needScore * 100));
        document.getElementById('score-need-val').textContent = Math.round(needScore * 100);
        document.getElementById('score-total-val').textContent = att.scores.total.toFixed(2);

        const rec = document.getElementById('recommendation');
        rec.textContent = att.recommendation;
        rec.className = 'recommendation ' + (att.recommendation === 'ADMIT' ? 'admit' : 'reject');
    } else {
        scoresTitle.style.display = 'none';
        scoresSection.style.display = 'none';
    }

    // Actions (only show when waiting for decision)
    if (step === 'waiting') {
        actions.style.display = '';
    } else {
        actions.style.display = 'none';
    }

    // Step indicator
    const stepLabels = {
        'profile': 'Loading profile...',
        'addition': 'Computing perceived addition...',
        'capturing': 'Capturing reaction...',
        'reaction': 'Analyzing reaction...',
        'waiting': 'Waiting for your decision',
        '': '',
    };
    stepIndicator.textContent = stepLabels[step] || step;
    if (step && step !== 'waiting' && step !== '') {
        stepIndicator.classList.add('loading');
    } else {
        stepIndicator.classList.remove('loading');
    }
}

function renderPeople(agents) {
    const container = document.getElementById('people-list');
    document.getElementById('people-count').textContent = agents.length;

    if (agents.length === 0) {
        container.innerHTML = '<div style="color:var(--text-muted);font-size:12px;padding:8px;">No one in the room yet.</div>';
        return;
    }

    let html = '';
    for (const agent of agents) {
        const sat = agent.satisfaction;
        const dotClass = sat > 0.6 ? 'high' : sat > 0.35 ? 'mid' : 'low';
        const statusIcon = agent.status === 'conversing' ? '\u{1F4AC}' : sat < 0.3 ? '\u26A0\uFE0F' : agent.status === 'idle' ? '\u23F8' : '';
        const contrib = agent.contribution != null ? agent.contribution : 0;
        const contribClass = contrib > 0.6 ? 'high' : contrib > 0.35 ? 'mid' : 'low';
        const connections = agent.connections || 0;

        html += `<div class="person-row">
            <span class="person-dot ${dotClass}"></span>
            <span class="person-name" title="${agent.title}${agent.company ? ' @ ' + agent.company : ''}\nMood: ${agent.mood || ''}\nConnections: ${connections}">${agent.name}</span>
            <span class="person-contrib ${contribClass}" title="Contribution score">${(contrib * 100).toFixed(0)}</span>
            <span class="person-sat">${(sat * 100).toFixed(0)}%</span>
            <span class="person-status">${statusIcon}</span>
        </div>`;
    }
    container.innerHTML = html;
}

function renderConversations(convos) {
    const container = document.getElementById('convo-list');

    if (!convos || convos.length === 0) {
        container.innerHTML = '<div style="color:var(--text-muted);font-size:12px;">No active conversations.</div>';
        return;
    }

    let html = '';
    for (const c of convos) {
        const names = c.participants.map(n => n.split(' ')[0]).join(' \u2194 ');
        html += `<div class="convo-item">
            <span class="convo-participants">${names}</span>: <span class="convo-topic">"${c.topic}"</span>
            <span class="convo-progress"> turn ${c.turn}/${c.max_turns}</span>
        </div>`;
    }
    container.innerHTML = html;
}

function renderIntel(data) {
    // Orchestrator
    document.getElementById('orchestrator-notes').textContent = data.orchestrator_notes || 'No analysis yet.';

    // DJ
    const djEl = document.getElementById('dj-info');
    if (data.dj && data.dj.current_topic) {
        djEl.innerHTML = `<strong>Topic:</strong> ${data.dj.current_topic}<br>` +
            `<strong>Action:</strong> ${data.dj.action}` +
            (data.dj.last_change_tick ? ` (tick ${data.dj.last_change_tick})` : '') + `<br>` +
            `<em>${data.dj.reason || ''}</em>` +
            (data.dj.next_check_tick ? `<br><span style="color:var(--text-muted)">Next check: tick ${data.dj.next_check_tick}</span>` : '');
    } else {
        djEl.textContent = 'No topic set yet.';
    }

    // Predictions
    const predEl = document.getElementById('predictions');
    if (data.predictions && data.predictions.length > 0) {
        let html = '';
        for (const p of data.predictions) {
            html += `<div class="prediction-item"><strong>${p.agent}</strong> \u2192 ${p.action}</div>`;
        }
        predEl.innerHTML = html;
    } else {
        predEl.innerHTML = '<div style="color:var(--text-muted);font-size:12px;">No predictions yet.</div>';
    }
}

function renderEventLog(log) {
    const container = document.getElementById('event-log');
    if (!log || log.length === 0) {
        container.innerHTML = '<div class="log-entry"><span class="log-tick">[--]</span>Waiting for events...</div>';
        return;
    }

    let html = '';
    for (const entry of log.slice(0, 40)) {
        let cls = 'log-entry';
        const text = entry.text.toLowerCase();
        if (text.includes('admitted')) cls += ' admit';
        else if (text.includes('rejected')) cls += ' reject';
        else if (text.includes('left') || text.includes('exited')) cls += ' exit';

        html += `<div class="${cls}"><span class="log-tick">[T${entry.tick}]</span> ${entry.text}</div>`;
    }
    container.innerHTML = html;
}

// --- Helpers ---

function setBar(id, pct, color) {
    const el = document.getElementById(id);
    if (el) {
        el.style.width = Math.min(100, Math.max(0, pct)) + '%';
        if (color) el.style.background = color;
    }
}

function capitalize(s) {
    if (!s) return '';
    return s.charAt(0).toUpperCase() + s.slice(1);
}

function formatEventType(t) {
    if (!t) return '';
    return t.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

// --- Init ---

connect();

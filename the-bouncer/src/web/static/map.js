// Room Activity Map — Canvas rendering + WebSocket

let ws = null;
let state = {};
let reconnectTimer = null;

// Smoothed positions for each agent (keyed by agent id)
const agentPositions = {};

// --- Room Zones ---
// Each zone: { cx, cy, rx, ry } as fractions of canvas size (0-1)
const ROOM_ZONES = {
    near_stage:     { cx: 0.50, cy: 0.12, rx: 0.15, ry: 0.06 },
    center:         { cx: 0.50, cy: 0.42, rx: 0.18, ry: 0.12 },
    center_left:    { cx: 0.30, cy: 0.38, rx: 0.12, ry: 0.10 },
    center_right:   { cx: 0.70, cy: 0.38, rx: 0.12, ry: 0.10 },
    bar:            { cx: 0.88, cy: 0.30, rx: 0.08, ry: 0.15 },
    lounge:         { cx: 0.12, cy: 0.30, rx: 0.08, ry: 0.15 },
    standing_tables:{ cx: 0.50, cy: 0.68, rx: 0.15, ry: 0.08 },
    entrance:       { cx: 0.50, cy: 0.90, rx: 0.20, ry: 0.05 },
    corner_bl:      { cx: 0.10, cy: 0.85, rx: 0.07, ry: 0.06 },
    corner_br:      { cx: 0.90, cy: 0.85, rx: 0.07, ry: 0.06 },
    corner_tl:      { cx: 0.08, cy: 0.10, rx: 0.06, ry: 0.06 },
    corner_tr:      { cx: 0.92, cy: 0.10, rx: 0.06, ry: 0.06 },
};

// Zones for conversations (cycled through)
const CONVO_ZONE_ORDER = [
    'center', 'center_left', 'center_right', 'lounge', 'bar',
    'near_stage', 'standing_tables'
];

// Zones for idle agents
const IDLE_SHORT_ZONES = ['standing_tables', 'lounge', 'bar', 'center_left', 'center_right'];
const IDLE_LONG_ZONES = ['corner_bl', 'corner_br', 'corner_tl', 'corner_tr', 'entrance'];

// --- DJB2 hash for stable positions ---
function djb2(str) {
    let hash = 5381;
    for (let i = 0; i < str.length; i++) {
        hash = ((hash << 5) + hash) + str.charCodeAt(i);
        hash = hash & hash; // Convert to 32-bit int
    }
    return Math.abs(hash);
}

// Seeded pseudo-random from hash
function seededRandom(hash, index) {
    const x = Math.sin(hash + index * 127.1) * 43758.5453;
    return x - Math.floor(x);
}

// --- WebSocket ---

function connect() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${protocol}//${window.location.host}/ws`);

    ws.onopen = () => {
        console.log('Map WebSocket connected');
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
                updateHeader(data);
                drawMap(data);
            }
        } catch (e) {
            console.error('Parse error:', e);
        }
    };

    ws.onclose = () => {
        console.log('Map WebSocket disconnected, reconnecting...');
        reconnectTimer = setTimeout(connect, 2000);
    };

    ws.onerror = (err) => {
        console.error('WebSocket error:', err);
        ws.close();
    };
}

// --- Header updates ---

function updateHeader(data) {
    document.getElementById('tick').textContent = data.tick;
    document.getElementById('room-count').textContent = data.room.size;
    document.getElementById('room-max').textContent = data.room.max;

    const vibeBadge = document.getElementById('vibe-badge');
    const vibe = data.room.vibe || 'cold';
    vibeBadge.textContent = vibe.toUpperCase();
    vibeBadge.className = 'badge badge-vibe vibe-' + vibe;
}

// --- Canvas setup ---

const canvas = document.getElementById('room-canvas');
const ctx = canvas.getContext('2d');
const tooltip = document.getElementById('tooltip');

function resizeCanvas() {
    const container = canvas.parentElement;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = container.clientWidth * dpr;
    canvas.height = container.clientHeight * dpr;
    canvas.style.width = container.clientWidth + 'px';
    canvas.style.height = container.clientHeight + 'px';
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

window.addEventListener('resize', () => {
    resizeCanvas();
    if (state.agents) drawMap(state);
});
resizeCanvas();

// --- Drawing ---

function getAgentColor(agent) {
    // Priority: at-risk (red) > wallflower (orange) > moderate (yellow) > engaged (green)
    if (agent.satisfaction < 0.3) return '#f85149'; // red
    if (agent.consecutive_idle_ticks >= 3) return '#f0883e'; // orange
    if (agent.satisfaction <= 0.5) return '#d29922'; // yellow
    return '#3fb950'; // green
}

function getAgentRadius(agent, agentCount) {
    const isExtrovert = agent.personality_type === 'extrovert';
    let base = isExtrovert ? 8 : 5;
    // Reduce when crowded
    if (agentCount > 40) {
        base = isExtrovert ? 6 : 4;
    }
    if (agentCount > 80) {
        base = isExtrovert ? 5 : 3;
    }
    return base;
}

function computeTargetPosition(agent, conversations, agentIndex, allAgents) {
    const w = canvas.style.width ? parseInt(canvas.style.width) : canvas.width;
    const h = canvas.style.height ? parseInt(canvas.style.height) : canvas.height;
    const hash = djb2(agent.id || agent.name);

    // Check if agent is in a conversation
    let convoIndex = -1;
    let convoParticipants = null;
    let myIndexInConvo = 0;
    if (conversations) {
        for (let ci = 0; ci < conversations.length; ci++) {
            const c = conversations[ci];
            const firstName = agent.name.split(' ')[0];
            const pIdx = c.participants.findIndex(p =>
                p === agent.name || p.split(' ')[0] === firstName
            );
            if (pIdx >= 0) {
                convoIndex = ci;
                convoParticipants = c.participants;
                myIndexInConvo = pIdx;
                break;
            }
        }
    }

    let zone;
    if (convoIndex >= 0) {
        // Conversing: place in a conversation zone
        const zoneKey = CONVO_ZONE_ORDER[convoIndex % CONVO_ZONE_ORDER.length];
        zone = ROOM_ZONES[zoneKey];

        // Spread participants around the zone center
        const angle = (myIndexInConvo / Math.max(1, convoParticipants.length)) * Math.PI * 2;
        const spread = 15 + seededRandom(hash, 3) * 8;
        return {
            x: zone.cx * w + Math.cos(angle) * spread,
            y: zone.cy * h + Math.sin(angle) * spread,
        };
    } else if (agent.consecutive_idle_ticks >= 3) {
        // Long idle: edge zones
        const zoneKey = IDLE_LONG_ZONES[hash % IDLE_LONG_ZONES.length];
        zone = ROOM_ZONES[zoneKey];
    } else {
        // Short idle: mid zones
        const zoneKey = IDLE_SHORT_ZONES[hash % IDLE_SHORT_ZONES.length];
        zone = ROOM_ZONES[zoneKey];
    }

    // Position within the zone using hash for stability
    const offsetX = (seededRandom(hash, 1) - 0.5) * 2 * zone.rx * w;
    const offsetY = (seededRandom(hash, 2) - 0.5) * 2 * zone.ry * h;
    return {
        x: zone.cx * w + offsetX,
        y: zone.cy * h + offsetY,
    };
}

function drawMap(data) {
    const agents = data.agents || [];
    const conversations = data.conversations || [];
    const w = parseInt(canvas.style.width) || canvas.clientWidth;
    const h = parseInt(canvas.style.height) || canvas.clientHeight;

    ctx.clearRect(0, 0, w, h);

    // Draw room background elements
    drawRoomBackground(w, h);

    // Build a set of agents currently in conversations
    const conversing = new Set();
    for (const c of conversations) {
        for (const p of c.participants) {
            conversing.add(p);
        }
    }

    // Compute or smooth positions for each agent
    const drawnAgents = []; // { x, y, radius, color, agent, inConvo }
    for (let i = 0; i < agents.length; i++) {
        const agent = agents[i];
        const target = computeTargetPosition(agent, conversations, i, agents);
        const key = agent.id || agent.name;

        // EMA smooth: 60% prev + 40% new
        if (agentPositions[key]) {
            agentPositions[key].x = 0.6 * agentPositions[key].x + 0.4 * target.x;
            agentPositions[key].y = 0.6 * agentPositions[key].y + 0.4 * target.y;
        } else {
            agentPositions[key] = { x: target.x, y: target.y };
        }

        const pos = agentPositions[key];
        const radius = getAgentRadius(agent, agents.length);
        const color = getAgentColor(agent);
        const firstName = agent.name.split(' ')[0];
        const inConvo = conversing.has(agent.name) || conversing.has(firstName);

        drawnAgents.push({ x: pos.x, y: pos.y, radius, color, agent, inConvo });
    }

    // Draw conversation links
    for (const c of conversations) {
        const points = [];
        for (const pName of c.participants) {
            const da = drawnAgents.find(d =>
                d.agent.name === pName || d.agent.name.split(' ')[0] === pName.split(' ')[0]
            );
            if (da) points.push(da);
        }
        if (points.length >= 2) {
            ctx.strokeStyle = 'rgba(88, 166, 255, 0.25)';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(points[0].x, points[0].y);
            for (let i = 1; i < points.length; i++) {
                ctx.lineTo(points[i].x, points[i].y);
            }
            if (points.length > 2) ctx.closePath();
            ctx.stroke();
        }
    }

    // Draw agents
    for (const da of drawnAgents) {
        // Blue ring if in conversation
        if (da.inConvo) {
            ctx.beginPath();
            ctx.arc(da.x, da.y, da.radius + 3, 0, Math.PI * 2);
            ctx.strokeStyle = '#58a6ff';
            ctx.lineWidth = 2;
            ctx.stroke();
        }

        // Agent dot
        ctx.beginPath();
        ctx.arc(da.x, da.y, da.radius, 0, Math.PI * 2);
        ctx.fillStyle = da.color;
        ctx.fill();

        // Name label for larger dots or when not too crowded
        if (agents.length <= 50) {
            ctx.fillStyle = 'rgba(230, 237, 243, 0.6)';
            ctx.font = '10px -apple-system, sans-serif';
            ctx.textAlign = 'center';
            ctx.fillText(da.agent.name.split(' ')[0], da.x, da.y + da.radius + 12);
        }
    }

    // Store for hover detection
    canvas._drawnAgents = drawnAgents;
}

function drawRoomBackground(w, h) {
    // Subtle zone indicators
    ctx.fillStyle = 'rgba(255, 255, 255, 0.02)';

    // Stage area
    ctx.fillRect(w * 0.25, 0, w * 0.5, h * 0.06);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.015)';

    // Center area
    ctx.beginPath();
    ctx.ellipse(w * 0.5, h * 0.42, w * 0.2, h * 0.14, 0, 0, Math.PI * 2);
    ctx.fill();

    // Zone labels
    ctx.fillStyle = 'rgba(110, 118, 129, 0.4)';
    ctx.font = '10px monospace';
    ctx.textAlign = 'center';

    ctx.fillText('STAGE', w * 0.5, h * 0.04);
    ctx.fillText('CENTER', w * 0.5, h * 0.32);
    ctx.fillText('BAR', w * 0.88, h * 0.20);
    ctx.fillText('LOUNGE', w * 0.12, h * 0.20);
    ctx.fillText('STANDING TABLES', w * 0.5, h * 0.62);
    ctx.fillText('ENTRANCE', w * 0.5, h * 0.96);

    // Room boundary
    ctx.strokeStyle = 'rgba(48, 54, 61, 0.5)';
    ctx.lineWidth = 1;
    ctx.strokeRect(2, 2, w - 4, h - 4);
}

// --- Hover / Tooltip ---

canvas.addEventListener('mousemove', (e) => {
    if (!canvas._drawnAgents) return;

    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;

    let closest = null;
    let closestDist = Infinity;

    for (const da of canvas._drawnAgents) {
        const dx = da.x - mx;
        const dy = da.y - my;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < 10 + da.radius && dist < closestDist) {
            closestDist = dist;
            closest = da;
        }
    }

    if (closest) {
        const a = closest.agent;
        document.getElementById('tip-name').textContent = a.name;
        document.getElementById('tip-title').textContent =
            a.title + (a.company ? ' @ ' + a.company : '');
        document.getElementById('tip-satisfaction').textContent =
            'Satisfaction: ' + Math.round(a.satisfaction * 100) + '%';
        document.getElementById('tip-mood').textContent = 'Mood: ' + (a.mood || 'unknown');
        document.getElementById('tip-status').textContent =
            'Status: ' + (a.status || 'idle') +
            (a.consecutive_idle_ticks > 0 ? ' (idle ' + a.consecutive_idle_ticks + ' ticks)' : '');

        // Position tooltip
        const tipEl = tooltip;
        tipEl.style.display = 'block';

        let tipX = e.clientX - rect.left + 16;
        let tipY = e.clientY - rect.top - 10;

        // Keep tooltip in viewport
        if (tipX + 200 > rect.width) tipX = e.clientX - rect.left - 210;
        if (tipY + 120 > rect.height) tipY = e.clientY - rect.top - 120;
        if (tipY < 0) tipY = 10;

        tipEl.style.left = tipX + 'px';
        tipEl.style.top = tipY + 'px';
    } else {
        tooltip.style.display = 'none';
    }
});

canvas.addEventListener('mouseleave', () => {
    tooltip.style.display = 'none';
});

// --- Init ---

connect();

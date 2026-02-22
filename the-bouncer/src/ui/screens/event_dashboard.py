"""Event dashboard screen -- live view of room, conversations, metrics, and step inspector.

Layout:
    +------------------------------------------------------+
    | EVENT DASHBOARD             Tick: 7  Vibe: ENERGETIC  |
    +------------------+-----------------------------------+
    | ROOM (12/20)     | CONVERSATIONS                      |
    | @ Sarah (0.82)   | Sarah <-> Bob: "Production ML at  |
    | @ Bob (0.71)     |   scale" (turn 3/6)                |
    | ~ James (0.45)   | Alice <-> James <-> Chen: "RAG vs |
    | ! Dave (0.22)    |   fine-tuning" (turn 2/10)         |
    |                  | Dave -> idle (looking for group)   |
    +------------------+-----------------------------------+
    | METRICS          | ORCHESTRATOR NOTES                 |
    | Avg Satis: 0.58  | "Room is tech-heavy. Consider      |
    | CrowdEnrgy: 0.60 |  admitting non-technical profiles  |
    | Exits: 1         |  for diversity."                   |
    | Queue: 18        |                                    |
    +------------------+-----------------------------------+
    | STEP INSPECTOR   | REASONING TRACE (Tick 7)           |
    | Select agent:    | Agent: Sarah Chen                  |
    | > Sarah Chen     | 1. PERCEIVE: Saw Bob arrive        |
    |   Bob Martinez   | 2. EVALUATE: Approach Bob           |
    |   Alice Wong     | 3. ACT: Started conversation       |
    |                  | 4. REFLECT: Satisfaction +0.12     |
    +------------------+-----------------------------------+
    | [Space] Play/Pause  [Tab] Bouncer  [Up/Dn] Agent     |
    +------------------------------------------------------+
"""

from __future__ import annotations

from typing import Optional

from textual.app import ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Static, OptionList, Label
from textual.widgets.option_list import Option


def _satisfaction_indicator(value: float) -> str:
    """Return a colored indicator for satisfaction level."""
    if value >= 0.6:
        return "[green]@[/green]"
    elif value >= 0.35:
        return "[yellow]~[/yellow]"
    else:
        return "[red]![/red]"


def _satisfaction_color(value: float) -> str:
    """Return color name for satisfaction level."""
    if value >= 0.6:
        return "green"
    elif value >= 0.35:
        return "yellow"
    else:
        return "red"


def _vibe_color(vibe: str) -> str:
    """Return color for vibe state."""
    vibe_lower = vibe.lower()
    if vibe_lower in ("buzzing", "energetic", "peak_engagement"):
        return "green"
    elif vibe_lower in ("warming", "finding_groove", "recovering"):
        return "yellow"
    elif vibe_lower in ("cooling", "declining", "stale"):
        return "#ff8800"
    elif vibe_lower in ("cold", "dead"):
        return "red"
    return "white"


class EventDashboard(Widget):
    """Live event dashboard showing room state, conversations, metrics, and reasoning traces.

    Updated in real-time as events flow through the bus. Supports agent
    selection for the step inspector via up/down arrow keys.
    """

    DEFAULT_CSS = """
    EventDashboard {
        layout: vertical;
        height: 100%;
        width: 100%;
    }

    #dashboard-header-bar {
        height: 3;
        background: #1a1a2e;
        color: #8be9fd;
        text-align: center;
        padding: 1 2;
        text-style: bold;
        width: 100%;
    }

    #dashboard-top-row {
        layout: horizontal;
        height: 1fr;
        width: 100%;
    }

    #dashboard-mid-row {
        layout: horizontal;
        height: 1fr;
        width: 100%;
    }

    #dashboard-bottom-row {
        layout: horizontal;
        height: 1fr;
        width: 100%;
    }

    #room-box {
        width: 35%;
        border: round #8be9fd;
        padding: 1 2;
        overflow-y: auto;
    }

    #conversations-box {
        width: 65%;
        border: round #8be9fd;
        padding: 1 2;
        overflow-y: auto;
    }

    #metrics-box {
        width: 35%;
        border: round #bd93f9;
        padding: 1 2;
    }

    #orchestrator-box {
        width: 65%;
        border: round #f1fa8c;
        padding: 1 2;
        overflow-y: auto;
    }

    #inspector-select-box {
        width: 35%;
        border: round #ff79c6;
        padding: 1 2;
        overflow-y: auto;
    }

    #reasoning-box {
        width: 65%;
        border: round #ff79c6;
        padding: 1 2;
        overflow-y: auto;
    }

    #dashboard-footer-bar {
        height: 3;
        background: #16213e;
        color: #a1a1aa;
        text-align: center;
        padding: 1 2;
        width: 100%;
    }

    .panel-title {
        text-style: bold;
        margin-bottom: 1;
    }
    """

    # Reactive state
    tick: reactive[int] = reactive(0)
    room_size: reactive[int] = reactive(0)
    max_capacity: reactive[int] = reactive(20)
    vibe_state: reactive[str] = reactive("COLD")
    is_paused: reactive[bool] = reactive(False)
    overall_satisfaction: reactive[float] = reactive(0.5)
    crowd_energy: reactive[float] = reactive(0.0)
    active_conversations_count: reactive[int] = reactive(0)
    exit_count: reactive[int] = reactive(0)
    queue_size: reactive[int] = reactive(0)

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        # State for rendering
        self._agents: list[dict] = []  # [{name, satisfaction, status, ...}]
        self._conversations: list[dict] = []  # [{participants, topic, turn, max_turns}]
        self._orchestrator_notes: str = "Waiting for orchestrator analysis..."
        self._event_feed: list[str] = []
        self._reasoning_traces: dict[str, list[dict]] = {}  # agent_id -> trace steps
        self._selected_agent_id: Optional[str] = None
        self._selected_agent_index: int = 0

    def compose(self) -> ComposeResult:
        yield Static("", id="dashboard-header-bar")
        yield Container(
            Static("", id="room-box"),
            Static("", id="conversations-box"),
            id="dashboard-top-row",
        )
        yield Container(
            Static("", id="metrics-box"),
            Static("", id="orchestrator-box"),
            id="dashboard-mid-row",
        )
        yield Container(
            Static("", id="inspector-select-box"),
            Static("", id="reasoning-box"),
            id="dashboard-bottom-row",
        )
        yield Static("", id="dashboard-footer-bar")

    def on_mount(self) -> None:
        """Initialize the dashboard with empty state."""
        self._refresh_header()
        self._refresh_footer()
        self._refresh_room()
        self._refresh_conversations()
        self._refresh_metrics()
        self._refresh_orchestrator()
        self._refresh_inspector()
        self._refresh_reasoning()

    def watch_tick(self) -> None:
        self._refresh_header()

    def watch_vibe_state(self) -> None:
        self._refresh_header()

    def watch_is_paused(self) -> None:
        self._refresh_header()
        self._refresh_footer()

    def watch_overall_satisfaction(self) -> None:
        self._refresh_metrics()

    def watch_crowd_energy(self) -> None:
        self._refresh_metrics()

    def watch_room_size(self) -> None:
        self._refresh_header()
        self._refresh_metrics()

    def watch_queue_size(self) -> None:
        self._refresh_metrics()

    def _refresh_header(self) -> None:
        """Update the dashboard header."""
        status = "PAUSED" if self.is_paused else "RUNNING"
        vibe_col = _vibe_color(self.vibe_state)
        header = self.query_one("#dashboard-header-bar", Static)
        header.update(
            f"EVENT DASHBOARD                    "
            f"Tick: {self.tick}  "
            f"Vibe: [{vibe_col}]{self.vibe_state}[/{vibe_col}]  "
            f"[{status}]"
        )

    def _refresh_footer(self) -> None:
        """Update the footer with keybindings."""
        footer = self.query_one("#dashboard-footer-bar", Static)
        footer.update(
            f"[Space] {'Resume' if self.is_paused else 'Pause'}    "
            f"[Tab] Bouncer    "
            f"[Up/Dn] Select Agent    "
            f"[Q] Quit"
        )

    def _refresh_room(self) -> None:
        """Update the room panel with current agents."""
        room_box = self.query_one("#room-box", Static)

        if not self._agents:
            room_box.update(
                f"[bold #8be9fd]ROOM ({self.room_size}/{self.max_capacity})[/bold #8be9fd]\n\n"
                "[dim]Room is empty -- waiting for admissions...[/dim]"
            )
            return

        lines = [f"[bold #8be9fd]ROOM ({self.room_size}/{self.max_capacity})[/bold #8be9fd]\n"]

        # Sort by satisfaction descending
        sorted_agents = sorted(self._agents, key=lambda a: a.get("satisfaction", 0), reverse=True)

        for agent in sorted_agents:
            name = agent.get("name", "Unknown")
            sat = agent.get("satisfaction", 0.5)
            indicator = _satisfaction_indicator(sat)
            color = _satisfaction_color(sat)
            status = agent.get("status", "idle")
            status_str = f" ({status})" if status != "idle" else ""

            # Highlight selected agent
            prefix = ">" if agent.get("id") == self._selected_agent_id else " "

            lines.append(
                f"{prefix} {indicator} [{color}]{name} ({sat:.2f})[/{color}]{status_str}"
            )

        lines.append("")
        lines.append("[dim]@ = happy  ~ = neutral  ! = at risk[/dim]")

        room_box.update("\n".join(lines))

    def _refresh_conversations(self) -> None:
        """Update the conversations panel."""
        conv_box = self.query_one("#conversations-box", Static)

        if not self._conversations:
            conv_box.update(
                "[bold #8be9fd]CONVERSATIONS[/bold #8be9fd]\n\n"
                "[dim]No active conversations yet...[/dim]"
            )
            return

        lines = ["[bold #8be9fd]CONVERSATIONS[/bold #8be9fd]\n"]

        for conv in self._conversations:
            participants = conv.get("participants", [])
            topic = conv.get("topic", "")
            turn = conv.get("turn", 0)
            max_turns = conv.get("max_turns", 6)
            is_group = len(participants) > 2

            if is_group:
                parts_str = " + ".join(participants[:4])
                if len(participants) > 4:
                    parts_str += f" +{len(participants) - 4}"
                prefix = "GRP"
            else:
                parts_str = " <-> ".join(participants[:2])
                prefix = "1:1"

            topic_display = f'"{topic}"' if topic else ""
            lines.append(
                f"  {prefix} {parts_str}: {topic_display} (turn {turn}/{max_turns})"
            )

        # Show idle agents
        idle_agents = [a for a in self._agents if a.get("status") == "idle"]
        if idle_agents:
            lines.append("")
            for agent in idle_agents[:5]:
                name = agent.get("name", "Unknown")
                idle_ticks = agent.get("consecutive_idle_ticks", 0)
                lines.append(f"  --- {name} ({idle_ticks} tick{'s' if idle_ticks != 1 else ''} idle)")
            if len(idle_agents) > 5:
                lines.append(f"  --- ... and {len(idle_agents) - 5} more idle")

        # Show current topic
        lines.append("")
        lines.append(f"[dim]Topic: \"{self._get_current_topic()}\"[/dim]")

        conv_box.update("\n".join(lines))

    def _refresh_metrics(self) -> None:
        """Update the metrics panel."""
        metrics_box = self.query_one("#metrics-box", Static)

        sat_color = _satisfaction_color(self.overall_satisfaction)
        bar_width = 20
        filled = int(self.overall_satisfaction * bar_width)
        empty = bar_width - filled
        sat_bar = f"[{sat_color}]{'=' * filled}[/{sat_color}][dim]{'-' * empty}[/dim]"

        group_count = len([c for c in self._conversations if len(c.get("participants", [])) > 2])
        total_conv = len(self._conversations) if self._conversations else 0
        group_ratio = f"{group_count}/{total_conv}" if total_conv > 0 else "0/0"

        metrics_box.update(
            f"[bold #bd93f9]METRICS[/bold #bd93f9]\n\n"
            f"[#a1a1aa]Avg Satisfaction:[/#a1a1aa]\n"
            f"  [{sat_color}]{self.overall_satisfaction:.2f}[/{sat_color}] {sat_bar}\n\n"
            f"[#a1a1aa]Crowd Energy:[/#a1a1aa]    {self.crowd_energy:.2f}\n"
            f"[#a1a1aa]Active Convos:[/#a1a1aa]   {self.active_conversations_count}\n"
            f"[#a1a1aa]Group Ratio:[/#a1a1aa]     {group_ratio}\n"
            f"[#a1a1aa]Exits:[/#a1a1aa]           {self.exit_count}\n"
            f"[#a1a1aa]Queue:[/#a1a1aa]           {self.queue_size}\n"
            f"[#a1a1aa]Room:[/#a1a1aa]            {self.room_size}/{self.max_capacity}"
        )

    def _refresh_orchestrator(self) -> None:
        """Update the orchestrator notes panel."""
        orch_box = self.query_one("#orchestrator-box", Static)
        orch_box.update(
            f"[bold #f1fa8c]ORCHESTRATOR NOTES[/bold #f1fa8c]\n\n"
            f"[italic]{self._orchestrator_notes}[/italic]"
        )

    def _refresh_inspector(self) -> None:
        """Update the agent selector panel for the step inspector."""
        inspector_box = self.query_one("#inspector-select-box", Static)

        if not self._agents:
            inspector_box.update(
                "[bold #ff79c6]STEP INSPECTOR[/bold #ff79c6]\n\n"
                "[dim]No agents to inspect yet...[/dim]"
            )
            return

        lines = ["[bold #ff79c6]STEP INSPECTOR[/bold #ff79c6]\n"]
        lines.append("Select agent:\n")

        for i, agent in enumerate(self._agents):
            name = agent.get("name", "Unknown")
            agent_id = agent.get("id", "")
            prefix = "[bold #ff79c6]>[/bold #ff79c6]" if i == self._selected_agent_index else " "
            lines.append(f"  {prefix} {name}")

        inspector_box.update("\n".join(lines))

    def _refresh_reasoning(self) -> None:
        """Update the reasoning trace panel for the selected agent."""
        reasoning_box = self.query_one("#reasoning-box", Static)

        if not self._selected_agent_id or self._selected_agent_id not in self._reasoning_traces:
            agent_name = "None"
            if self._agents and 0 <= self._selected_agent_index < len(self._agents):
                agent_name = self._agents[self._selected_agent_index].get("name", "None")
                self._selected_agent_id = self._agents[self._selected_agent_index].get("id", "")

            if self._selected_agent_id and self._selected_agent_id in self._reasoning_traces:
                pass  # will display below
            else:
                reasoning_box.update(
                    f"[bold #ff79c6]REASONING TRACE (Tick {self.tick})[/bold #ff79c6]\n\n"
                    f"[dim]Agent: {agent_name}[/dim]\n"
                    "[dim]No trace data available for this agent.[/dim]"
                )
                return

        traces = self._reasoning_traces.get(self._selected_agent_id, [])
        agent_name = "Unknown"
        for a in self._agents:
            if a.get("id") == self._selected_agent_id:
                agent_name = a.get("name", "Unknown")
                break

        lines = [
            f"[bold #ff79c6]REASONING TRACE (Tick {self.tick})[/bold #ff79c6]\n",
            f"Agent: [bold]{agent_name}[/bold]\n",
        ]

        if not traces:
            lines.append("[dim]No trace data for this tick.[/dim]")
        else:
            for step in traces:
                phase = step.get("phase", "unknown").upper()
                description = step.get("description", "")
                lines.append(f"[bold #8be9fd]{phase}[/bold #8be9fd]: {description}")

                # Show sub-details if available
                if step.get("observation"):
                    lines.append(f"  [dim]{step['observation']}[/dim]")
                if step.get("inference"):
                    lines.append(f"  [dim]-> {step['inference']}[/dim]")

        reasoning_box.update("\n".join(lines))

    def _get_current_topic(self) -> str:
        """Get the current DJ topic."""
        # Check event feed for most recent topic change
        for entry in reversed(self._event_feed):
            if "topic" in entry.lower():
                return entry.split(":", 1)[-1].strip() if ":" in entry else entry
        return "No topic set"

    # Public update methods called from the app

    def update_agents(self, agents: list[dict]) -> None:
        """Update the room agent list.

        Args:
            agents: List of dicts with keys: id, name, satisfaction, status,
                    consecutive_idle_ticks, current_conversation_id
        """
        self._agents = agents
        self.room_size = len(agents)

        # Update selected agent if needed
        if self._agents and self._selected_agent_index >= len(self._agents):
            self._selected_agent_index = len(self._agents) - 1
        if self._agents and not self._selected_agent_id:
            self._selected_agent_id = self._agents[0].get("id", "")
            self._selected_agent_index = 0

        self._refresh_room()
        self._refresh_inspector()

    def update_conversations(self, conversations: list[dict]) -> None:
        """Update the conversations list.

        Args:
            conversations: List of dicts with keys: participants (list of names),
                          topic, turn, max_turns
        """
        self._conversations = conversations
        self.active_conversations_count = len(conversations)
        self._refresh_conversations()

    def update_orchestrator_notes(self, notes: str) -> None:
        """Update the orchestrator analysis text."""
        self._orchestrator_notes = notes
        self._refresh_orchestrator()

    def update_reasoning_trace(self, agent_id: str, trace_steps: list[dict]) -> None:
        """Update the reasoning trace for an agent.

        Args:
            agent_id: The agent whose trace this is.
            trace_steps: List of dicts with keys: phase, description,
                        observation, inference
        """
        self._reasoning_traces[agent_id] = trace_steps
        if agent_id == self._selected_agent_id:
            self._refresh_reasoning()

    def add_event_feed_entry(self, entry: str) -> None:
        """Add an entry to the event feed."""
        self._event_feed.append(entry)
        # Keep last 50 entries
        if len(self._event_feed) > 50:
            self._event_feed = self._event_feed[-50:]

    def select_next_agent(self) -> None:
        """Move the agent selection down in the step inspector."""
        if not self._agents:
            return
        self._selected_agent_index = (self._selected_agent_index + 1) % len(self._agents)
        self._selected_agent_id = self._agents[self._selected_agent_index].get("id", "")
        self._refresh_inspector()
        self._refresh_reasoning()

    def select_previous_agent(self) -> None:
        """Move the agent selection up in the step inspector."""
        if not self._agents:
            return
        self._selected_agent_index = (self._selected_agent_index - 1) % len(self._agents)
        self._selected_agent_id = self._agents[self._selected_agent_index].get("id", "")
        self._refresh_inspector()
        self._refresh_reasoning()

    def refresh_all(self) -> None:
        """Force a full refresh of all panels."""
        self._refresh_header()
        self._refresh_footer()
        self._refresh_room()
        self._refresh_conversations()
        self._refresh_metrics()
        self._refresh_orchestrator()
        self._refresh_inspector()
        self._refresh_reasoning()

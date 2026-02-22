"""Main Textual App for The Bouncer -- wires all systems together.

Two switchable screens (via Tab):
    1. Bouncer Screen -- admission flow with profile, addition, scores, reaction
    2. Event Dashboard -- room view, conversations, metrics, step inspector

Keybindings:
    Space  -- play/pause the simulation
    A      -- admit current person
    R      -- reject current person
    Tab    -- switch between bouncer screen and dashboard
    Up/Dn  -- select agent in step inspector
    Q      -- quit

The app loads the event config, CSV data, initializes all subsystems, and
runs the event loop. Queue changes (e.g., new rows added to the CSV) are
detected on each tick.
"""

from __future__ import annotations

import asyncio
import csv
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.widgets import Header, Footer, Static

from src.bouncer.bouncer_flow import BouncerFlow, BouncerDecision
from src.bouncer.reaction_analyzer import ReactionAnalyzer, ReactionResult
from src.bouncer.scoring_engine import AdmissionScoringEngine
from src.bouncer.webcam import WebcamCapture
from src.core.event_bus import EventBus, Event, EventType
from src.models.attendee import (
    AttendeeProfile,
    AttendeeState,
    AttendeeStatus,
    PersonalityType,
    ConversationStyle,
)
from src.models.event import EventConfig, EventState
from src.models.scoring import AdmissionScore
from src.ui.screens.bouncer_screen import BouncerScreen
from src.ui.screens.event_dashboard import EventDashboard

logger = logging.getLogger(__name__)

# Default CSV path relative to project root
DEFAULT_CSV_PATH = "data/sample_attendees.csv"


def _find_project_root() -> Path:
    """Walk up from this file to find the project root containing data/."""
    current = Path(__file__).resolve().parent
    while current != current.parent:
        if (current / "data").is_dir():
            return current
        current = current.parent
    return Path(__file__).resolve().parent.parent.parent


def _load_attendees_from_csv(csv_path: Path) -> list[AttendeeProfile]:
    """Load attendee profiles from CSV file.

    Handles semicolon-separated lists and free-text personality/style fields
    by fuzzy-mapping them to the closest enum values.
    """
    from src.utils.csv_loader import _fuzzy_personality, _fuzzy_style

    attendees = []
    if not csv_path.exists():
        logger.warning("CSV file not found: %s", csv_path)
        return attendees

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                profile = AttendeeProfile(
                    id=row["id"].strip(),
                    name=row["name"].strip(),
                    title=row.get("title", "").strip(),
                    company=row.get("company", "").strip(),
                    bio=row.get("bio", "").strip(),
                    interests=[s.strip() for s in row.get("interests", "").split(";") if s.strip()],
                    goals=[s.strip() for s in row.get("goals", "").split(";") if s.strip()],
                    personality_type=_fuzzy_personality(row.get("personality_type", "ambivert")),
                    conversation_style=_fuzzy_style(row.get("conversation_style", "listener")),
                    expertise_areas=[s.strip() for s in row.get("expertise_areas", "").split(";") if s.strip()],
                    linkedin_url=row.get("linkedin_url", ""),
                    github_url=row.get("github_url", ""),
                )
                attendees.append(profile)
            except Exception as e:
                logger.warning("Failed to parse attendee row: %s -- %s", row.get("id", "?"), e)

    logger.info("Loaded %d attendees from %s", len(attendees), csv_path)
    return attendees


class BouncerApp(App):
    """The Bouncer -- AI-Orchestrated Event Management System.

    Terminal UI application that runs the full bouncer admission flow and
    event simulation. Supports mock mode for demo without camera or API keys.
    """

    TITLE = "The Bouncer"
    SUB_TITLE = "AI-Orchestrated Event Management"

    CSS = """
    Screen {
        layout: vertical;
    }

    #screen-container {
        height: 1fr;
        width: 100%;
    }

    #status-bar {
        height: 1;
        background: #282a36;
        color: #f8f8f2;
        padding: 0 2;
    }
    """

    BINDINGS = [
        Binding("space", "toggle_play_pause", "Play/Pause", show=True),
        Binding("a", "admit", "Admit", show=True),
        Binding("r", "reject", "Reject", show=True),
        Binding("tab", "switch_screen", "Switch View", show=True),
        Binding("up", "select_prev_agent", "Prev Agent", show=False),
        Binding("down", "select_next_agent", "Next Agent", show=False),
        Binding("q", "quit", "Quit", show=True),
    ]

    def __init__(
        self,
        config_path: str = "",
        csv_path: str = "",
        mock_mode: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)

        self.mock_mode = mock_mode or os.getenv("BOUNCER_MOCK_MODE") == "1"
        self.project_root = _find_project_root()

        # Load event config
        if config_path:
            config_file = Path(config_path)
            if not config_file.is_absolute():
                config_file = self.project_root / config_path
        else:
            config_file = self.project_root / os.getenv(
                "BOUNCER_EVENT_CONFIG", "data/event_configs/ai_meetup.json"
            )

        if config_file.exists():
            self.event_config = EventConfig.from_json(str(config_file))
            logger.info("Loaded event config: %s", config_file)
        else:
            logger.warning("Config not found: %s -- using defaults", config_file)
            from src.models.scoring import WeightProfile
            self.event_config = EventConfig(
                event_type="ai_meetup",
                ideal_room_size=20,
                max_capacity=30,
                seed_attendees=[],
                min_meaningful_size=5,
                base_weights=WeightProfile(0.25, 0.35, 0.25, 0.15),
                influence_ranks={"ml_researcher": 0.85, "senior_engineer": 0.7},
                topic_categories=["LLMs in Production", "AI Safety"],
                exit_threshold_sustained=0.2,
                exit_threshold_immediate=0.1,
                exit_patience_ticks=5,
            )

        # Load attendees from CSV
        if csv_path:
            csv_file = Path(csv_path)
            if not csv_file.is_absolute():
                csv_file = self.project_root / csv_path
        else:
            csv_file = self.project_root / DEFAULT_CSV_PATH

        self._csv_path = csv_file
        self._all_attendees = _load_attendees_from_csv(csv_file)
        self._known_attendee_ids: set[str] = {a.id for a in self._all_attendees}

        # Initialize event bus
        self.bus = EventBus()

        # Build queue -- seed attendees go directly inside, rest go to queue
        seed_ids = set(self.event_config.seed_attendees)
        self._queue: list[AttendeeProfile] = []
        self._admitted: list[AttendeeState] = []
        self._rejected: list[str] = []

        for attendee in self._all_attendees:
            if attendee.id in seed_ids:
                state = AttendeeState(profile=attendee, status=AttendeeStatus.INSIDE)
                state.satisfaction = 0.5
                self._admitted.append(state)
            else:
                self._queue.append(attendee)

        # Initialize bouncer subsystems
        self._webcam = WebcamCapture(mock_mode=self.mock_mode)
        self._reaction_analyzer = ReactionAnalyzer(
            claude_client=None,  # No Claude client in mock mode
            mock_mode=self.mock_mode,
        )
        self._scoring_engine = AdmissionScoringEngine(
            claude_client=None,  # No Claude client in mock mode
            mock_mode=self.mock_mode,
        )
        self._bouncer_flow = BouncerFlow(
            webcam=self._webcam,
            reaction_analyzer=self._reaction_analyzer,
            scoring_engine=self._scoring_engine,
            event_config=self.event_config,
            mock_mode=self.mock_mode,
        )

        # Simulation state
        self._tick = 0
        self._running = False
        self._paused = True  # start paused
        self._tick_task: Optional[asyncio.Task] = None
        self._presenting = False  # whether we're in the bouncer flow
        self._current_view = "bouncer"  # "bouncer" or "dashboard"

        # Event state tracking
        self._event_state = EventState(config=self.event_config)
        self._orchestrator_context = "Waiting for first tick..."
        self._conversations: list[dict] = []
        self._reasoning_traces: dict[str, list[dict]] = {}

    def compose(self) -> ComposeResult:
        yield Header()
        yield Container(
            BouncerScreen(id="bouncer-screen"),
            EventDashboard(id="event-dashboard"),
            id="screen-container",
        )
        yield Footer()

    def on_mount(self) -> None:
        """Initialize the UI after mount."""
        # Start with bouncer screen visible, dashboard hidden
        self._show_bouncer_screen()

        # Wire bouncer flow callbacks to UI
        self._bouncer_flow.on_profile_displayed = self._on_profile_displayed
        self._bouncer_flow.on_addition_ready = self._on_addition_ready
        self._bouncer_flow.on_capturing = self._on_capturing
        self._bouncer_flow.on_reaction_ready = self._on_reaction_ready
        self._bouncer_flow.on_score_ready = self._on_score_ready

        # Subscribe to bus events for dashboard updates
        self.bus.subscribe_all(self._on_bus_event)

        # Initial UI state
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.max_capacity = self.event_config.max_capacity
        bouncer_screen.room_size = len(self._admitted)
        bouncer_screen.queue_size = len(self._queue)
        bouncer_screen.is_paused = self._paused

        dashboard = self.query_one("#event-dashboard", EventDashboard)
        dashboard.max_capacity = self.event_config.max_capacity
        dashboard.room_size = len(self._admitted)
        dashboard.queue_size = len(self._queue)
        dashboard.is_paused = self._paused
        dashboard.update_agents(self._get_agent_dicts())

        # Present the first person in queue if there is one
        if self._queue:
            self._present_next_attendee()

    def _show_bouncer_screen(self) -> None:
        """Show the bouncer screen, hide the dashboard."""
        self._current_view = "bouncer"
        bouncer = self.query_one("#bouncer-screen", BouncerScreen)
        dashboard = self.query_one("#event-dashboard", EventDashboard)
        bouncer.display = "block"
        dashboard.display = "none"

    def _show_dashboard(self) -> None:
        """Show the event dashboard, hide the bouncer screen."""
        self._current_view = "dashboard"
        bouncer = self.query_one("#bouncer-screen", BouncerScreen)
        dashboard = self.query_one("#event-dashboard", EventDashboard)
        bouncer.display = "none"
        dashboard.display = "block"
        dashboard.refresh_all()

    # --- Keybinding Actions ---

    async def action_toggle_play_pause(self) -> None:
        """Toggle the simulation between playing and paused."""
        if self._paused:
            self._paused = False
            self._running = True
            logger.info("Simulation RESUMED at tick %d", self._tick)
            self._update_pause_state()
            # Start the tick loop
            if self._tick_task is None or self._tick_task.done():
                self._tick_task = asyncio.create_task(self._run_tick_loop())
        else:
            self._paused = True
            logger.info("Simulation PAUSED at tick %d", self._tick)
            self._update_pause_state()

    async def action_admit(self) -> None:
        """Admit the current person in the bouncer flow."""
        if self._bouncer_flow.is_waiting_for_decision:
            self._bouncer_flow.submit_decision("ADMIT")
            # Actually move the attendee
            attendee = self._bouncer_flow.current_attendee
            if attendee is None and self._queue:
                # Flow already cleared, process from queue
                pass
        elif self._queue and not self._presenting:
            # Quick-admit from queue when not in flow
            attendee = self._queue.pop(0)
            self._admit_attendee(attendee)
            self._present_next_attendee()

    async def action_reject(self) -> None:
        """Reject the current person in the bouncer flow."""
        if self._bouncer_flow.is_waiting_for_decision:
            self._bouncer_flow.submit_decision("REJECT")
        elif self._queue and not self._presenting:
            attendee = self._queue.pop(0)
            self._reject_attendee(attendee)
            self._present_next_attendee()

    async def action_switch_screen(self) -> None:
        """Switch between bouncer screen and event dashboard."""
        if self._current_view == "bouncer":
            self._show_dashboard()
        else:
            self._show_bouncer_screen()

    async def action_select_next_agent(self) -> None:
        """Select the next agent in the step inspector."""
        dashboard = self.query_one("#event-dashboard", EventDashboard)
        dashboard.select_next_agent()

    async def action_select_prev_agent(self) -> None:
        """Select the previous agent in the step inspector."""
        dashboard = self.query_one("#event-dashboard", EventDashboard)
        dashboard.select_previous_agent()

    # --- Simulation Loop ---

    async def _run_tick_loop(self) -> None:
        """Main simulation tick loop -- runs while not paused."""
        while self._running and not self._paused:
            await self._run_one_tick()
            # Short delay between ticks for UI responsiveness
            await asyncio.sleep(0.5)

    async def _run_one_tick(self) -> None:
        """Execute one complete simulation tick."""
        self._tick += 1
        logger.info("=== TICK %d ===", self._tick)

        # Check for new attendees in CSV (live reload)
        self._check_csv_for_new_attendees()

        # Emit tick start event
        self.bus.publish(Event(
            type=EventType.TICK_STARTED,
            tick=self._tick,
            timestamp=datetime.now(),
            source="system",
            data={"tick": self._tick},
        ))

        # Phase 1: Bouncer -- present next person if not already presenting
        if not self._presenting and self._queue:
            await self._run_bouncer_phase()

        # Phase 2-6: In mock mode, simulate agent activity
        if self.mock_mode:
            self._simulate_mock_tick()

        # Phase 7: Update scoring
        self._update_event_state()

        # Phase 8: Update UI
        self._sync_ui_state()

        # Emit tick end event
        self.bus.publish(Event(
            type=EventType.TICK_ENDED,
            tick=self._tick,
            timestamp=datetime.now(),
            source="system",
            data={"tick": self._tick},
        ))

    async def _run_bouncer_phase(self) -> None:
        """Present the next attendee to the bouncer."""
        if not self._queue:
            return

        attendee = self._queue[0]
        self._presenting = True

        try:
            room_state = self._get_agent_dicts()
            decision = await self._bouncer_flow.present_attendee(
                attendee=attendee,
                room_state=room_state,
                orchestrator_context=self._orchestrator_context,
                tick=self._tick,
            )

            # Process the decision
            self._queue.pop(0)
            if decision.decision == "ADMIT":
                self._admit_attendee(attendee)
            else:
                self._reject_attendee(attendee)

            # Present next person
            self._present_next_attendee()

        except asyncio.CancelledError:
            logger.info("Bouncer phase cancelled")
        except Exception:
            logger.exception("Error in bouncer phase")
        finally:
            self._presenting = False

    def _present_next_attendee(self) -> None:
        """Show the next person in the queue on the bouncer screen."""
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.queue_size = len(self._queue)

        if self._queue:
            bouncer_screen.display_attendee(self._queue[0])
        else:
            bouncer_screen.clear_attendee()

    def _admit_attendee(self, attendee: AttendeeProfile) -> None:
        """Move an attendee from the queue to the room."""
        state = AttendeeState(profile=attendee, status=AttendeeStatus.INSIDE)
        state.satisfaction = 0.5
        state.tick_admitted = self._tick
        self._admitted.append(state)

        # Emit event
        self.bus.publish(Event(
            type=EventType.ATTENDEE_ADMITTED,
            tick=self._tick,
            timestamp=datetime.now(),
            source="bouncer",
            data={
                "attendee_id": attendee.id,
                "attendee_name": attendee.name,
                "tick": self._tick,
            },
        ))

        logger.info("ADMITTED: %s (%s @ %s)", attendee.name, attendee.title, attendee.company)

    def _reject_attendee(self, attendee: AttendeeProfile) -> None:
        """Reject an attendee."""
        self._rejected.append(attendee.id)

        # Emit event
        self.bus.publish(Event(
            type=EventType.ATTENDEE_REJECTED,
            tick=self._tick,
            timestamp=datetime.now(),
            source="bouncer",
            data={
                "attendee_id": attendee.id,
                "attendee_name": attendee.name,
                "tick": self._tick,
            },
        ))

        logger.info("REJECTED: %s (%s @ %s)", attendee.name, attendee.title, attendee.company)

    # --- CSV Live Reload ---

    def _check_csv_for_new_attendees(self) -> None:
        """Check the CSV file for newly added attendees and add them to the queue.

        This enables editing the CSV in real-time to add new people to the
        queue while the simulation is running.
        """
        if not self._csv_path.exists():
            return

        all_attendees = _load_attendees_from_csv(self._csv_path)
        new_count = 0
        for attendee in all_attendees:
            if attendee.id not in self._known_attendee_ids:
                self._known_attendee_ids.add(attendee.id)
                self._queue.append(attendee)
                new_count += 1
                logger.info("New attendee detected in CSV: %s", attendee.name)

        if new_count > 0:
            logger.info("Added %d new attendees from CSV to queue", new_count)
            # Update the bouncer screen if no one is being presented
            if not self._presenting:
                self._present_next_attendee()

    # --- Mock Simulation ---

    def _simulate_mock_tick(self) -> None:
        """Simulate agent activity in mock mode.

        Generates plausible satisfaction changes, conversations, and
        orchestrator analysis without real Claude API calls.
        """
        import random

        # Update agent satisfaction with random walk
        for agent_state in self._admitted:
            if agent_state.status != AttendeeStatus.INSIDE:
                continue

            # Random satisfaction drift
            delta = random.uniform(-0.08, 0.12)
            agent_state.satisfaction = max(0.1, min(1.0, agent_state.satisfaction + delta))

            # Random energy decay
            agent_state.energy = max(0.2, agent_state.energy - random.uniform(0.01, 0.05))

            # Random mood
            if agent_state.satisfaction > 0.7:
                agent_state.mood = random.choice(["excited", "engaged", "happy"])
            elif agent_state.satisfaction > 0.4:
                agent_state.mood = random.choice(["neutral", "interested", "calm"])
            else:
                agent_state.mood = random.choice(["bored", "frustrated", "disengaged"])

            # Track idle vs conversation
            if random.random() < 0.6:
                agent_state.last_action = "conversing"
                agent_state.consecutive_idle_ticks = 0
            else:
                agent_state.last_action = "idle"
                agent_state.consecutive_idle_ticks += 1

        # Simulate some conversations
        self._conversations = []
        active_agents = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]
        if len(active_agents) >= 2:
            # Create 1-3 mock conversations
            num_convos = min(random.randint(1, 3), len(active_agents) // 2)
            used = set()
            topics = self.event_config.topic_categories or ["General Discussion"]

            for _ in range(num_convos):
                available = [a for a in active_agents if a.profile.id not in used]
                if len(available) < 2:
                    break

                participants = random.sample(available, min(random.randint(2, 3), len(available)))
                for p in participants:
                    used.add(p.profile.id)

                self._conversations.append({
                    "participants": [p.profile.name for p in participants],
                    "topic": random.choice(topics),
                    "turn": random.randint(1, 6),
                    "max_turns": 6 if len(participants) == 2 else 10,
                })

        # Simulate orchestrator analysis
        if self._tick % 3 == 0:
            room_count = len(active_agents)
            satisfaction_avg = (
                sum(a.satisfaction for a in active_agents) / room_count
                if room_count > 0 else 0
            )
            personality_counts = {}
            for a in active_agents:
                pt = a.profile.personality_type.value
                personality_counts[pt] = personality_counts.get(pt, 0) + 1

            idle_count = len([a for a in active_agents if a.consecutive_idle_ticks > 2])

            notes_parts = []
            if satisfaction_avg < 0.4:
                notes_parts.append("Satisfaction is dropping -- room may need fresh energy.")
            elif satisfaction_avg > 0.6:
                notes_parts.append("Room vibe is positive -- conversations are productive.")
            else:
                notes_parts.append("Room is finding its groove -- satisfaction is moderate.")

            if idle_count > 2:
                notes_parts.append(f"{idle_count} people are idle -- extroverts needed to activate them.")

            extrovert_ratio = personality_counts.get("extrovert", 0) / max(1, room_count)
            if extrovert_ratio < 0.3:
                notes_parts.append("Room is introvert-heavy -- could use more social energy.")

            if room_count < self.event_config.min_meaningful_size:
                notes_parts.append(
                    f"Room below minimum ({room_count}/{self.event_config.min_meaningful_size})"
                    " -- scoring not yet active."
                )

            self._orchestrator_context = " ".join(notes_parts)

        # Generate mock reasoning traces
        for agent_state in active_agents[:5]:  # only for first 5 to keep it fast
            self._reasoning_traces[agent_state.profile.id] = [
                {
                    "phase": "perceive",
                    "description": f"Scanned room: {len(active_agents)} agents present",
                    "observation": f"Free agents available. Current topic active.",
                    "inference": "",
                },
                {
                    "phase": "evaluate",
                    "description": f"Mood: {agent_state.mood}, Energy: {agent_state.energy:.2f}",
                    "observation": f"Satisfaction: {agent_state.satisfaction:.2f}",
                    "inference": f"Action: {agent_state.last_action}",
                },
                {
                    "phase": "act",
                    "description": agent_state.last_action,
                    "observation": "",
                    "inference": "",
                },
                {
                    "phase": "reflect",
                    "description": f"Satisfaction at {agent_state.satisfaction:.2f}",
                    "observation": f"Energy at {agent_state.energy:.2f}",
                    "inference": f"Mood: {agent_state.mood}",
                },
            ]

    # --- State Sync ---

    def _update_event_state(self) -> None:
        """Update the event state with current metrics."""
        active = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]
        self._event_state.current_tick = self._tick
        self._event_state.room_size = len(active)
        self._event_state.total_admitted = len(self._admitted)
        self._event_state.total_rejected = len(self._rejected)
        self._event_state.queue_remaining = len(self._queue)
        self._event_state.active_conversations = len(self._conversations)

        if active:
            self._event_state.overall_satisfaction = (
                sum(a.satisfaction for a in active) / len(active)
            )
        else:
            self._event_state.overall_satisfaction = 0.5

        self._event_state.compute_crowd_energy()

    def _sync_ui_state(self) -> None:
        """Push current state to both UI screens."""
        active = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]

        # Update bouncer screen
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.tick = self._tick
        bouncer_screen.room_size = len(active)
        bouncer_screen.queue_size = len(self._queue)
        bouncer_screen.is_paused = self._paused

        # Update dashboard
        dashboard = self.query_one("#event-dashboard", EventDashboard)
        dashboard.tick = self._tick
        dashboard.room_size = len(active)
        dashboard.queue_size = len(self._queue)
        dashboard.is_paused = self._paused
        dashboard.overall_satisfaction = self._event_state.overall_satisfaction
        dashboard.crowd_energy = self._event_state.crowd_energy
        dashboard.exit_count = self._event_state.total_exited
        dashboard.vibe_state = self._event_state.vibe.value.upper()

        # Update agent list on dashboard
        dashboard.update_agents(self._get_agent_dicts())

        # Update conversations on dashboard
        dashboard.update_conversations(self._conversations)

        # Update orchestrator notes
        dashboard.update_orchestrator_notes(self._orchestrator_context)

        # Update reasoning traces
        for agent_id, traces in self._reasoning_traces.items():
            dashboard.update_reasoning_trace(agent_id, traces)

    def _update_pause_state(self) -> None:
        """Update pause state on both screens."""
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.is_paused = self._paused

        dashboard = self.query_one("#event-dashboard", EventDashboard)
        dashboard.is_paused = self._paused

    def _get_agent_dicts(self) -> list[dict]:
        """Build agent info dicts for the dashboard."""
        result = []
        for agent_state in self._admitted:
            if agent_state.status != AttendeeStatus.INSIDE:
                continue
            result.append({
                "id": agent_state.profile.id,
                "name": agent_state.profile.name,
                "title": agent_state.profile.title,
                "company": agent_state.profile.company,
                "satisfaction": agent_state.satisfaction,
                "energy": agent_state.energy,
                "mood": agent_state.mood,
                "status": agent_state.last_action or "idle",
                "consecutive_idle_ticks": agent_state.consecutive_idle_ticks,
                "personality_type": agent_state.profile.personality_type.value,
            })
        return result

    # --- Bus Event Handler ---

    def _on_bus_event(self, event: Event) -> None:
        """Handle events from the event bus for dashboard updates."""
        dashboard = self.query_one("#event-dashboard", EventDashboard)

        # Build a feed entry
        data = event.data
        entry = ""
        if event.type == EventType.ATTENDEE_ADMITTED:
            entry = f"T{event.tick}: {data.get('attendee_name', '?')} admitted"
        elif event.type == EventType.ATTENDEE_REJECTED:
            entry = f"T{event.tick}: {data.get('attendee_name', '?')} rejected"
        elif event.type == EventType.CONVERSATION_STARTED:
            entry = f"T{event.tick}: Conversation started"
        elif event.type == EventType.AGENT_EXITED:
            entry = f"T{event.tick}: {data.get('agent_id', '?')} exited"
        elif event.type == EventType.TOPIC_CHANGED:
            entry = f"T{event.tick}: Topic -> {data.get('topic', '?')}"
        elif event.type == EventType.VIBE_SHIFT_DETECTED:
            entry = f"T{event.tick}: Vibe shift -> {data.get('new_vibe', '?')}"

        if entry:
            dashboard.add_event_feed_entry(entry)

    # --- Bouncer Flow Callbacks ---

    def _on_profile_displayed(self, attendee: AttendeeProfile) -> None:
        """Called when the bouncer flow displays a new profile."""
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.display_attendee(attendee)

    def _on_addition_ready(self, addition: str) -> None:
        """Called when the perceived addition narrative is ready."""
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.display_addition(addition)

    def _on_capturing(self) -> None:
        """Called when the camera starts capturing."""
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.display_capturing()

    def _on_reaction_ready(self, reaction: ReactionResult) -> None:
        """Called when the reaction analysis is complete."""
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.display_reaction(reaction)

    def _on_score_ready(self, score: AdmissionScore) -> None:
        """Called when the admission score is computed."""
        bouncer_screen = self.query_one("#bouncer-screen", BouncerScreen)
        bouncer_screen.display_score(score)

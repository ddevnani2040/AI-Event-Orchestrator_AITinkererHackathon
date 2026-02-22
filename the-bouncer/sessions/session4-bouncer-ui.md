# Session 4: Bouncer + UI — Webcam, Reaction Analysis, Textual TUI, Integration

## Scope

This session builds the human-facing layer: webcam capture, facial reaction analysis, bouncer admission flow, and the full Textual terminal UI (bouncer screen + live event dashboard). Also wires everything together into the main app and demo script. Depends on Sessions 1-3.

## Files to Create

```
src/
├── bouncer/
│   ├── __init__.py
│   ├── webcam.py              # OpenCV/ffmpeg camera capture + mock mode
│   ├── reaction_analyzer.py   # Claude Vision analysis of bouncer's face
│   ├── bouncer_flow.py        # Full bouncer decision loop
│   └── scoring_engine.py      # Admission score computation
├── ui/
│   ├── __init__.py
│   ├── app.py                 # Textual App main class — play/pause, wiring
│   ├── screens/
│   │   ├── __init__.py
│   │   ├── bouncer_screen.py  # Bouncer admission screen
│   │   └── event_dashboard.py # Live event dashboard + step inspector
│   └── styles/
│       ├── bouncer.tcss       # Bouncer screen CSS
│       └── dashboard.tcss     # Dashboard CSS
scripts/
├── generate_sample_data.py    # Generates sample_attendees.csv
└── run_demo.py                # Demo mode entry point
```

## Key References

- **src/agents/bouncer_advisor/AGENT.md** — Full bouncer advisor spec, camera flow, dashboard layout mockup
- **src/agents/bouncer_advisor/SKILLS.md** — 6 bouncer skills with I/O schemas
- **src/agents/bouncer_advisor/prompts/*.md** — All prompt templates (analyze_fit, analyze_diversity, analyze_reaction, perceived_addition, recommendation)
- **CLAUDE.md** (root) — Core loop, admission score formula, environment variables
- **SKILLS.md** (root) — Dashboard layout mockup, step inspector UI

## Webcam Capture (`src/bouncer/webcam.py`)

```python
import subprocess
import os
from pathlib import Path

class WebcamCapture:
    """Captures a single frame from the webcam."""

    def __init__(self, mock_mode: bool = False):
        self.mock_mode = mock_mode or os.getenv("BOUNCER_MOCK_MODE") == "1"

    async def capture(self, delay_seconds: float = 3.0) -> bytes | None:
        """
        Wait for delay, then capture a single frame.
        Returns JPEG bytes or None if mock mode / capture failed.
        """
        if self.mock_mode:
            return None  # Skip camera in mock mode

        # Use ffmpeg (confirmed installed at /opt/homebrew/bin/ffmpeg)
        output_path = "/tmp/bouncer_capture.jpg"
        try:
            await asyncio.sleep(delay_seconds)
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-y",
                "-f", "avfoundation",
                "-framerate", "30",
                "-i", "0",
                "-frames:v", "1",
                output_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
            if proc.returncode == 0:
                return Path(output_path).read_bytes()
        except Exception:
            pass
        return None
```

### Mock Mode
When `BOUNCER_MOCK_MODE=1`, the webcam is skipped entirely. The reaction analyzer returns a random vibe score (0.3-0.8) for demo purposes.

## Reaction Analyzer (`src/bouncer/reaction_analyzer.py`)

Uses Claude Vision (Sonnet) to analyze the bouncer's facial expression.

**Prompt template: `src/agents/bouncer_advisor/prompts/analyze_reaction.md`**

```python
class ReactionAnalyzer:
    def __init__(self, claude: ClaudeClient, mock_mode: bool = False):
        self.claude = claude
        self.mock_mode = mock_mode

    async def analyze(self, photo_bytes: bytes | None, attendee_name: str) -> ReactionResult:
        """
        Send the bouncer's face photo to Claude Vision.
        Returns: vibe_score (0-1), expression_description, confidence.
        """
        if self.mock_mode or photo_bytes is None:
            return ReactionResult(
                vibe_score=random.uniform(0.3, 0.8),
                expression="(mock mode — no camera)",
                confidence=0.0
            )

        # Claude Vision call with the photo + prompt template
        response = await self.claude.analyze_image(
            image_bytes=photo_bytes,
            prompt=load_prompt("bouncer_advisor", "analyze_reaction", {
                "attendee_name": attendee_name
            }),
            model="claude-sonnet-4-6"
        )
        # Parse structured response
        return ReactionResult(
            vibe_score=response["vibe_score"],
            expression=response["expression_description"],
            confidence=response["confidence"]
        )
```

## Admission Scoring Engine (`src/bouncer/scoring_engine.py`)

Computes the admission score using:
```
A_j = 0.35*FitScore + 0.20*DiversityBonus + 0.20*InfluenceValue + 0.25*BouncerVibeScore
```

Uses 4 of the bouncer advisor skills:
1. **analyze_fit** (`prompts/analyze_fit.md`) → FitScore
2. **analyze_diversity** (`prompts/analyze_diversity.md`) → DiversityBonus
3. **perceived_addition** (`prompts/perceived_addition.md`) → What this person adds to the room
4. **recommendation** (`prompts/recommendation.md`) → Final recommendation text

```python
class AdmissionScoringEngine:
    async def score(
        self,
        attendee: AttendeeProfile,
        room_state: dict,           # current agents, topics, gaps
        orchestrator_analysis: dict, # from Orchestrator
        bouncer_vibe: float,        # from ReactionAnalyzer
        event_config: EventConfig,
    ) -> AdmissionScore:
        """
        Run all scoring components in parallel, combine into final score.
        """
        fit_score, diversity_bonus = await asyncio.gather(
            self._compute_fit(attendee, room_state, event_config),
            self._compute_diversity(attendee, room_state),
        )
        influence_value = event_config.influence_ranks.get(
            attendee.expertise_areas[0], 0.3
        )

        total = (
            0.35 * fit_score
            + 0.20 * diversity_bonus
            + 0.20 * influence_value
            + 0.25 * bouncer_vibe
        )

        recommendation = "ADMIT" if total >= 0.5 else "REJECT"
        return AdmissionScore(
            attendee_id=attendee.id,
            fit_score=fit_score,
            diversity_bonus=diversity_bonus,
            influence_value=influence_value,
            bouncer_vibe_score=bouncer_vibe,
            total=total,
            recommendation=recommendation,
        )
```

## Bouncer Flow (`src/bouncer/bouncer_flow.py`)

Coordinates the full bouncer admission sequence for one person:

```python
class BouncerFlow:
    """Runs the complete bouncer admission flow for one attendee."""

    async def present_attendee(self, attendee: AttendeeProfile) -> BouncerDecision:
        """
        1. Display attendee profile on bouncer screen
        2. Show perceived addition to room (from orchestrator + scoring)
        3. Start camera capture (3-second delay)
        4. Analyze facial reaction
        5. Compute admission score
        6. Show recommendation
        7. Wait for user decision (Admit / Reject)
        8. Return decision
        """
```

## Textual UI

### App (`src/ui/app.py`)

```python
from textual.app import App, ComposeResult
from textual.binding import Binding

class BouncerApp(App):
    BINDINGS = [
        Binding("space", "toggle_play_pause", "Play/Pause"),
        Binding("a", "admit", "Admit"),
        Binding("r", "reject", "Reject"),
        Binding("tab", "switch_screen", "Switch View"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, config_path: str, mock_mode: bool = False):
        super().__init__()
        # Load config, init all systems
        # Wire: EventLoop ↔ EventBus ↔ AgentPool ↔ Scoring ↔ BouncerFlow ↔ UI

    def compose(self) -> ComposeResult:
        # Two screens: bouncer_screen and event_dashboard
        # Header with play/pause status, tick count, room size

    async def action_toggle_play_pause(self):
        """Toggle event simulation."""

    async def action_admit(self):
        """Admit current person from queue."""

    async def action_reject(self):
        """Reject current person from queue."""
```

### Bouncer Screen (`src/ui/screens/bouncer_screen.py`)

Layout (from bouncer_advisor/AGENT.md dashboard mockup):

```
┌─────────────────────────────────────────────────────────┐
│ THE BOUNCER                    Tick: 7  Room: 12/20     │
├─────────────────────────┬───────────────────────────────┤
│ NEXT IN QUEUE           │ PERCEIVED ADDITION            │
│                         │                               │
│ Name: Bob Martinez      │ "Fills ML senior gap.         │
│ Title: ML Engineer      │  Alice needs a peer who       │
│ Company: Stripe         │  does production ML.           │
│ Interests: MLOps, K8s   │  Adds fintech perspective     │
│ Goals: Find cofounders  │  that room is missing."       │
│ Style: Debater          │                               │
│ Personality: Extrovert  │ FitScore: 0.72                │
│                         │ DiversityBonus: 0.85          │
├─────────────────────────┤ InfluenceValue: 0.70          │
│ YOUR REACTION           │ VibeScore: 0.65               │
│                         │                               │
│ 📷 Capturing in 3...   │ TOTAL: 0.73 → ADMIT           │
│ Expression: "Interested │                               │
│  lean forward, slight   │                               │
│  smile"                 │                               │
│ Vibe Score: 0.65        │                               │
├─────────────────────────┴───────────────────────────────┤
│ [A] Admit    [R] Reject    [Space] Pause    [Tab] Dash  │
└─────────────────────────────────────────────────────────┘
```

### Event Dashboard (`src/ui/screens/event_dashboard.py`)

Layout (from SKILLS.md dashboard mockup):

```
┌─────────────────────────────────────────────────────────┐
│ EVENT DASHBOARD              Tick: 7  Vibe: ENERGETIC   │
├──────────────────┬──────────────────────────────────────┤
│ ROOM (12/20)     │ CONVERSATIONS                        │
│                  │                                      │
│ ● Sarah (0.82)   │ Sarah ↔ Bob: "Production ML at      │
│ ● Bob (0.71)     │   scale" (turn 3/6)                  │
│ ● Alice (0.65)   │ Alice ↔ James ↔ Chen: "RAG vs       │
│ ◐ James (0.45)   │   fine-tuning" (turn 2/10)           │
│ ◐ Maria (0.38)   │ Dave → idle (looking for group)      │
│ ○ Dave (0.22)    │                                      │
│                  │ Topic: "LLMs in Production"           │
│ ● = happy        │ DJ: Maintaining current topic        │
│ ◐ = neutral      │                                      │
│ ○ = at risk      │                                      │
├──────────────────┼──────────────────────────────────────┤
│ METRICS          │ ORCHESTRATOR NOTES                   │
│                  │                                      │
│ Avg Satisfaction:│ "Room is tech-heavy. Consider        │
│   0.58           │  admitting non-technical profiles    │
│ CrowdEnergy:     │  for diversity. Dave at risk of      │
│   0.60           │  leaving — no one shares his         │
│ Exits: 1         │  interest in AI policy."             │
│ Queue: 18        │                                      │
├──────────────────┼──────────────────────────────────────┤
│ STEP INSPECTOR   │ REASONING TRACE (Tick 7)             │
│                  │                                      │
│ Select agent:    │ Agent: Sarah Chen                    │
│ > Sarah Chen     │ 1. PERCEIVE: Saw Bob arrive, noticed │
│   Bob Martinez   │    he does production ML             │
│   Alice Wong     │ 2. EVALUATE: Approach Bob (0.85      │
│                  │    confidence) — goal alignment      │
│                  │ 3. ACT: Started conversation about   │
│                  │    "scaling inference pipelines"     │
│                  │ 4. REFLECT: Satisfaction +0.12,      │
│                  │    energy -0.05, mood: engaged       │
├──────────────────┴──────────────────────────────────────┤
│ [Space] Play/Pause  [Tab] Bouncer  [↑↓] Select Agent   │
└─────────────────────────────────────────────────────────┘
```

### Textual CSS

Create `.tcss` files for both screens. Use Textual's grid layout. Key considerations:
- Responsive to terminal size
- Color-coded satisfaction indicators (green/yellow/red)
- Real-time updates as events flow
- Scrollable conversation and reasoning trace panels

## Demo Script (`scripts/run_demo.py`)

```python
"""
Run the bouncer in mock mode — no camera, simulated agents.
Usage: BOUNCER_MOCK_MODE=1 python scripts/run_demo.py
"""
import asyncio
from src.ui.app import BouncerApp

def main():
    config_path = "data/event_configs/ai_meetup.json"
    app = BouncerApp(config_path=config_path, mock_mode=True)
    app.run()

if __name__ == "__main__":
    main()
```

## Generate Sample Data Script (`scripts/generate_sample_data.py`)

If Session 1 hasn't created the CSV yet, this script generates 30-40 realistic attendee profiles. Uses Claude to generate diverse, realistic profiles for an AI meetup.

## Tests

```
tests/
├── test_bouncer_flow.py      # Full admission flow (mock mode)
├── test_scoring_engine.py    # Admission score computation
├── test_reaction_analyzer.py # Mock mode returns valid result
└── test_ui_smoke.py          # App launches without crashing
```

## Dependencies on Other Sessions

- **Session 1**: All models, Claude client, prompt loader, CSV data, event configs
- **Session 2**: EventBus, EventLoop, QueueManager, scoring modules
- **Session 3**: AgentPool, all agent types (attendee, DJ, orchestrator, monitor)

## Integration Wiring

The main app (`src/ui/app.py`) connects everything:

```
EventConfig → QueueManager (seed attendees)
           → AgentPool (spawn seed agents)
           → EventLoop (tick phases)
           → EventBus (connects everything)
           → BouncerFlow (camera + scoring)
           → UI screens (bouncer + dashboard)
```

Each tick, the EventLoop calls:
1. BouncerFlow.present_attendee() — waits for user
2. AgentPool.run_all_attendees() — concurrent
3. Exit check — AgentPool.despawn_attendee() for exiters
4. AgentPool.run_system_agents() — DJ, Monitor, Orchestrator
5. Scoring update
6. Memory.save_snapshot()
7. UI refresh

## Environment Variables

```bash
ANTHROPIC_API_KEY=sk-...          # Required
BOUNCER_MOCK_MODE=1               # Skip camera, use random vibe scores
BOUNCER_EVENT_CONFIG=data/event_configs/ai_meetup.json  # Event config path
BOUNCER_LOG_LEVEL=INFO            # Logging level
```

## Completion Criteria

1. `BOUNCER_MOCK_MODE=1 python scripts/run_demo.py` launches the TUI
2. Bouncer screen shows attendee profile + perceived addition + recommendation
3. Pressing [A] admits, [R] rejects, person moves from queue
4. Event dashboard shows room occupants with satisfaction indicators
5. Conversations display in real-time
6. Step inspector shows agent reasoning traces
7. Play/pause works — space toggles simulation
8. Camera capture works when mock mode is off (on Mac with ffmpeg)
9. `pytest tests/` passes

"""Bouncer admission screen -- shows profile, perceived addition, scores, reaction.

Layout:
    +-----------------------------------------------+
    | THE BOUNCER           Tick: 7   Room: 12/20   |
    +---------------------+-------------------------+
    | NEXT IN QUEUE        | PERCEIVED ADDITION      |
    | Name: Bob Martinez   | "Fills ML senior gap.   |
    | Title: ML Engineer   |  Alice needs a peer..." |
    | Company: Stripe      |                         |
    | Interests: MLOps,K8s | FitScore: 0.72          |
    | Goals: Find cofounde | DiversityBonus: 0.85    |
    | Style: Debater       | InfluenceValue: 0.70    |
    | Personality: Extrove | VibeScore: 0.65          |
    +---------------------+                         |
    | YOUR REACTION        | TOTAL: 0.73 -> ADMIT    |
    | Capturing in 3...    |                         |
    | Expression: Interest |                         |
    | Vibe Score: 0.65     |                         |
    +---------------------+-------------------------+
    | [A] Admit  [R] Reject  [Space] Pause  [Tab]   |
    +-----------------------------------------------+
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from textual.app import ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Header, Footer, Static, Label, ProgressBar, Rule

from src.models.attendee import AttendeeProfile
from src.models.scoring import AdmissionScore
from src.bouncer.reaction_analyzer import ReactionResult


def _score_bar(value: float, width: int = 10) -> str:
    """Render a score as a text-based bar: [========--] 0.82"""
    filled = int(value * width)
    empty = width - filled
    return f"[{'=' * filled}{'-' * empty}] {value:.2f}"


def _satisfaction_indicator(value: float) -> str:
    """Return a colored indicator character for satisfaction level."""
    if value >= 0.6:
        return "[green]@[/green]"  # happy
    elif value >= 0.35:
        return "[yellow]~[/yellow]"  # neutral
    else:
        return "[red]![/red]"  # at risk


class BouncerScreen(Widget):
    """The bouncer admission screen widget.

    Shows the current attendee's profile, perceived addition to the room,
    scoring breakdown, and the bouncer's reaction analysis. Updated in
    real-time as each phase of the bouncer flow completes.
    """

    DEFAULT_CSS = """
    BouncerScreen {
        layout: vertical;
        height: 100%;
        width: 100%;
    }

    #bouncer-header-bar {
        height: 3;
        background: #1a1a2e;
        color: #e94560;
        text-align: center;
        padding: 1 2;
        text-style: bold;
        width: 100%;
    }

    #bouncer-body {
        layout: horizontal;
        height: 1fr;
        width: 100%;
    }

    #left-column {
        width: 1fr;
        height: 100%;
        padding: 0 1;
    }

    #right-column {
        width: 1fr;
        height: 100%;
        padding: 0 1;
    }

    #profile-box {
        border: round #e94560;
        padding: 1 2;
        height: auto;
        max-height: 60%;
    }

    #reaction-box {
        border: round #f5a623;
        padding: 1 2;
        height: auto;
        margin-top: 1;
    }

    #addition-box {
        border: round #50fa7b;
        padding: 1 2;
        height: auto;
        max-height: 40%;
    }

    #scores-box {
        border: round #8be9fd;
        padding: 1 2;
        margin-top: 1;
        height: auto;
    }

    #total-box {
        border: heavy #e94560;
        padding: 1 2;
        margin-top: 1;
        text-align: center;
        height: auto;
    }

    #bouncer-footer-bar {
        height: 3;
        background: #16213e;
        color: #a1a1aa;
        text-align: center;
        padding: 1 2;
        width: 100%;
    }

    #empty-queue-message {
        text-align: center;
        color: #a1a1aa;
        padding: 4;
        text-style: italic;
        height: 1fr;
        width: 100%;
        content-align: center middle;
    }

    .section-title {
        text-style: bold;
        color: #e94560;
        margin-bottom: 1;
    }

    .field-label {
        color: #a1a1aa;
    }

    .field-value {
        color: #f8f8f2;
    }

    .addition-text {
        color: #50fa7b;
        text-style: italic;
    }

    .score-line {
        height: 1;
    }

    .admit-text {
        color: #50fa7b;
        text-style: bold;
    }

    .reject-text {
        color: #ff5555;
        text-style: bold;
    }

    .queue-info {
        color: #a1a1aa;
        text-style: italic;
    }
    """

    # Reactive properties that trigger UI updates
    tick: reactive[int] = reactive(0)
    room_size: reactive[int] = reactive(0)
    max_capacity: reactive[int] = reactive(20)
    queue_size: reactive[int] = reactive(0)
    is_paused: reactive[bool] = reactive(False)

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._attendee: Optional[AttendeeProfile] = None
        self._score: Optional[AdmissionScore] = None
        self._reaction: Optional[ReactionResult] = None
        self._addition: str = ""
        self._camera_status: str = ""

    def compose(self) -> ComposeResult:
        yield Static("", id="bouncer-header-bar")
        yield Container(
            Vertical(
                Static("", id="profile-box"),
                Static("", id="reaction-box"),
                id="left-column",
            ),
            Vertical(
                Static("", id="addition-box"),
                Static("", id="scores-box"),
                Static("", id="total-box"),
                id="right-column",
            ),
            id="bouncer-body",
        )
        yield Static("", id="bouncer-footer-bar")

    def on_mount(self) -> None:
        """Initialize the screen with empty state."""
        self._refresh_header()
        self._refresh_footer()
        self._show_empty_state()

    def watch_tick(self) -> None:
        self._refresh_header()

    def watch_room_size(self) -> None:
        self._refresh_header()

    def watch_is_paused(self) -> None:
        self._refresh_header()
        self._refresh_footer()

    def watch_queue_size(self) -> None:
        self._refresh_footer()

    def _refresh_header(self) -> None:
        """Update the header bar with current tick and room info."""
        status = "PAUSED" if self.is_paused else "RUNNING"
        header = self.query_one("#bouncer-header-bar", Static)
        header.update(
            f"THE BOUNCER                    "
            f"Tick: {self.tick}  Room: {self.room_size}/{self.max_capacity}  "
            f"[{status}]"
        )

    def _refresh_footer(self) -> None:
        """Update the footer bar with keybindings."""
        footer = self.query_one("#bouncer-footer-bar", Static)
        footer.update(
            f"[A] Admit    [R] Reject    [Space] {'Resume' if self.is_paused else 'Pause'}    "
            f"[Tab] Dashboard    [Q] Quit    |    Queue: {self.queue_size}"
        )

    def _show_empty_state(self) -> None:
        """Show a message when no attendee is being evaluated."""
        profile_box = self.query_one("#profile-box", Static)
        profile_box.update(
            "[bold]NEXT IN QUEUE[/bold]\n\n"
            "[dim italic]No one in queue -- waiting for attendees...[/dim italic]\n\n"
            "[dim]Press [Space] to start the simulation[/dim]"
        )

        reaction_box = self.query_one("#reaction-box", Static)
        reaction_box.update(
            "[bold #f5a623]YOUR REACTION[/bold #f5a623]\n\n"
            "[dim]Waiting for attendee...[/dim]"
        )

        addition_box = self.query_one("#addition-box", Static)
        addition_box.update(
            "[bold #50fa7b]PERCEIVED ADDITION[/bold #50fa7b]\n\n"
            "[dim]Will show what this person adds to the room[/dim]"
        )

        scores_box = self.query_one("#scores-box", Static)
        scores_box.update(
            "[bold #8be9fd]SCORES[/bold #8be9fd]\n\n"
            "[dim]Waiting for scoring...[/dim]"
        )

        total_box = self.query_one("#total-box", Static)
        total_box.update("[dim]No score yet[/dim]")

    def display_attendee(self, attendee: AttendeeProfile) -> None:
        """Display a new attendee's profile on the screen."""
        self._attendee = attendee
        self._score = None
        self._reaction = None
        self._addition = ""

        # Format interests and goals
        interests_str = ", ".join(attendee.interests[:4])
        if len(attendee.interests) > 4:
            interests_str += f" (+{len(attendee.interests) - 4} more)"

        goals_str = "\n".join(f"  - {g}" for g in attendee.goals[:3])

        expertise_str = ", ".join(attendee.expertise_areas[:4])
        if len(attendee.expertise_areas) > 4:
            expertise_str += f" (+{len(attendee.expertise_areas) - 4} more)"

        profile_box = self.query_one("#profile-box", Static)
        profile_box.update(
            f"[bold #e94560]NEXT IN QUEUE[/bold #e94560]\n\n"
            f"[bold]{attendee.name}[/bold]\n"
            f"[#a1a1aa]{attendee.title} @ {attendee.company}[/#a1a1aa]\n\n"
            f"[#a1a1aa]Interests:[/#a1a1aa] {interests_str}\n"
            f"[#a1a1aa]Expertise:[/#a1a1aa] {expertise_str}\n"
            f"[#a1a1aa]Goals:[/#a1a1aa]\n{goals_str}\n"
            f"[#a1a1aa]Style:[/#a1a1aa] {attendee.conversation_style.value}\n"
            f"[#a1a1aa]Personality:[/#a1a1aa] {attendee.personality_type.value}"
        )

        # Reset other panels
        reaction_box = self.query_one("#reaction-box", Static)
        reaction_box.update(
            "[bold #f5a623]YOUR REACTION[/bold #f5a623]\n\n"
            "[#f5a623]Capturing in 3...[/#f5a623]"
        )

        addition_box = self.query_one("#addition-box", Static)
        addition_box.update(
            "[bold #50fa7b]PERCEIVED ADDITION[/bold #50fa7b]\n\n"
            "[dim]Computing what this person adds to the room...[/dim]"
        )

        scores_box = self.query_one("#scores-box", Static)
        scores_box.update(
            "[bold #8be9fd]SCORES[/bold #8be9fd]\n\n"
            "[dim]Computing scores...[/dim]"
        )

        total_box = self.query_one("#total-box", Static)
        total_box.update("[dim]Scoring...[/dim]")

    def display_addition(self, addition_text: str) -> None:
        """Update the perceived addition panel with the narrative."""
        self._addition = addition_text
        addition_box = self.query_one("#addition-box", Static)
        addition_box.update(
            f"[bold #50fa7b]PERCEIVED ADDITION[/bold #50fa7b]\n\n"
            f"[#50fa7b italic]\"{addition_text}\"[/#50fa7b italic]"
        )

    def display_capturing(self) -> None:
        """Show camera capture status."""
        reaction_box = self.query_one("#reaction-box", Static)
        reaction_box.update(
            "[bold #f5a623]YOUR REACTION[/bold #f5a623]\n\n"
            "[#f5a623]Capturing your reaction...[/#f5a623]"
        )

    def display_reaction(self, reaction: ReactionResult) -> None:
        """Update the reaction panel with analysis results."""
        self._reaction = reaction
        reaction_box = self.query_one("#reaction-box", Static)

        confidence_str = f"{reaction.confidence:.0%}" if reaction.confidence > 0 else "N/A"

        reaction_box.update(
            f"[bold #f5a623]YOUR REACTION[/bold #f5a623]\n\n"
            f"[#a1a1aa]Expression:[/#a1a1aa] {reaction.expression}\n"
            f"[#a1a1aa]Vibe Score:[/#a1a1aa] [bold]{reaction.vibe_score:.2f}[/bold]\n"
            f"[#a1a1aa]Confidence:[/#a1a1aa] {confidence_str}"
        )

    def display_score(self, score: AdmissionScore) -> None:
        """Update the scoring panel with all component scores."""
        self._score = score

        scores_box = self.query_one("#scores-box", Static)
        scores_box.update(
            f"[bold #8be9fd]SCORES[/bold #8be9fd]\n\n"
            f"[#a1a1aa]Fit Score:      [/#a1a1aa] {_score_bar(score.fit_score)}\n"
            f"[#a1a1aa]Diversity Bonus:[/#a1a1aa] {_score_bar(score.diversity_bonus)}\n"
            f"[#a1a1aa]Influence Value:[/#a1a1aa] {_score_bar(score.influence_value)}\n"
            f"[#a1a1aa]Vibe Score:     [/#a1a1aa] {_score_bar(score.bouncer_vibe_score)}"
        )

        # Update total
        total_box = self.query_one("#total-box", Static)
        if score.recommendation == "ADMIT":
            rec_style = "bold #50fa7b"
        else:
            rec_style = "bold #ff5555"

        total_box.update(
            f"[bold]ADMISSION SCORE: {score.total:.2f}[/bold]\n\n"
            f"[{rec_style}]>>> {score.recommendation} <<<[/{rec_style}]"
        )

    def clear_attendee(self) -> None:
        """Clear the current attendee display."""
        self._attendee = None
        self._score = None
        self._reaction = None
        self._addition = ""
        self._show_empty_state()

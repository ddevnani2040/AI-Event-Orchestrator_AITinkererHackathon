"""Tests for data models — attendee, event, interaction, scoring."""

import pytest

from src.models.attendee import (
    AttendeeProfile,
    AttendeeState,
    AttendeeStatus,
    ConversationStyle,
    PersonalityType,
)
from src.models.event import EventConfig, EventState, VibeState
from src.models.interaction import (
    ConversationRecord,
    GroupConversation,
    Interaction,
    InteractionType,
)
from src.models.scoring import AdmissionScore, SatisfactionScore, WeightProfile


# --- PersonalityType enum ---


class TestPersonalityType:
    def test_values(self):
        assert PersonalityType.EXTROVERT.value == "extrovert"
        assert PersonalityType.INTROVERT.value == "introvert"
        assert PersonalityType.AMBIVERT.value == "ambivert"

    def test_from_string(self):
        assert PersonalityType("extrovert") == PersonalityType.EXTROVERT
        assert PersonalityType("introvert") == PersonalityType.INTROVERT
        assert PersonalityType("ambivert") == PersonalityType.AMBIVERT

    def test_invalid_raises(self):
        with pytest.raises(ValueError):
            PersonalityType("invalid")


# --- ConversationStyle enum ---


class TestConversationStyle:
    def test_values(self):
        assert ConversationStyle.STORYTELLER.value == "storyteller"
        assert ConversationStyle.QUESTIONER.value == "questioner"
        assert ConversationStyle.DEBATER.value == "debater"
        assert ConversationStyle.LISTENER.value == "listener"

    def test_from_string(self):
        assert ConversationStyle("storyteller") == ConversationStyle.STORYTELLER


# --- AttendeeStatus enum ---


class TestAttendeeStatus:
    def test_values(self):
        assert AttendeeStatus.IN_QUEUE.value == "in_queue"
        assert AttendeeStatus.INSIDE.value == "inside"
        assert AttendeeStatus.EXITED.value == "exited"
        assert AttendeeStatus.REJECTED.value == "rejected"


# --- AttendeeProfile ---


class TestAttendeeProfile:
    def _make_profile(self, **overrides) -> AttendeeProfile:
        defaults = dict(
            id="att_test",
            name="Test User",
            title="Engineer",
            company="TestCo",
            bio="A test attendee.",
            interests=["AI", "ML"],
            goals=["Learn", "Network"],
            personality_type=PersonalityType.AMBIVERT,
            conversation_style=ConversationStyle.QUESTIONER,
            expertise_areas=["Python", "PyTorch"],
            linkedin_url="linkedin.com/in/test",
            github_url="github.com/test",
        )
        defaults.update(overrides)
        return AttendeeProfile(**defaults)

    def test_creation(self):
        p = self._make_profile()
        assert p.id == "att_test"
        assert p.name == "Test User"
        assert p.personality_type == PersonalityType.AMBIVERT

    def test_default_urls(self):
        p = AttendeeProfile(
            id="att_x",
            name="X",
            title="T",
            company="C",
            bio="B",
            interests=[],
            goals=[],
            personality_type=PersonalityType.INTROVERT,
            conversation_style=ConversationStyle.LISTENER,
            expertise_areas=[],
        )
        assert p.linkedin_url == ""
        assert p.github_url == ""

    def test_to_dict_roundtrip(self):
        p = self._make_profile()
        d = p.to_dict()
        assert d["id"] == "att_test"
        assert d["personality_type"] == "ambivert"
        assert d["conversation_style"] == "questioner"
        assert d["interests"] == ["AI", "ML"]

        p2 = AttendeeProfile.from_dict(d)
        assert p2.id == p.id
        assert p2.name == p.name
        assert p2.personality_type == p.personality_type
        assert p2.interests == p.interests


# --- AttendeeState ---


class TestAttendeeState:
    def _make_state(self) -> AttendeeState:
        profile = AttendeeProfile(
            id="att_001",
            name="Sarah Chen",
            title="ML Research Lead",
            company="DeepMind",
            bio="Building foundation models.",
            interests=["LLMs", "AI Safety"],
            goals=["Learn", "Collaborate"],
            personality_type=PersonalityType.EXTROVERT,
            conversation_style=ConversationStyle.STORYTELLER,
            expertise_areas=["NLP", "Transformers"],
        )
        return AttendeeState(profile=profile)

    def test_default_values(self):
        state = self._make_state()
        assert state.status == AttendeeStatus.IN_QUEUE
        assert state.satisfaction == 0.5
        assert state.energy == 1.0
        assert state.mood == "neutral"
        assert state.location == "entrance"
        assert state.people_met == {}
        assert state.conversation_history == []
        assert state.current_conversation_id is None
        assert state.ticks_at_low_satisfaction == 0
        assert state.group_fatigue == 0.0

    def test_modify_state(self):
        state = self._make_state()
        state.status = AttendeeStatus.INSIDE
        state.satisfaction = 0.8
        state.energy = 0.6
        state.people_met["att_002"] = 0.7
        assert state.status == AttendeeStatus.INSIDE
        assert state.people_met["att_002"] == 0.7

    def test_to_dict_roundtrip(self):
        state = self._make_state()
        state.status = AttendeeStatus.INSIDE
        state.satisfaction = 0.75
        state.people_met["att_002"] = 0.6
        state.topics_explored = ["LLMs", "Safety"]
        state.people_to_introduce = [("att_002", "att_003", "shared interests")]

        d = state.to_dict()
        state2 = AttendeeState.from_dict(d)

        assert state2.profile.id == "att_001"
        assert state2.status == AttendeeStatus.INSIDE
        assert state2.satisfaction == 0.75
        assert state2.people_met == {"att_002": 0.6}
        assert state2.topics_explored == ["LLMs", "Safety"]
        assert len(state2.people_to_introduce) == 1
        assert state2.people_to_introduce[0] == ("att_002", "att_003", "shared interests")


# --- WeightProfile ---


class TestWeightProfile:
    def test_validate_valid(self):
        w = WeightProfile(w_topic=0.25, w_interaction=0.35, w_goal=0.25, w_crowd=0.15)
        assert w.validate() is True

    def test_validate_invalid_sum(self):
        w = WeightProfile(w_topic=0.5, w_interaction=0.5, w_goal=0.5, w_crowd=0.5)
        assert w.validate() is False

    def test_validate_negative(self):
        w = WeightProfile(w_topic=-0.1, w_interaction=0.5, w_goal=0.3, w_crowd=0.3)
        assert w.validate() is False

    def test_to_dict(self):
        w = WeightProfile(w_topic=0.25, w_interaction=0.35, w_goal=0.25, w_crowd=0.15)
        d = w.to_dict()
        assert d == {"w_topic": 0.25, "w_interaction": 0.35, "w_goal": 0.25, "w_crowd": 0.15}


# --- SatisfactionScore ---


class TestSatisfactionScore:
    def test_creation(self):
        s = SatisfactionScore(
            agent_id="att_001",
            tick=5,
            raw_score=0.6,
            smoothed_score=0.55,
            components={"topic": 0.7, "interaction": 0.5, "goal": 0.6, "crowd": 0.4},
        )
        assert s.agent_id == "att_001"
        assert s.tick == 5
        assert s.raw_score == 0.6
        assert s.smoothed_score == 0.55

    def test_roundtrip(self):
        s = SatisfactionScore(
            agent_id="att_002",
            tick=10,
            raw_score=0.8,
            smoothed_score=0.7,
            components={"topic": 0.9},
        )
        d = s.to_dict()
        s2 = SatisfactionScore.from_dict(d)
        assert s2.agent_id == s.agent_id
        assert s2.tick == s.tick
        assert s2.raw_score == s.raw_score
        assert s2.components == s.components


# --- AdmissionScore ---


class TestAdmissionScore:
    def test_compute_total(self):
        total = AdmissionScore.compute_total(
            fit_score=0.8,
            diversity_bonus=0.6,
            influence_value=0.7,
            bouncer_vibe_score=0.9,
        )
        # 0.35*0.8 + 0.20*0.6 + 0.20*0.7 + 0.25*0.9 = 0.28 + 0.12 + 0.14 + 0.225 = 0.765
        assert abs(total - 0.765) < 0.001

    def test_roundtrip(self):
        a = AdmissionScore(
            attendee_id="att_005",
            fit_score=0.8,
            diversity_bonus=0.6,
            influence_value=0.7,
            bouncer_vibe_score=0.9,
            total=0.765,
            recommendation="ADMIT",
        )
        d = a.to_dict()
        a2 = AdmissionScore.from_dict(d)
        assert a2.attendee_id == "att_005"
        assert a2.recommendation == "ADMIT"
        assert abs(a2.total - 0.765) < 0.001


# --- EventConfig ---


class TestEventConfig:
    def test_from_dict(self):
        data = {
            "event_type": "test_event",
            "ideal_room_size": 15,
            "max_capacity": 25,
            "seed_attendees": ["att_001"],
            "min_meaningful_size": 3,
            "base_weights": {
                "w_topic": 0.20,
                "w_interaction": 0.35,
                "w_goal": 0.30,
                "w_crowd": 0.15,
            },
            "influence_ranks": {"engineer": 0.7},
            "topic_categories": ["Tech", "Science"],
            "exit_threshold_sustained": 0.2,
            "exit_threshold_immediate": 0.1,
            "exit_patience_ticks": 5,
        }
        config = EventConfig.from_dict(data)
        assert config.event_type == "test_event"
        assert config.ideal_room_size == 15
        assert config.max_capacity == 25
        assert config.base_weights.w_topic == 0.20
        assert config.influence_ranks["engineer"] == 0.7
        assert len(config.topic_categories) == 2
        assert config.seed_attendees == ["att_001"]

    def test_to_dict_roundtrip(self):
        data = {
            "event_type": "roundtrip",
            "ideal_room_size": 10,
            "max_capacity": 20,
            "seed_attendees": [],
            "min_meaningful_size": 5,
            "base_weights": {
                "w_topic": 0.25,
                "w_interaction": 0.35,
                "w_goal": 0.25,
                "w_crowd": 0.15,
            },
            "influence_ranks": {},
            "topic_categories": [],
            "exit_threshold_sustained": 0.2,
            "exit_threshold_immediate": 0.1,
            "exit_patience_ticks": 5,
        }
        config = EventConfig.from_dict(data)
        d = config.to_dict()
        config2 = EventConfig.from_dict(d)
        assert config2.event_type == config.event_type
        assert config2.ideal_room_size == config.ideal_room_size


# --- EventState ---


class TestEventState:
    def _make_config(self) -> EventConfig:
        return EventConfig.from_dict(
            {
                "event_type": "test",
                "ideal_room_size": 20,
                "max_capacity": 30,
                "seed_attendees": [],
                "min_meaningful_size": 5,
                "base_weights": {
                    "w_topic": 0.25,
                    "w_interaction": 0.35,
                    "w_goal": 0.25,
                    "w_crowd": 0.15,
                },
                "influence_ranks": {},
                "topic_categories": [],
                "exit_threshold_sustained": 0.2,
                "exit_threshold_immediate": 0.1,
                "exit_patience_ticks": 5,
            }
        )

    def test_crowd_energy(self):
        config = self._make_config()
        state = EventState(config=config)
        state.room_size = 10
        energy = state.compute_crowd_energy()
        assert energy == 0.5  # 10 / 20

    def test_crowd_energy_capped(self):
        config = self._make_config()
        state = EventState(config=config)
        state.room_size = 30
        energy = state.compute_crowd_energy()
        assert energy == 1.0

    def test_vibe_states(self):
        assert VibeState.COLD.value == "cold"
        assert VibeState.BUZZING.value == "buzzing"
        assert VibeState.DEAD.value == "dead"

    def test_roundtrip(self):
        config = self._make_config()
        state = EventState(config=config)
        state.current_tick = 42
        state.room_size = 15
        state.vibe = VibeState.BUZZING
        state.overall_satisfaction = 0.72

        d = state.to_dict()
        state2 = EventState.from_dict(d)
        assert state2.current_tick == 42
        assert state2.room_size == 15
        assert state2.vibe == VibeState.BUZZING
        assert state2.overall_satisfaction == 0.72


# --- Interaction ---


class TestInteraction:
    def test_creation(self):
        i = Interaction(
            interaction_id="int_001",
            tick=3,
            interaction_type=InteractionType.APPROACH,
            initiator_id="att_001",
            target_ids=["att_002"],
            topic="LLMs",
        )
        assert i.interaction_type == InteractionType.APPROACH
        assert i.target_ids == ["att_002"]

    def test_roundtrip(self):
        i = Interaction(
            interaction_id="int_002",
            tick=5,
            interaction_type=InteractionType.CONVERSATION,
            initiator_id="att_003",
            target_ids=["att_004"],
            topic="Safety",
            quality=0.8,
        )
        d = i.to_dict()
        i2 = Interaction.from_dict(d)
        assert i2.interaction_id == "int_002"
        assert i2.interaction_type == InteractionType.CONVERSATION
        assert i2.quality == 0.8


# --- ConversationRecord ---


class TestConversationRecord:
    def test_is_active(self):
        c = ConversationRecord(
            conversation_id="conv_001",
            tick_started=5,
            participant_ids=["att_001", "att_002"],
            topic="AI",
        )
        assert c.is_active is True
        assert c.duration == 0

        c.tick_ended = 10
        assert c.is_active is False
        assert c.duration == 5

    def test_add_message(self):
        c = ConversationRecord(
            conversation_id="conv_002",
            tick_started=1,
            participant_ids=["att_001", "att_002"],
        )
        c.add_message("att_001", "Hello!", addressing="group")
        assert len(c.messages) == 1
        assert c.messages[0]["speaker_id"] == "att_001"
        assert c.messages[0]["content"] == "Hello!"


# --- GroupConversation ---


class TestGroupConversation:
    def test_add_participant(self):
        g = GroupConversation(
            conversation_id="grp_001",
            tick_started=1,
            participant_ids=["att_001", "att_002"],
        )
        assert g.size == 2
        assert g.is_full is False

        assert g.add_participant("att_003") is True
        assert g.size == 3

        # Duplicate
        assert g.add_participant("att_003") is False

    def test_max_capacity(self):
        g = GroupConversation(
            conversation_id="grp_002",
            tick_started=1,
            participant_ids=["a", "b", "c", "d", "e"],
            max_participants=5,
        )
        assert g.is_full is True
        assert g.add_participant("f") is False

    def test_remove_participant(self):
        g = GroupConversation(
            conversation_id="grp_003",
            tick_started=1,
            participant_ids=["att_001", "att_002", "att_003"],
        )
        g.remove_participant("att_002")
        assert g.size == 2
        assert "att_002" not in g.participant_ids

    def test_record_pass(self):
        g = GroupConversation(
            conversation_id="grp_004",
            tick_started=1,
            participant_ids=["att_001"],
        )
        g.record_pass("att_001")
        g.record_pass("att_001")
        assert g.passes_this_round["att_001"] == 2

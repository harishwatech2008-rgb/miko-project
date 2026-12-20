"""Mood tracking, personality traits, and conversational intent responses for Miko."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.memory.store import MemoryStore


@dataclass(slots=True)
class MoodState:
    """Normalized [0.0..1.0] emotional state dimensions for Miko."""

    affection: float = 0.62
    energy: float = 0.78
    playfulness: float = 0.70
    curiosity: float = 0.65
    annoyance: float = 0.0

    def clamp_all(self) -> None:
        self.affection = max(0.0, min(1.0, self.affection))
        self.energy = max(0.0, min(1.0, self.energy))
        self.playfulness = max(0.0, min(1.0, self.playfulness))
        self.curiosity = max(0.0, min(1.0, self.curiosity))
        self.annoyance = max(0.0, min(1.0, self.annoyance))

    def summary_label(self) -> str:
        """Return a concise human-readable mood label for UI display."""
        if self.annoyance >= 0.45:
            return "Feisty"
        if self.energy <= 0.25:
            return "Sleepy"
        if self.affection >= 0.82:
            return "Affectionate"
        if self.playfulness >= 0.78:
            return "Playful"
        if self.curiosity >= 0.75:
            return "Curious"
        return "Cheerful"


@dataclass(slots=True)
class MoodReaction:
    """Output produced when Miko reacts to a user action or message."""

    expression: str
    line: str
    mood_label: str
    duration_sec: float = 2.6
    action_hint: str | None = None  # None | "hop" | "sleep" | "pet_fx" | "tap_fx"


class MoodEngine:
    """Drives Miko's playful, curious, affectionate, and slightly naughty personality."""

    _PET_LINES: tuple[str, ...] = (
        "Purrrr~ right behind my ears, please!",
        "Hehe~ okay, that's actually really nice.",
        "Mrrp~ headpats accepted!",
        "Don't stop now, I was just getting comfy.",
    )

    _TAP_LINES: tuple[str, ...] = (
        "Nya~ need something?",
        "Hey! That tickles!",
        "What are we working on?",
        "Want me to check something or just saying hi?",
    )

    _POKE_LINES: tuple[str, ...] = (
        "Hey! My fur is not a stress ball!",
        "Stop poking or I'm sitting on your keyboard~",
        "Excuse me?! One more poke and I'm walking away!",
    )

    _TREAT_LINES: tuple[str, ...] = (
        "Tuna snack?! Best day ever!",
        "Nyaa!! Gimme gimme!!",
        "Ooh, snacks! Thank you!",
    )

    _WAKE_LINES: tuple[str, ...] = (
        "Mnyaa?! I wasn't sleeping, I was... resting my eyes!",
        "Five more minutes... oh, hey!",
        "Eep! You startled my whiskers!",
    )

    _IDLE_THOUGHTS: tuple[tuple[str, str], ...] = (
        ("curious", "Whatcha looking at over there?"),
        ("happy_wink", "Just patrolling the desktop~"),
        ("curious", "Do computers dream of electric mice?"),
        ("joyful", "My bell goes jingle-jingle when I walk!"),
    )

    def __init__(
        self,
        state: MoodState | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.state = state or MoodState()
        self.state.clamp_all()
        self._rng = rng or random.Random()

    def tick(self, dt: float, is_sleeping: bool = False, is_wandering: bool = False) -> None:
        """Update slow passive emotional drift (energy recovery, annoyance cooldown)."""
        dt = max(0.0, min(dt, 1.0))
        self.state.annoyance = max(0.0, self.state.annoyance - dt * 0.08)

        if is_sleeping:
            self.state.energy += dt * 0.025
        elif is_wandering:
            self.state.energy -= dt * 0.006
        else:
            # Gentle drift toward comfortable resting baseline
            self.state.energy += (0.72 - self.state.energy) * dt * 0.005

        self.state.playfulness += (0.68 - self.state.playfulness) * dt * 0.004
        self.state.curiosity += (0.65 - self.state.curiosity) * dt * 0.004
        self.state.clamp_all()

    def preferred_idle_expression(self) -> str:
        """Pick Miko's resting facial expression based on current mood."""
        if self.state.annoyance >= 0.45:
            return "angry"
        if self.state.energy <= 0.22:
            return "sleepy"
        if self.state.affection >= 0.85 and self.state.playfulness >= 0.72:
            return "happy_wink"
        return "neutral"

    def random_idle_thought(self) -> MoodReaction:
        """Generate an occasional cute idle remark."""
        expr, line = self._rng.choice(self._IDLE_THOUGHTS)
        self.state.curiosity += 0.02
        self.state.clamp_all()
        return MoodReaction(
            expression=expr,
            line=line,
            mood_label=self.state.summary_label(),
            duration_sec=2.4,
        )

    def record_event(self, event: str) -> MoodReaction:
        """Apply a user/pet event to MoodState and return a reactive expression + line."""
        if event == "pet":
            self.state.affection += 0.08
            self.state.annoyance = max(0.0, self.state.annoyance - 0.35)
            self.state.playfulness += 0.04
            self.state.clamp_all()
            expr = "blushing" if self.state.affection >= 0.72 else "joyful"
            return MoodReaction(
                expression=expr,
                line=self._rng.choice(self._PET_LINES),
                mood_label=self.state.summary_label(),
                duration_sec=2.5,
                action_hint="pet_fx",
            )

        if event == "rapid_poke":
            self.state.annoyance += 0.34
            self.state.playfulness += 0.05
            self.state.affection -= 0.02
            self.state.clamp_all()
            return MoodReaction(
                expression="angry",
                line=self._rng.choice(self._POKE_LINES),
                mood_label=self.state.summary_label(),
                duration_sec=2.4,
                action_hint="tap_fx",
            )

        if event == "tap":
            self.state.playfulness += 0.05
            self.state.curiosity += 0.03
            self.state.clamp_all()
            expr = self._rng.choice(["happy_wink", "joyful", "curious"])
            return MoodReaction(
                expression=expr,
                line=self._rng.choice(self._TAP_LINES),
                mood_label=self.state.summary_label(),
                duration_sec=2.2,
                action_hint="tap_fx",
            )

        if event == "treat":
            self.state.affection += 0.10
            self.state.energy += 0.14
            self.state.playfulness += 0.10
            self.state.annoyance = 0.0
            self.state.clamp_all()
            return MoodReaction(
                expression="excited",
                line=self._rng.choice(self._TREAT_LINES),
                mood_label=self.state.summary_label(),
                duration_sec=2.8,
                action_hint="pet_fx",
            )

        if event == "wake":
            self.state.energy = max(self.state.energy, 0.55)
            self.state.curiosity += 0.05
            self.state.clamp_all()
            return MoodReaction(
                expression="surprised",
                line=self._rng.choice(self._WAKE_LINES),
                mood_label=self.state.summary_label(),
                duration_sec=2.0,
            )

        self.state.clamp_all()
        return MoodReaction(
            expression="neutral",
            line="Nya~",
            mood_label=self.state.summary_label(),
            duration_sec=1.8,
        )

    def respond_to_message(
        self,
        text: str,
        memory: MemoryStore | None = None,
    ) -> MoodReaction:
        """Generate an in-character local response for quick chat / offline fallback."""
        cleaned = text.strip()
        lower = cleaned.lower()

        if not cleaned:
            return MoodReaction(
                expression="curious",
                line="Hmm? Did you want to tell me something?",
                mood_label=self.state.summary_label(),
                duration_sec=2.2,
            )

        if memory is not None:
            # Recall user name or remembered facts when asked directly
            if any(
                phrase in lower
                for phrase in ("what is my name", "what's my name", "who am i", "remember my name")
            ):
                name_entry = memory.get_fact("user_name")
                if name_entry is not None:
                    return MoodReaction(
                        expression="happy_wink",
                        line=f"Of course I remember! {name_entry.fact_text}",
                        mood_label=self.state.summary_label(),
                        duration_sec=3.0,
                        action_hint="tap_fx",
                    )
                return MoodReaction(
                    expression="curious",
                    line="You haven't told me your name yet! Say 'my name is ...' so I remember~",
                    mood_label=self.state.summary_label(),
                    duration_sec=3.0,
                )

            if any(
                phrase in lower
                for phrase in ("what do you remember", "do you remember", "my memories")
            ):
                facts = memory.search_relevant_facts(cleaned, limit=3)
                if facts:
                    summary = "; ".join(f.fact_text for f in facts)
                    return MoodReaction(
                        expression="joyful",
                        line=f"I remember: {summary}",
                        mood_label=self.state.summary_label(),
                        duration_sec=3.5,
                    )
                return MoodReaction(
                    expression="curious",
                    line="My memory notebook is fresh! Tell me what you like or say 'remember that ...'~",
                    mood_label=self.state.summary_label(),
                    duration_sec=3.0,
                )

            if any(
                phrase in lower
                for phrase in ("remember that", "remember ", "don't forget", "my name is", "call me ", "my favorite", "my favourite")
            ):
                from src.memory.extractor import extract_user_facts

                extracted = extract_user_facts(cleaned)
                if extracted:
                    for item in extracted:
                        memory.remember_fact(
                            item.key,
                            item.fact_text,
                            category=item.category,
                            importance=item.importance,
                        )
                    self.state.affection += 0.04
                    self.state.curiosity += 0.04
                    self.state.clamp_all()
                    return MoodReaction(
                        expression="happy_wink",
                        line=f"Got it! Saved in my kitty memory: {extracted[0].fact_text}",
                        mood_label=self.state.summary_label(),
                        duration_sec=3.0,
                        action_hint="pet_fx",
                    )

        # Positive greeting
        if any(w in lower for w in ("hello", "hi ", "hey", "morning", "evening", "miko")):
            if lower in ("hi", "hey", "hello", "miko") or any(
                w in lower for w in ("hello", "hi ", "hey", "morning", "evening")
            ):
                self.state.affection += 0.04
                self.state.playfulness += 0.04
                self.state.clamp_all()
                return MoodReaction(
                    expression="happy_wink",
                    line="Hiii! Ready for mischief or getting stuff done?",
                    mood_label=self.state.summary_label(),
                    duration_sec=2.5,
                    action_hint="tap_fx",
                )

        # Compliments / affection
        if any(w in lower for w in ("cute", "adorable", "love", "good girl", "good kitty", "smart")):
            self.state.affection += 0.09
            self.state.annoyance = max(0.0, self.state.annoyance - 0.3)
            self.state.clamp_all()
            return MoodReaction(
                expression="blushing",
                line="W-what?! Saying stuff like that makes my tail wag!",
                mood_label=self.state.summary_label(),
                duration_sec=2.8,
                action_hint="pet_fx",
            )

        # Mood / status check
        if any(w in lower for w in ("how are you", "mood", "feeling", "status", "energy")):
            aff = int(round(self.state.affection * 100))
            eng = int(round(self.state.energy * 100))
            ply = int(round(self.state.playfulness * 100))
            return MoodReaction(
                expression="curious",
                line=f"Feeling {self.state.summary_label().lower()}! (Affection {aff}%, Energy {eng}%, Play {ply}%)",
                mood_label=self.state.summary_label(),
                duration_sec=3.0,
            )

        # Treats / snacks
        if any(w in lower for w in ("treat", "fish", "tuna", "snack", "food", "hungry")):
            return self.record_event("treat")

        # Play / hop request
        if any(w in lower for w in ("play", "hop", "jump", "dance", "zoom")):
            self.state.playfulness += 0.08
            self.state.clamp_all()
            return MoodReaction(
                expression="joyful",
                line="Yay!! Watch me hop!",
                mood_label=self.state.summary_label(),
                duration_sec=2.4,
                action_hint="hop",
            )

        # Sleep / nap request
        if any(w in lower for w in ("sleep", "nap", "bedtime", "goodnight", "rest")):
            self.state.energy += 0.05
            self.state.clamp_all()
            return MoodReaction(
                expression="sleepy",
                line="Mmm... okay, curling up for a catnap~ Zzz...",
                mood_label="Sleepy",
                duration_sec=2.4,
                action_hint="sleep",
            )

        # Naughty / tease
        if any(w in lower for w in ("naughty", "bad", "stop", "no", "brat")):
            self.state.annoyance += 0.15
            self.state.playfulness += 0.06
            self.state.clamp_all()
            return MoodReaction(
                expression="angry",
                line="Hehe~ I'm only a *little* naughty! You still like me though~",
                mood_label=self.state.summary_label(),
                duration_sec=2.6,
            )

        # Comfort / sad user
        if any(w in lower for w in ("sad", "tired", "stressed", "hard day", "lonely")):
            self.state.affection += 0.06
            self.state.clamp_all()
            return MoodReaction(
                expression="begging",
                line="Aw... come here, you get extra Miko purrs today. You've got this!",
                mood_label=self.state.summary_label(),
                duration_sec=3.2,
                action_hint="pet_fx",
            )

        # Curious question or general remark
        self.state.curiosity += 0.05
        self.state.affection += 0.02
        self.state.clamp_all()
        if "?" in cleaned:
            return MoodReaction(
                expression="curious",
                line="Ooh, good question! Soon I'll have my full local AI brain in Phase 7 to answer even deeper~",
                mood_label=self.state.summary_label(),
                duration_sec=3.0,
            )

        replies = (
            ("happy_wink", f"Nya~ '{cleaned[:28]}'... noted in my kitty brain!"),
            ("joyful", "Hehe, I'm listening! Tell me more~"),
            ("curious", "Ooh! That sounds interesting—keep going!"),
        )
        expr, line = self._rng.choice(replies)
        return MoodReaction(
            expression=expr,
            line=line,
            mood_label=self.state.summary_label(),
            duration_sec=2.6,
        )

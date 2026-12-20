"""Autonomous desktop behavior state machine and floating particle effects."""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field
from enum import Enum


class PetActivity(str, Enum):
    """High-level behavioral state for Miko on the desktop."""

    IDLE = "idle"
    WANDERING = "wandering"
    RUNNING = "running"
    SNEAKING = "sneaking"
    CRAWLING = "crawling"
    JUMPING = "jumping"
    STRETCHING = "stretching"
    GROOMING = "grooming"
    PLAYING = "playing"
    ROLLING = "rolling"
    CATCHING_TAIL = "catching_tail"
    PAWING = "pawing"
    PEEKING = "peeking"
    SITTING_ON_WINDOW = "sitting_on_window"
    SLEEPING = "sleeping"


class AutonomyLevel(str, Enum):
    """Configurable autonomy modes for Miko."""

    QUIET = "quiet"
    NORMAL = "normal"
    PLAYFUL = "playful"
    MISCHIEVOUS = "mischievous"
    AUTONOMOUS = "autonomous"


@dataclass(slots=True)
class FloatingParticle:
    """Lightweight procedural particle rendered around Miko (hearts, Zzz, sparks, notes)."""

    kind: str  # "heart" | "zzz" | "spark" | "note" | "question"
    x: float
    y: float
    vx: float
    vy: float
    age: float = 0.0
    lifetime: float = 1.6
    size: float = 14.0

    @property
    def alive(self) -> bool:
        return self.age < self.lifetime

    @property
    def alpha(self) -> float:
        progress = min(1.0, max(0.0, self.age / max(0.01, self.lifetime)))
        if progress < 0.2:
            return progress / 0.2
        return max(0.0, 1.0 - (progress - 0.2) / 0.8)


@dataclass(slots=True)
class BehaviorFrame:
    """Per-frame behavioral outputs consumed by the window and animator."""

    activity: PetActivity
    move_dx: float = 0.0
    move_dy: float = 0.0
    hop_lift_px: float = 0.0
    hop_squash: float = 0.0
    lean_deg: float = 0.0
    facing_dir: int = 1  # +1 right, -1 left
    forced_expression: str | None = None
    particles: list[FloatingParticle] = field(default_factory=list)


class DesktopBehaviorController:
    """Coordinates desktop movement, cat behaviors, cursor play, sleep, and particles."""

    def __init__(
        self,
        wander_enabled: bool = True,
        sleep_after_seconds: float = 60.0,
        autonomy_level: str = "normal",
        rng: random.Random | None = None,
    ) -> None:
        self._rng = rng or random.Random()
        self.wander_enabled = wander_enabled
        self.sleep_after_seconds = max(0.0, float(sleep_after_seconds))
        self.autonomy_level = self._parse_autonomy(autonomy_level)
        self.suppress_interruptions = False

        self._activity = PetActivity.IDLE
        self._idle_since_interaction = 0.0
        self._next_wander_in = self._rng.uniform(4.5, 9.5)
        self._next_cat_action_in = self._rng.uniform(6.0, 12.0)
        self._action_remaining = 0.0
        self._sleep_zzz_cooldown = 0.0
        self._sleep_pose_timer = 14.0
        self._sleep_pose_flip = 1

        # Active locomotion state
        self._wander_dir = 1  # +1 right, -1 left
        self._wander_hops_remaining = 0
        self._hop_elapsed = 0.0
        self._hop_duration = 0.46
        self._hop_speed_px_per_sec = 95.0
        self._fractional_x = 0.0
        self._fractional_y = 0.0

        # Jump / target position state
        self._target_x: int | None = None
        self._target_y: int | None = None
        self._recent_actions: deque[PetActivity] = deque(maxlen=3)

        self._particles: list[FloatingParticle] = []

    @staticmethod
    def _parse_autonomy(level: str) -> AutonomyLevel:
        try:
            return AutonomyLevel(level.lower().strip())
        except ValueError:
            return AutonomyLevel.NORMAL

    def set_autonomy_level(self, level: str) -> None:
        self.autonomy_level = self._parse_autonomy(level)

    @property
    def activity(self) -> PetActivity:
        """Current behavioral state."""
        return self._activity

    def set_wander_enabled(self, enabled: bool) -> None:
        """Enable or disable autonomous desktop wandering."""
        self.wander_enabled = enabled
        if not enabled and self._activity in (
            PetActivity.WANDERING,
            PetActivity.RUNNING,
            PetActivity.SNEAKING,
        ):
            self._activity = PetActivity.IDLE
            self._wander_hops_remaining = 0
            self._next_wander_in = self._rng.uniform(10.0, 18.0)

    def force_sleep(self) -> None:
        """Immediately put Miko into the sleeping state."""
        self._activity = PetActivity.SLEEPING
        self._wander_hops_remaining = 0
        self._action_remaining = 0.0
        self._sleep_zzz_cooldown = 0.1

    def wake_up(self) -> None:
        """Wake Miko from sleep back into idle state."""
        self._idle_since_interaction = 0.0
        if self._activity == PetActivity.SLEEPING:
            self._activity = PetActivity.IDLE
            self._next_wander_in = self._rng.uniform(10.0, 18.0)

    def start_wander_now(self, cur_x: int, min_x: int, max_x: int) -> None:
        """Trigger a playful wandering burst immediately if space allows."""
        if max_x - min_x < 40:
            return
        self._idle_since_interaction = 0.0
        self._begin_wander(cur_x, min_x, max_x)

    def trigger_cat_behavior(self, activity: PetActivity, duration_sec: float = 2.6) -> None:
        """Explicitly trigger a cat behavior (stretching, grooming, playing, sneaking, peeking)."""
        self._idle_since_interaction = 0.0
        self._activity = activity
        self._action_remaining = max(0.8, duration_sec)
        if activity == PetActivity.GROOMING:
            self._spawn_particles("note", count=1)
        elif activity == PetActivity.PLAYING:
            self._spawn_particles("spark", count=2)

    def jump_to(self, target_x: int, target_y: int) -> None:
        """Start a smooth jump arc toward a target screen coordinate."""
        self._idle_since_interaction = 0.0
        self._target_x = target_x
        self._target_y = target_y
        self._activity = PetActivity.JUMPING
        self._action_remaining = 0.75

    def on_user_interaction(self, kind: str) -> None:
        """Reset inactivity timer, wake if sleeping, and emit matching reaction particles."""
        was_sleeping = self._activity == PetActivity.SLEEPING
        self._idle_since_interaction = 0.0

        if kind in ("drag_start", "tap", "pet", "menu"):
            if was_sleeping or self._activity in (
                PetActivity.WANDERING,
                PetActivity.RUNNING,
                PetActivity.SNEAKING,
                PetActivity.GROOMING,
                PetActivity.STRETCHING,
                PetActivity.PLAYING,
            ):
                self._activity = PetActivity.IDLE
                self._wander_hops_remaining = 0
                self._action_remaining = 0.0
            self._next_wander_in = self._rng.uniform(14.0, 24.0)

        if kind == "pet":
            self._spawn_particles("heart", count=3)
        elif kind == "tap":
            self._spawn_particles("spark", count=2)

    def emit_particles(self, kind: str, count: int = 1) -> None:
        """Public helper to spawn floating mood particles around Miko."""
        self._spawn_particles(kind, count=count)

    def _spawn_particles(self, kind: str, count: int = 1) -> None:
        for idx in range(count):
            if kind == "heart":
                side_x = (
                    self._rng.uniform(0.14, 0.28)
                    if idx % 2 == 0
                    else self._rng.uniform(0.72, 0.86)
                )
                self._particles.append(
                    FloatingParticle(
                        kind="heart",
                        x=side_x,
                        y=self._rng.uniform(0.18, 0.30),
                        vx=self._rng.uniform(-0.025, 0.025),
                        vy=self._rng.uniform(-0.08, -0.05),
                        lifetime=self._rng.uniform(1.3, 1.8),
                        size=self._rng.uniform(14.0, 18.0),
                    )
                )
            elif kind in ("spark", "note", "question", "surprise"):
                self._particles.append(
                    FloatingParticle(
                        kind=kind,
                        x=self._rng.uniform(0.18, 0.82),
                        y=self._rng.uniform(0.16, 0.32),
                        vx=self._rng.uniform(-0.04, 0.04),
                        vy=self._rng.uniform(-0.08, -0.05),
                        lifetime=self._rng.uniform(0.95, 1.4),
                        size=self._rng.uniform(12.0, 16.0),
                    )
                )
            elif kind == "dust":
                self._particles.append(
                    FloatingParticle(
                        kind="dust",
                        x=self._rng.uniform(0.32, 0.68),
                        y=self._rng.uniform(0.88, 0.94),
                        vx=self._rng.uniform(-0.08, 0.08),
                        vy=self._rng.uniform(-0.05, -0.02),
                        lifetime=self._rng.uniform(0.45, 0.70),
                        size=self._rng.uniform(12.0, 16.0),
                    )
                )
            elif kind == "zzz":
                self._particles.append(
                    FloatingParticle(
                        kind="zzz",
                        x=self._rng.uniform(0.74, 0.82),
                        y=self._rng.uniform(0.24, 0.30),
                        vx=self._rng.uniform(0.02, 0.04),
                        vy=self._rng.uniform(-0.06, -0.045),
                        lifetime=2.0,
                        size=self._rng.uniform(14.0, 17.0),
                    )
                )

    def _begin_wander(
        self, cur_x: int, min_x: int, max_x: int, *, mode: PetActivity = PetActivity.WANDERING
    ) -> None:
        span = max(1, max_x - min_x)
        if cur_x <= min_x + span * 0.18:
            self._wander_dir = 1
        elif cur_x >= max_x - span * 0.18:
            self._wander_dir = -1
        else:
            self._wander_dir = self._rng.choice([-1, 1])

        self._activity = mode
        if mode == PetActivity.RUNNING:
            self._wander_hops_remaining = self._rng.randint(3, 5)
            self._hop_duration = 0.32
            self._hop_speed_px_per_sec = 175.0
        elif mode in (PetActivity.SNEAKING, PetActivity.CRAWLING):
            self._wander_hops_remaining = self._rng.randint(2, 3)
            self._hop_duration = 0.62
            self._hop_speed_px_per_sec = 48.0
        else:
            self._wander_hops_remaining = self._rng.randint(2, 4)
            self._hop_duration = 0.46
            self._hop_speed_px_per_sec = 95.0
        self._hop_elapsed = 0.0
        self._fractional_x = 0.0
        self._spawn_particles("dust", count=1)

    def _choose_next_cat_action(self, cur_x: int, min_x: int, max_x: int) -> None:
        if self.autonomy_level == AutonomyLevel.QUIET or self.suppress_interruptions:
            self._next_cat_action_in = self._rng.uniform(18.0, 30.0)
            return

        choices: list[PetActivity] = [
            PetActivity.GROOMING,
            PetActivity.STRETCHING,
            PetActivity.PLAYING,
            PetActivity.ROLLING,
            PetActivity.PAWING,
        ]
        if self.autonomy_level in (
            AutonomyLevel.PLAYFUL,
            AutonomyLevel.MISCHIEVOUS,
            AutonomyLevel.AUTONOMOUS,
        ):
            choices.extend([
                PetActivity.SNEAKING,
                PetActivity.CRAWLING,
                PetActivity.PEEKING,
                PetActivity.CATCHING_TAIL,
            ])

        filtered = [c for c in choices if c not in self._recent_actions] or choices
        pick = self._rng.choice(filtered)
        self._recent_actions.append(pick)

        if pick in (PetActivity.SNEAKING, PetActivity.CRAWLING, PetActivity.RUNNING) and self.wander_enabled and max_x - min_x >= 40:
            self._begin_wander(cur_x, min_x, max_x, mode=pick)
        elif pick == PetActivity.GROOMING:
            self.trigger_cat_behavior(PetActivity.GROOMING, duration_sec=self._rng.uniform(2.4, 3.6))
        elif pick == PetActivity.STRETCHING:
            self.trigger_cat_behavior(PetActivity.STRETCHING, duration_sec=self._rng.uniform(1.8, 2.5))
        elif pick == PetActivity.PLAYING:
            self.trigger_cat_behavior(PetActivity.PLAYING, duration_sec=self._rng.uniform(2.2, 3.2))
        elif pick == PetActivity.ROLLING:
            self.trigger_cat_behavior(PetActivity.ROLLING, duration_sec=self._rng.uniform(2.0, 2.8))
        elif pick == PetActivity.CATCHING_TAIL:
            self.trigger_cat_behavior(PetActivity.CATCHING_TAIL, duration_sec=self._rng.uniform(2.2, 3.0))
        elif pick == PetActivity.PAWING:
            self.trigger_cat_behavior(PetActivity.PAWING, duration_sec=self._rng.uniform(1.8, 2.6))
        elif pick == PetActivity.PEEKING:
            self.trigger_cat_behavior(PetActivity.PEEKING, duration_sec=self._rng.uniform(2.0, 3.0))

        self._next_cat_action_in = self._rng.uniform(10.0, 22.0)

    def step(
        self,
        dt: float,
        cur_x: int,
        min_x: int,
        max_x: int,
        is_dragging: bool = False,
        cur_y: int = 0,
        cursor_pos: tuple[int, int] | None = None,
    ) -> BehaviorFrame:
        """Advance behavior timers, movement, cat behaviors, sleep, and particles."""
        dt = max(0.0, min(dt, 0.1))

        for particle in self._particles:
            particle.age += dt
            particle.x += particle.vx * dt
            particle.y += particle.vy * dt
        self._particles = [p for p in self._particles if p.alive]

        if is_dragging:
            self._idle_since_interaction = 0.0
            return BehaviorFrame(
                activity=self._activity,
                particles=list(self._particles),
            )

        if self._activity != PetActivity.SLEEPING:
            self._idle_since_interaction += dt
            if (
                self.sleep_after_seconds > 0.0
                and self._idle_since_interaction >= self.sleep_after_seconds
            ):
                self._activity = PetActivity.SLEEPING
                self._wander_hops_remaining = 0
                self._action_remaining = 0.0
                self._sleep_zzz_cooldown = 0.2

        if self._activity == PetActivity.SLEEPING:
            self._sleep_zzz_cooldown -= dt
            self._sleep_pose_timer -= dt
            if self._sleep_pose_timer <= 0.0:
                self._sleep_pose_flip *= -1
                self._sleep_pose_timer = self._rng.uniform(12.0, 22.0)
            if self._sleep_zzz_cooldown <= 0.0:
                self._spawn_particles("zzz", count=1)
                self._sleep_zzz_cooldown = 1.45
            return BehaviorFrame(
                activity=PetActivity.SLEEPING,
                lean_deg=1.8 * self._sleep_pose_flip,
                forced_expression="sleepy",
                particles=list(self._particles),
            )

        if self._activity == PetActivity.JUMPING and self._target_x is not None and self._target_y is not None:
            self._action_remaining = max(0.0, self._action_remaining - dt)
            t_rem = max(dt, self._action_remaining + dt)
            dx = (self._target_x - cur_x) * min(1.0, dt / t_rem * 1.8)
            dy = (self._target_y - cur_y) * min(1.0, dt / t_rem * 1.8)
            self._fractional_x += dx
            self._fractional_y += dy
            ix = int(round(self._fractional_x))
            iy = int(round(self._fractional_y))
            self._fractional_x -= ix
            self._fractional_y -= iy
            arc = math.sin((1.0 - self._action_remaining / 0.75) * math.pi)
            if self._action_remaining <= 0.0:
                self._activity = PetActivity.IDLE
                self._target_x = None
                self._target_y = None
            return BehaviorFrame(
                activity=PetActivity.JUMPING,
                move_dx=float(ix),
                move_dy=float(iy),
                hop_lift_px=26.0 * arc,
                forced_expression="excited",
                particles=list(self._particles),
            )

        if self._activity in (
            PetActivity.STRETCHING,
            PetActivity.GROOMING,
            PetActivity.PLAYING,
            PetActivity.ROLLING,
            PetActivity.CATCHING_TAIL,
            PetActivity.PAWING,
            PetActivity.PEEKING,
            PetActivity.SITTING_ON_WINDOW,
        ):
            self._action_remaining -= dt
            expr_map = {
                PetActivity.STRETCHING: "sleepy",
                PetActivity.GROOMING: "happy_wink",
                PetActivity.PLAYING: "excited",
                PetActivity.ROLLING: "joyful",
                PetActivity.CATCHING_TAIL: "excited",
                PetActivity.PAWING: "happy_wink",
                PetActivity.PEEKING: "curious",
                PetActivity.SITTING_ON_WINDOW: "joyful",
            }
            move_dx = 0.0
            if self._activity == PetActivity.PLAYING and cursor_pos is not None and self.wander_enabled:
                dist_x = cursor_pos[0] - cur_x
                if 60 < abs(dist_x) < 420:
                    step_dir = 1 if dist_x > 0 else -1
                    self._wander_dir = step_dir
                    self._fractional_x += step_dir * 68.0 * dt
                    ix = int(round(self._fractional_x))
                    self._fractional_x -= ix
                    move_dx = float(ix)
            if self._action_remaining <= 0.0:
                self._activity = PetActivity.IDLE
            return BehaviorFrame(
                activity=self._activity,
                move_dx=move_dx,
                facing_dir=self._wander_dir,
                forced_expression=expr_map.get(self._activity),
                particles=list(self._particles),
            )

        if self._activity == PetActivity.IDLE:
            if self.wander_enabled and max_x - min_x >= 40 and not self.suppress_interruptions:
                self._next_wander_in -= dt
                if self._next_wander_in <= 0.0:
                    mode = (
                        PetActivity.RUNNING
                        if self.autonomy_level in (AutonomyLevel.PLAYFUL, AutonomyLevel.AUTONOMOUS)
                        and self._rng.random() < 0.25
                        else PetActivity.WANDERING
                    )
                    self._begin_wander(cur_x, min_x, max_x, mode=mode)
                    return BehaviorFrame(
                        activity=self._activity,
                        particles=list(self._particles),
                    )
            self._next_cat_action_in -= dt
            if self._next_cat_action_in <= 0.0:
                self._choose_next_cat_action(cur_x, min_x, max_x)
            return BehaviorFrame(
                activity=PetActivity.IDLE,
                particles=list(self._particles),
            )

        # WANDERING / RUNNING / SNEAKING
        self._hop_elapsed += dt
        if self._hop_elapsed >= self._hop_duration:
            self._hop_elapsed = 0.0
            self._wander_hops_remaining -= 1
            self._spawn_particles("dust", count=1)
            if self._wander_hops_remaining <= 0:
                self._activity = PetActivity.IDLE
                self._next_wander_in = self._rng.uniform(11.0, 20.0)
                return BehaviorFrame(
                    activity=PetActivity.IDLE,
                    facing_dir=self._wander_dir,
                    particles=list(self._particles),
                )

        if cur_x <= min_x + 4 and self._wander_dir < 0:
            self._wander_dir = 1
        elif cur_x >= max_x - 4 and self._wander_dir > 0:
            self._wander_dir = -1

        phase = self._hop_elapsed / self._hop_duration
        if self._activity in (PetActivity.SNEAKING, PetActivity.CRAWLING):
            step_x = self._wander_dir * self._hop_speed_px_per_sec * dt
            self._fractional_x += step_x
            int_dx = int(round(self._fractional_x))
            self._fractional_x -= int_dx
            return BehaviorFrame(
                activity=self._activity,
                move_dx=float(int_dx),
                hop_lift_px=0.0,
                hop_squash=-0.08,
                lean_deg=self._wander_dir * 5.0,
                facing_dir=self._wander_dir,
                forced_expression="curious",
                particles=list(self._particles),
            )

        if self._activity == PetActivity.WANDERING:
            # Smooth continuous 4-legged walking gait
            step_x = self._wander_dir * self._hop_speed_px_per_sec * dt
            self._fractional_x += step_x
            int_dx = int(round(self._fractional_x))
            self._fractional_x -= int_dx
            lean_deg = self._wander_dir * 2.5
            return BehaviorFrame(
                activity=PetActivity.WANDERING,
                move_dx=float(int_dx),
                move_dy=0.0,
                hop_lift_px=0.0,
                hop_squash=0.015 * math.sin(phase * math.pi * 2.0),
                lean_deg=lean_deg,
                facing_dir=self._wander_dir,
                forced_expression="joyful",
                particles=list(self._particles),
            )

        if 0.15 <= phase <= 0.85:
            air_t = (phase - 0.15) / 0.70
            arc = math.sin(air_t * math.pi)
            lift_px = (24.0 if self._activity == PetActivity.RUNNING else 18.0) * arc
            squash = 0.06 * (arc - 0.5)
            step_x = self._wander_dir * self._hop_speed_px_per_sec * dt
            self._fractional_x += step_x
            int_dx = int(round(self._fractional_x))
            self._fractional_x -= int_dx
        else:
            lift_px = 0.0
            squash = -0.06
            int_dx = 0

        lean_deg = self._wander_dir * (6.5 if self._activity == PetActivity.RUNNING else 4.5) * math.sin(phase * math.pi)
        return BehaviorFrame(
            activity=self._activity,
            move_dx=float(int_dx),
            move_dy=0.0,
            hop_lift_px=lift_px,
            hop_squash=squash,
            lean_deg=lean_deg,
            facing_dir=self._wander_dir,
            forced_expression="excited" if self._activity == PetActivity.RUNNING else "joyful",
            particles=list(self._particles),
        )

"""Procedural 2D puppet animation state machine for Project Miko."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from src.animation.behavior import BehaviorFrame, PetActivity
from src.animation.physics import SecondaryPhysicsSolver
from src.animation.rig import LayerOffset, PuppetRig


EXPRESSION_ALIASES: dict[str, str] = {
    "happy": "happy_wink",
    "confused": "curious",
    "embarrassed": "blushing",
    "shy": "blushing",
    "jealous": "angry",
    "naughty": "angry",
    "annoyed": "angry",
    "playful": "joyful",
    "affectionate": "blushing",
    "frustrated": "sad",
    "mischievous": "happy_wink",
}


def resolve_expression_key(key: str, available: dict[str, object] | set[str]) -> str:
    """Resolve an expression name or alias to a valid rig expression key."""
    norm = key.lower().strip()
    if norm in available:
        return norm
    mapped = EXPRESSION_ALIASES.get(norm, "neutral")
    return mapped if mapped in available else "neutral"


@dataclass(slots=True)
class AnimationState:
    """Snapshot of the current frame's expression, facing, and layer offsets."""

    expression_key: str
    is_blinking: bool
    offsets: dict[str, LayerOffset]
    facing_dir: int = 1
    walk_frame_idx: int | None = None
    walk_bob_y: float = 0.0
    walk_squash: float = 0.0
    walk_lean: float = 0.0


class MikoAnimator:
    """Drives idle breathing, blinking, tail wag, bell sway, cursor tilt, hops, and sleep."""

    def __init__(
        self,
        rig: PuppetRig,
        base_expression: str = "neutral",
        rng: random.Random | None = None,
    ) -> None:
        self._rig = rig
        self._rng = rng or random.Random()
        self._base_expression = (
            base_expression if base_expression in rig.config.expressions else "neutral"
        )
        self._locked_expression: str | None = None

        self._time = 0.0
        self._blink_timer = self._next_blink_interval()
        self._blink_remaining = 0.0
        self._double_blink_pending = False

        self._reaction_expression: str | None = None
        self._reaction_remaining = 0.0
        self._bounce_remaining = 0.0
        self._bounce_duration = 0.55
        self._excitement = 0.0  # 0.0 (calm) .. 1.0 (very excited/petted)

        self._idle_mood_timer = self._rng.uniform(7.0, 14.0)
        self._look_around_timer = self._rng.uniform(3.0, 7.0)
        self._idle_look_x = 0.0
        self._idle_look_y = 0.0
        self._ear_twitch_timer = self._rng.uniform(2.5, 6.0)
        self._ear_twitch_rem = 0.0
        self._target_look_x = 0.0
        self._target_look_y = 0.0
        self._look_x = 0.0
        self._look_y = 0.0
        self._is_speaking = False
        self._walk_phase = 0.0
        self._physics = SecondaryPhysicsSolver()

    def set_speaking(self, speaking: bool) -> None:
        """Enable/disable subtle head and body speaking sync while TTS plays."""
        self._is_speaking = speaking

    @property
    def locked_expression(self) -> str | None:
        """Manually pinned expression key, or None when running in Auto/Idle mode."""
        return self._locked_expression

    def set_locked_expression(self, key: str | None) -> None:
        """Pin a specific expression or pass None to return to Auto/Idle mode."""
        if key is not None and key not in self._rig.config.expressions:
            return
        self._locked_expression = key
        self._reaction_expression = None
        self._reaction_remaining = 0.0
        self._blink_remaining = 0.0
        self._double_blink_pending = False

    def set_cursor_look(self, norm_x: float, norm_y: float) -> None:
        """Set normalized cursor offset (-1..1) for subtle head following."""
        self._target_look_x = max(-1.0, min(1.0, norm_x))
        self._target_look_y = max(-1.0, min(1.0, norm_y))

    def clear_cursor_look(self) -> None:
        """Smoothly relax head look back to neutral center."""
        self._target_look_x = 0.0
        self._target_look_y = 0.0

    def trigger_tap(self) -> None:
        """React playfully to a mouse tap/click."""
        self._bounce_remaining = self._bounce_duration
        self._excitement = min(1.0, self._excitement + 0.75)
        self._physics.trigger_impact(0.9)
        self._blink_remaining = 0.0
        self._double_blink_pending = False
        if self._locked_expression is None:
            self._reaction_expression = self._rng.choice(["happy_wink", "joyful", "surprised"])
            self._reaction_remaining = 2.0

    def trigger_pet(self) -> None:
        """React affectionately to petting or double-click."""
        self._bounce_remaining = self._bounce_duration
        self._excitement = 1.0
        self._blink_remaining = 0.0
        self._double_blink_pending = False
        if self._locked_expression is None:
            self._reaction_expression = self._rng.choice(["blushing", "joyful", "excited"])
            self._reaction_remaining = 2.4

    def trigger_wake(self) -> None:
        """Play a cute startled wake-up hop when woken from sleep."""
        self._bounce_remaining = self._bounce_duration
        self._excitement = 0.65
        self._blink_remaining = 0.0
        self._double_blink_pending = False
        if self._locked_expression is None:
            self._reaction_expression = "surprised"
            self._reaction_remaining = 1.3

    def clear_reaction(self) -> None:
        """Clear any temporary reaction burst (e.g., when transitioning to sleep)."""
        self._reaction_expression = None
        self._reaction_remaining = 0.0
        self._blink_remaining = 0.0
        self._double_blink_pending = False

    def trigger_reaction(
        self,
        expression: str,
        duration_sec: float = 2.4,
        excitement: float = 0.75,
        bounce: bool = True,
    ) -> None:
        """Trigger a mood-driven expression burst with optional bounce and tail excitement."""
        if bounce:
            self._bounce_remaining = self._bounce_duration
        self._excitement = min(1.0, max(self._excitement, excitement))
        self._blink_remaining = 0.0
        self._double_blink_pending = False
        if self._locked_expression is None:
            resolved = resolve_expression_key(expression, self._rig.config.expressions)
            self._reaction_expression = resolved
            self._reaction_remaining = max(0.2, duration_sec)

    def set_idle_base_expression(self, expression: str) -> None:
        """Update the default resting expression used when no reaction is active."""
        resolved = resolve_expression_key(expression, self._rig.config.expressions)
        if resolved in self._rig.config.expressions:
            self._base_expression = resolved

    def _next_blink_interval(self) -> float:
        return self._rng.uniform(2.6, 5.2)

    def _active_base_expression(self, behavior: BehaviorFrame | None) -> str:
        if self._locked_expression is not None:
            return self._locked_expression
        if self._reaction_remaining > 0.0 and self._reaction_expression is not None:
            return self._reaction_expression
        if behavior is not None and behavior.forced_expression is not None:
            return behavior.forced_expression
        return self._base_expression

    def step(
        self, dt: float, behavior: BehaviorFrame | None = None
    ) -> AnimationState:
        """Advance animation clocks by dt seconds and compute current layer offsets."""
        dt = max(0.0, min(dt, 0.1))
        self._time += dt

        activity = behavior.activity if behavior is not None else PetActivity.IDLE
        facing_dir = behavior.facing_dir if behavior is not None else 1
        is_sleeping = activity == PetActivity.SLEEPING
        is_wandering = activity in (PetActivity.WANDERING, PetActivity.RUNNING, PetActivity.JUMPING)
        is_stretching = activity == PetActivity.STRETCHING
        is_grooming = activity == PetActivity.GROOMING
        is_sneaking = activity in (PetActivity.SNEAKING, PetActivity.CRAWLING)
        is_playing = activity == PetActivity.PLAYING
        is_rolling = activity == PetActivity.ROLLING
        is_catching_tail = activity == PetActivity.CATCHING_TAIL
        is_pawing = activity == PetActivity.PAWING
        is_peeking = activity == PetActivity.PEEKING

        # Decay excitement & reaction timers
        self._excitement = max(0.0, self._excitement - dt * 0.45)
        if self._bounce_remaining > 0.0:
            self._bounce_remaining = max(0.0, self._bounce_remaining - dt)
        if self._reaction_remaining > 0.0:
            self._reaction_remaining = max(0.0, self._reaction_remaining - dt)
            if self._reaction_remaining == 0.0:
                self._reaction_expression = None

        # Occasional spontaneous idle mood glance, look-around, & ear twitch
        if (
            self._locked_expression is None
            and self._reaction_remaining <= 0.0
            and activity == PetActivity.IDLE
        ):
            self._idle_mood_timer -= dt
            if self._idle_mood_timer <= 0.0:
                self._reaction_expression = self._rng.choice(["happy_wink", "curious", "joyful"])
                self._reaction_remaining = 2.1
                self._idle_mood_timer = self._rng.uniform(8.0, 16.0)

            self._look_around_timer -= dt
            if self._look_around_timer <= 0.0:
                self._idle_look_x = self._rng.uniform(-0.85, 0.85)
                self._idle_look_y = self._rng.uniform(-0.45, 0.45)
                self._look_around_timer = self._rng.uniform(2.8, 6.2)

        self._ear_twitch_timer -= dt
        if self._ear_twitch_timer <= 0.0:
            self._ear_twitch_rem = 0.22
            self._ear_twitch_timer = self._rng.uniform(3.0, 7.5)
        if self._ear_twitch_rem > 0.0:
            self._ear_twitch_rem = max(0.0, self._ear_twitch_rem - dt)

        # Smooth cursor / idle look interpolation (suppressed while sleeping)
        lerp = min(1.0, dt * 6.0)
        has_cursor = abs(self._target_look_x) > 0.01 or abs(self._target_look_y) > 0.01
        raw_tx = self._target_look_x if has_cursor else (self._idle_look_x if activity == PetActivity.IDLE else 0.0)
        raw_ty = self._target_look_y if has_cursor else (self._idle_look_y if activity == PetActivity.IDLE else 0.0)
        target_x = 0.0 if is_sleeping else raw_tx
        target_y = 0.0 if is_sleeping else raw_ty
        self._look_x += (target_x - self._look_x) * lerp
        self._look_y += (target_y - self._look_y) * lerp

        # Determine expression + blink state
        base_key = self._active_base_expression(behavior)
        expr_def = self._rig.get_expression_def(base_key)
        is_blinking = False

        if expr_def.can_blink and expr_def.blink_expression and not is_sleeping:
            if self._blink_remaining > 0.0:
                self._blink_remaining = max(0.0, self._blink_remaining - dt)
                is_blinking = self._blink_remaining > 0.0
                if not is_blinking and self._double_blink_pending:
                    self._double_blink_pending = False
                    self._blink_timer = 0.11
            else:
                self._blink_timer -= dt
                if self._blink_timer <= 0.0:
                    self._blink_remaining = 0.13
                    is_blinking = True
                    if not self._double_blink_pending and self._rng.random() < 0.22:
                        self._double_blink_pending = True
                    else:
                        self._blink_timer = self._next_blink_interval()
        else:
            self._blink_remaining = 0.0
            self._double_blink_pending = False

        render_key = (
            expr_def.blink_expression
            if (is_blinking and expr_def.blink_expression is not None)
            else expr_def.key
        )

        # Procedural organic motion
        t = self._time
        if is_sleeping:
            breath = math.sin(t * 1.35)
            head_sway = 0.25 * math.sin(t * 0.7)
            wag_speed = 1.2
            wag_amp = 2.0
        else:
            breath = math.sin(t * 2.2)
            head_sway = math.sin(t * 1.15 + 0.4)
            wag_speed = 2.6 + self._excitement * 5.2 + (2.4 if is_wandering else 0.0) + (4.0 if is_catching_tail else 0.0)
            wag_amp = 6.5 + self._excitement * 10.5 + (4.5 if is_wandering else 0.0) + (6.0 if is_catching_tail else 0.0)

        tail_rot = wag_amp * (
            math.sin(t * wag_speed) + 0.3 * math.sin(t * wag_speed * 1.9 + 0.7)
        )

        # Damped spring bounce on tap/pet/wake
        bounce_y = 0.0
        bounce_sx = 1.0
        bounce_sy = 1.0
        if self._bounce_remaining > 0.0:
            progress = 1.0 - (self._bounce_remaining / self._bounce_duration)
            envelope = math.exp(-4.5 * progress) * math.sin(progress * math.pi * 3.0)
            bounce_y = -14.0 * max(-0.4, envelope)
            bounce_sy = 1.0 + 0.06 * envelope
            bounce_sx = 1.0 - 0.04 * envelope

        hop_lift = behavior.hop_lift_px if behavior is not None else 0.0
        hop_squash = behavior.hop_squash if behavior is not None else 0.0
        lean_deg = behavior.lean_deg if behavior is not None else 0.0
        vx = (behavior.move_dx / max(0.001, dt)) if behavior is not None else 0.0
        vy = (behavior.move_dy / max(0.001, dt)) if behavior is not None else 0.0
        phys = self._physics.step(
            dt,
            vx=vx,
            vy=vy,
            target_squash=hop_squash,
            target_lean=lean_deg,
        )

        breath_amp_y = 0.024 if is_sleeping else 0.016
        breath_amp_x = 0.010 if is_sleeping else 0.008
        stretch_sy = 1.0 + 0.09 * max(0.0, math.sin(t * 2.4)) if is_stretching else 1.0
        stretch_sx = 1.0 - 0.04 * max(0.0, math.sin(t * 2.4)) if is_stretching else 1.0
        sneak_sy = 0.91 if is_sneaking else (0.93 if is_sleeping else 1.0)
        sneak_sx = 1.07 if is_sneaking else (1.06 if is_sleeping else 1.0)
        speak_bob = (1.8 * abs(math.sin(t * 14.0))) if self._is_speaking else 0.0
        speak_sy = (1.0 + 0.015 * math.sin(t * 14.0)) if self._is_speaking else 1.0

        dyn_squash = phys["squash"]
        body_scale_y = (1.0 + breath_amp_y * breath) * bounce_sy * (1.0 + dyn_squash) * stretch_sy * sneak_sy
        body_scale_x = (1.0 - breath_amp_x * breath) * bounce_sx * (1.0 - dyn_squash * 0.65) * stretch_sx * sneak_sx

        groom_bob = (4.5 * math.sin(t * 7.5)) if is_grooming else 0.0
        play_wiggle = (3.5 * math.sin(t * 11.0)) if is_playing else 0.0
        roll_rot = (14.0 * math.sin(t * 5.5)) if is_rolling else 0.0
        tail_chase_rot = (12.0 * math.sin(t * 9.0)) if is_catching_tail else 0.0
        paw_bob = (-6.0 * max(0.0, math.sin(t * 10.0))) if is_pawing else 0.0
        peek_tilt = 7.5 if is_peeking else 0.0
        ear_twitch = (2.8 * math.sin((0.22 - self._ear_twitch_rem) * math.pi / 0.22)) if self._ear_twitch_rem > 0.0 else 0.0

        # Local offsets (children inherit body's bounce, squash, and lean via bone hierarchy)
        head_local_dy = -1.8 * breath + (2.5 * self._look_y) + (4.0 if is_sleeping else 0.0) + abs(groom_bob) * 0.5 - speak_bob
        bell_swing = (
            (1.2 * math.sin(t * 1.35 - 0.4) if is_sleeping else 3.2 * math.sin(t * 2.2 - 0.5))
            + self._excitement * 5.0 * math.sin(t * 7.5)
            + phys["bell_lag"]
            + play_wiggle * 0.8
        )
        sleep_droop_deg = 3.5 if is_sleeping else 0.0

        head_rot = (
            2.0 * head_sway
            + 4.8 * self._look_x
            + phys["head_lag"]
            + sleep_droop_deg
            + groom_bob * 0.9
            + play_wiggle
            + roll_rot * 0.4
            + tail_chase_rot * 0.4
            + peek_tilt
            + ear_twitch
        )
        head_dx = 3.2 * self._look_x + (3.0 if is_peeking else 0.0)

        offsets = {
            "body": LayerOffset(
                dx=0.0,
                dy=bounce_y - hop_lift + paw_bob * 0.5,
                rotation=phys["lean"] * 0.55 + roll_rot * 0.5 + tail_chase_rot * 0.4,
                scale_x=body_scale_x,
                scale_y=body_scale_y,
            ),
            "tail": LayerOffset(
                dx=0.0,
                dy=0.0,
                rotation=tail_rot + phys["tail_lag"],
            ),
            "collar": LayerOffset(
                dx=head_dx * 0.2,
                dy=head_local_dy * 0.25,
                rotation=head_rot * 0.15,
            ),
            "paw_tag": LayerOffset(
                dx=0.0,
                dy=0.0,
                rotation=bell_swing * 1.2,
            ),
            "bell": LayerOffset(
                dx=0.0,
                dy=0.0,
                rotation=bell_swing,
            ),
            "head": LayerOffset(
                dx=head_dx,
                dy=head_local_dy,
                rotation=head_rot,
                scale_y=speak_sy,
            ),
        }

        # Advance 4-legged walk cycle when locomoting horizontally
        walk_frame_idx: int | None = None
        walk_bob_y = 0.0
        is_locomoting = activity in (
            PetActivity.WANDERING,
            PetActivity.RUNNING,
            PetActivity.SNEAKING,
            PetActivity.CRAWLING,
        ) or (activity == PetActivity.PLAYING and behavior is not None and abs(behavior.move_dx) > 0.0)
        if is_locomoting and self._rig.has_walk_cycle:
            gait_fps = 15.0 if activity == PetActivity.RUNNING else (5.5 if is_sneaking else 9.5)
            self._walk_phase = (self._walk_phase + dt * gait_fps) % 6.0
            walk_frame_idx = int(self._walk_phase) % 6
            walk_bob_y = -2.0 * abs(math.sin(self._walk_phase * math.pi / 3.0))

        return AnimationState(
            expression_key=render_key,
            is_blinking=is_blinking,
            offsets=offsets,
            facing_dir=facing_dir,
            walk_frame_idx=walk_frame_idx,
            walk_bob_y=walk_bob_y,
            walk_squash=dyn_squash,
            walk_lean=phys["lean"] * 0.45,
        )

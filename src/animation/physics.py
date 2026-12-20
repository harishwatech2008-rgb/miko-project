"""Second-order spring-damper physics for natural inertia, squash-and-stretch, and follow-through."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class SpringValue:
    """Damped harmonic spring solver for organic secondary motion and weight."""

    value: float = 0.0
    velocity: float = 0.0
    stiffness: float = 180.0
    damping: float = 18.0

    def step(self, target: float, dt: float) -> float:
        """Advance spring state toward `target` using semi-implicit Euler integration."""
        dt = max(0.0, min(dt, 0.05))
        if dt == 0.0:
            return self.value
        force = (target - self.value) * self.stiffness
        self.velocity += force * dt
        self.velocity *= max(0.0, 1.0 - self.damping * dt)
        self.value += self.velocity * dt
        return self.value

    def impulse(self, dv: float) -> None:
        """Apply an instantaneous velocity impulse (e.g., landing impact or jump)."""
        self.velocity += dv


class SecondaryPhysicsSolver:
    """Computes physically plausible follow-through for body weight, head, tail, and collar bell."""

    def __init__(self) -> None:
        self.squash = SpringValue(value=0.0, stiffness=240.0, damping=16.0)
        self.body_lean = SpringValue(value=0.0, stiffness=160.0, damping=15.0)
        self.tail_lag = SpringValue(value=0.0, stiffness=130.0, damping=11.0)
        self.head_lag = SpringValue(value=0.0, stiffness=190.0, damping=14.0)
        self.bell_lag = SpringValue(value=0.0, stiffness=150.0, damping=8.5)
        self._prev_vx = 0.0
        self._prev_vy = 0.0

    def trigger_impact(self, strength: float = 1.0) -> None:
        """Apply downward squash-and-stretch impulse on landing or tap."""
        self.squash.impulse(-0.85 * strength)
        self.bell_lag.impulse(28.0 * strength)

    def trigger_anticipation(self, strength: float = 1.0) -> None:
        """Apply slight pre-jump crouch impulse."""
        self.squash.impulse(-0.55 * strength)

    def step(
        self,
        dt: float,
        *,
        vx: float = 0.0,
        vy: float = 0.0,
        target_squash: float = 0.0,
        target_lean: float = 0.0,
    ) -> dict[str, float]:
        """Step all secondary springs and return smoothed offsets."""
        dt = max(0.001, min(dt, 0.05))
        ax = (vx - self._prev_vx) / dt
        ay = (vy - self._prev_vy) / dt
        self._prev_vx = vx
        self._prev_vy = vy

        # Inertia: parts trail opposite to body acceleration
        clamped_ax = max(-600.0, min(600.0, ax))
        clamped_ay = max(-600.0, min(600.0, ay))

        squash_val = self.squash.step(target_squash - clamped_ay * 0.00012, dt)
        lean_val = self.body_lean.step(target_lean, dt)
        tail_val = self.tail_lag.step(-vx * 0.06 - clamped_ax * 0.015, dt)
        head_val = self.head_lag.step(-clamped_ax * 0.008, dt)
        bell_val = self.bell_lag.step(-vx * 0.05 - clamped_ax * 0.02, dt)

        return {
            "squash": max(-0.14, min(0.14, squash_val)),
            "lean": max(-14.0, min(14.0, lean_val)),
            "tail_lag": max(-20.0, min(20.0, tail_val)),
            "head_lag": max(-10.0, min(10.0, head_val)),
            "bell_lag": max(-18.0, min(18.0, bell_val)),
        }

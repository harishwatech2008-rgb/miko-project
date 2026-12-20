"""Layered 2D puppet rig, procedural animation, and behavior system for Project Miko."""

from src.animation.animator import AnimationState, MikoAnimator
from src.animation.behavior import BehaviorFrame, DesktopBehaviorController, FloatingParticle, PetActivity
from src.animation.particles import draw_particles
from src.animation.rig import (
    ExpressionDef,
    LayerOffset,
    PartAnchor,
    PuppetRig,
    RigConfig,
    RigLoadError,
    load_rig_config,
)

__all__ = [
    "AnimationState",
    "BehaviorFrame",
    "DesktopBehaviorController",
    "ExpressionDef",
    "FloatingParticle",
    "LayerOffset",
    "MikoAnimator",
    "PartAnchor",
    "PetActivity",
    "PuppetRig",
    "RigConfig",
    "RigLoadError",
    "draw_particles",
    "load_rig_config",
]

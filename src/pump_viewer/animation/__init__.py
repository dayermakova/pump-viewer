"""Deterministic animation maths (V1 stage 7). No Qt, no VTK.

Three separate clocks are never mixed:
- model time (TOTIM of the flow field the pathlines were traced on),
- particle travel time (estimated pore-velocity time along a pathline, model time units),
- animation time (seconds of playback).
"""
from .particles import (PathTrack, ParticleAnimation, ILLUSTRATIVE, TRAVEL_TIME, ILLUSTRATIVE_LABEL,
                        TRAVEL_TIME_LABEL, FROZEN_LABEL, TRAIL_PRESETS, COUNT_PRESETS, flow_order)
from .camera import OrbitSpec, orbit_pose, orbit_progress, ease_in_out, spherical
from .timeline import Timeline, spread_index

__all__ = ['PathTrack', 'ParticleAnimation', 'ILLUSTRATIVE', 'TRAVEL_TIME', 'ILLUSTRATIVE_LABEL',
           'TRAVEL_TIME_LABEL', 'FROZEN_LABEL', 'TRAIL_PRESETS', 'COUNT_PRESETS', 'flow_order',
           'OrbitSpec', 'orbit_pose', 'orbit_progress', 'ease_in_out', 'spherical', 'Timeline', 'spread_index']

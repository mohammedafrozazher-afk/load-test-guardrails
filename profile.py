"""Step-ramp load profile: raise load in stages, hold each one, never jump straight to peak."""

from __future__ import annotations

from dataclasses import dataclass, field

import yaml

from .slo_guard import SLO


@dataclass
class Stage:
    users: int
    spawn_rate: float
    hold_s: int


@dataclass
class LoadProfile:
    name: str
    target_host: str
    stages: list[Stage]
    max_users: int
    allowed_hosts: list[str]
    slo: SLO = field(default_factory=SLO)

    @classmethod
    def from_yaml(cls, path: str) -> "LoadProfile":
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        profile = cls(
            name=raw["name"],
            target_host=raw["target_host"],
            stages=[Stage(**s) for s in raw["stages"]],
            max_users=raw["max_users"],
            allowed_hosts=raw["allowed_hosts"],
            slo=SLO(**raw.get("slo", {})),
        )
        profile.validate()
        return profile

    def validate(self) -> None:
        if self.target_host not in self.allowed_hosts:
            raise ValueError(f"host {self.target_host!r} is not allow-listed for load tests")
        if any(s.users > self.max_users for s in self.stages):
            raise ValueError(f"a stage exceeds the max of {self.max_users} users")
        users = [s.users for s in self.stages]
        if users != sorted(users):
            raise ValueError("stages must ramp up, not down")

    def stage_at(self, elapsed_s: float) -> Stage | None:
        """Return the stage that should be running at this time, or None when finished."""
        t = 0
        for stage in self.stages:
            t += stage.hold_s
            if elapsed_s < t:
                return stage
        return None

    @property
    def total_s(self) -> int:
        return sum(s.hold_s for s in self.stages)

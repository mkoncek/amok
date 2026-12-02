import logging
import os
import time

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ruamel.yaml import YAML

from amok.runners import TaskStatus


@dataclass
class TaskState:
	"""Persisted state of a single build task."""
	status: str = "pending"
	elapsed_s: float = 0.0
	error: Optional[str] = None
	note: Optional[str] = None

	def to_dict(self) -> dict[str, Any]:
		d: dict[str, Any] = {"status": self.status, "elapsed_s": self.elapsed_s}
		if self.error is not None:
			d["error"] = self.error
		if self.note is not None:
			d["note"] = self.note
		return d

	@classmethod
	def from_dict(cls, d: dict[str, Any]) -> "TaskState":
		return cls(
			status = d.get("status", "pending"),
			elapsed_s = d.get("elapsed_s", 0.0),
			error = d.get("error"),
			note = d.get("note"),
		)


@dataclass
class PhaseState:
	"""Persisted state of a phase."""
	status: str = "pending"
	elapsed_s: float = 0.0
	error: Optional[str] = None
	tasks: dict[str, TaskState] = field(default_factory = dict)

	def to_dict(self) -> dict[str, Any]:
		d: dict[str, Any] = {"status": self.status, "elapsed_s": self.elapsed_s}
		if self.error is not None:
			d["error"] = self.error
		if self.tasks:
			d["tasks"] = {k: v.to_dict() for k, v in self.tasks.items()}
		return d

	@classmethod
	def from_dict(cls, d: dict[str, Any]) -> "PhaseState":
		tasks = {}
		for k, v in d.get("tasks", {}).items():
			tasks[k] = TaskState.from_dict(v)
		return cls(
			status = d.get("status", "pending"),
			elapsed_s = d.get("elapsed_s", 0.0),
			error = d.get("error"),
			tasks = tasks,
		)


@dataclass
class RunState:
	"""Top-level persisted state of an amok build run."""
	run_id: str = ""
	runner: str = "mock"
	phases: dict[str, PhaseState] = field(default_factory = dict)

	def to_dict(self) -> dict[str, Any]:
		return {
			"run_id": self.run_id,
			"runner": self.runner,
			"phases": {k: v.to_dict() for k, v in self.phases.items()},
		}

	@classmethod
	def from_dict(cls, d: dict[str, Any]) -> "RunState":
		phases = {}
		for k, v in d.get("phases", {}).items():
			phases[k] = PhaseState.from_dict(v)
		return cls(
			run_id = d.get("run_id", ""),
			runner = d.get("runner", "mock"),
			phases = phases,
		)


class Workspace:
	"""Manages the hierarchical workspace directory structure.

	Layout:
		workspace/
		  amok.yaml                    # user config
		  rpms/{package}/              # package sources (dist-git clones), may be a symlink
		  target/                      # all build outputs
		    plan.yaml                  # compiled plan
		    state.yaml                 # status of the last run (for the report)
		    platform/                  # phase: downloaded base RPMs
		    {stage}/                   # build phase, named in amok.yaml (b2, nb2, ...)
		      {package}/              # per-package results
		        srpm/
		        rpm/
		      repo/                   # accumulated repo for this stage
		    report/                   # HTML report output
	"""

	def __init__(self, root: Path):
		self.root = root

	@property
	def config_file(self) -> Path:
		return self.root / "amok.yaml"

	@property
	def rpms_dir(self) -> Path:
		return self.root / "rpms"

	@property
	def target_dir(self) -> Path:
		return self.root / "target"

	@property
	def plan_file(self) -> Path:
		return self.target_dir / "plan.yaml"

	@property
	def state_file(self) -> Path:
		return self.target_dir / "state.yaml"

	@property
	def report_dir(self) -> Path:
		return self.target_dir / "report"

	def phase_dir(self, phase_name: str) -> Path:
		return self.target_dir / phase_name

	def task_dir(self, phase_name: str, package: str) -> Path:
		return self.phase_dir(phase_name) / package

	def repo_dir(self, phase_name: str) -> Path:
		return self.phase_dir(phase_name) / "repo"

	def component_dir(self, package: str) -> Path:
		return self.rpms_dir / package

	def ensure_target(self) -> None:
		os.makedirs(self.target_dir, exist_ok = True)

	def ensure_phase_dir(self, phase_name: str) -> Path:
		d = self.phase_dir(phase_name)
		os.makedirs(d, exist_ok = True)
		return d

	def ensure_task_dir(self, phase_name: str, package: str) -> Path:
		d = self.task_dir(phase_name, package)
		os.makedirs(d, exist_ok = True)
		return d

	def ensure_repo_dir(self, phase_name: str) -> Path:
		d = self.repo_dir(phase_name)
		os.makedirs(d, exist_ok = True)
		return d

	def load_state(self) -> RunState:
		if self.state_file.exists():
			with open(self.state_file, "r") as f:
				data = YAML(typ = "safe", pure = True).load(f)
				if data:
					return RunState.from_dict(data)
		return RunState(run_id = time.strftime("%Y-%m-%dT%H:%M:%S"))

	def save_state(self, state: RunState) -> None:
		self.ensure_target()
		yaml = YAML(typ = "safe", pure = True)
		yaml.default_flow_style = False
		yaml.sort_base_mapping_type_on_output = False
		with open(self.state_file, "w") as f:
			yaml.dump(state.to_dict(), f)

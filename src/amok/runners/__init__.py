import logging
import subprocess
import shlex
import time

from abc import abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from amok.config import PlatformConfig
from amok.util.abc_named import ABC_named


class TaskStatus(Enum):
	PENDING = "pending"
	RUNNING = "running"
	SUCCESS = "success"
	FAILED = "failed"
	SKIPPED = "skipped"


@dataclass
class TaskResult:
	"""Result of a single build task execution."""
	status: TaskStatus
	elapsed_s: float = 0.0
	error: Optional[str] = None
	artifacts: dict[str, Path] = field(default_factory = dict)


@dataclass
class SrpmTask:
	"""Input for building an SRPM from checked-out sources."""
	package: str
	source_dir: Path
	workdir: Path
	repos: list[Path] = field(default_factory = list)
	macros: dict[str, str] = field(default_factory = dict)


@dataclass
class RpmTask:
	"""Input for building RPM(s) from an SRPM."""
	package: str
	srpm_path: Path
	workdir: Path
	repos: list[Path] = field(default_factory = list)
	macros: dict[str, str] = field(default_factory = dict)


@dataclass
class RepoTask:
	"""Input for creating a YUM/DNF repository from built RPMs."""
	repo_dir: Path
	rpm_dirs: list[Path] = field(default_factory = list)


def run_command(command: list[str], workdir: Path, log_file: Path) -> int:
	"""Run a command, log output, and return the exit code."""
	logging.debug("running: %s", shlex.join(command))
	with open(workdir / "command", "w") as cmd_f:
		cmd_f.write(f"{shlex.join(command)}\n")
	with open(log_file, "w") as log_f:
		process = subprocess.run(
			command, text = True, stdin = subprocess.DEVNULL,
			stdout = log_f, stderr = log_f, cwd = workdir,
		)
	return process.returncode


class Runner(ABC_named):
	"""Abstraction for executing build tasks and producing artifacts.

	The runner is selected once per build invocation (not per-phase).
	Concrete runners implement the mechanics of building SRPMs, RPMs,
	and creating repositories using different backends (mock, koji, copr).
	"""

	def __init__(self, workspace_root: Path, platform: PlatformConfig):
		self.workspace_root = workspace_root
		self.platform = platform

	@abstractmethod
	def build_srpm(self, task: SrpmTask) -> TaskResult:
		"""Build an SRPM from checked-out sources."""
		...

	@abstractmethod
	def build_rpm(self, task: RpmTask) -> TaskResult:
		"""Build RPM(s) from an SRPM, with access to accumulated repos."""
		...

	@abstractmethod
	def create_repo(self, task: RepoTask) -> TaskResult:
		"""Run createrepo on a directory of RPMs."""
		...

	@abstractmethod
	def platform_fingerprint(self) -> str:
		"""Identity of the configured build platform; a change invalidates every build."""
		...

	@abstractmethod
	def generate_mock_config(self, repos: list[Path], macros: dict[str, str]) -> str:
		"""Generate a build environment config for the given repos (lowest priority first) and macros.

		For mock runner this produces an actual mock config.
		For koji/copr runners this may be a no-op or produce metadata.
		"""
		...

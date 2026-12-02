import logging
import os
import shutil
import time

from abc import abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import Optional

from amok.util.abc_named import ABC_named
from amok.workspace import Workspace, RunState, PhaseState, TaskState
from amok.runners import Runner, TaskStatus


class Phase(ABC_named):
	"""Base class for all pipeline phases.

	Each phase operates on a workspace directory, records its result in the run
	state, and may use a runner for build operations.
	"""

	def __init__(self, workspace: Workspace, runner: Optional[Runner] = None):
		self.workspace = workspace
		self.runner = runner

	def execute(self, state: RunState, forced: Callable[[str], bool] = lambda component: False) -> PhaseState:
		"""Execute this phase; tasks skip themselves when up to date unless `forced(component)`.

		Returns the updated PhaseState.
		"""
		phase_state = PhaseState()

		logging.info("executing phase '%s'", self.name)
		start = time.monotonic()

		phase_state.status = "running"
		state.phases[self.name] = phase_state
		self.workspace.save_state(state)

		try:
			self.do_execute(state, phase_state, forced)
			elapsed = time.monotonic() - start
			phase_state.elapsed_s = elapsed

			failed_tasks = [
				name for name, t in phase_state.tasks.items()
				if t.status == "failed"
			]
			if failed_tasks:
				phase_state.status = "failed"
				phase_state.error = f"Failed tasks: {', '.join(failed_tasks)}"
				logging.error("phase '%s' failed: %s", self.name, phase_state.error)
			else:
				phase_state.status = "success"
				logging.info("phase '%s' completed in %.1fs", self.name, elapsed)
		except Exception as e:
			elapsed = time.monotonic() - start
			phase_state.status = "failed"
			phase_state.elapsed_s = elapsed
			phase_state.error = str(e)
			logging.error("phase '%s' failed with exception: %s", self.name, e)

		state.phases[self.name] = phase_state
		self.workspace.save_state(state)
		return phase_state

	@abstractmethod
	def do_execute(self, state: RunState, phase_state: PhaseState, forced: Callable[[str], bool]) -> None:
		"""Perform the actual phase work. Subclasses implement this."""
		...

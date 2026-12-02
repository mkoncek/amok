import argparse
import logging
import time

from pathlib import Path
from typing import override

import amok

from amok.cache import LookasideCache
from amok.commands import Command, add_jobs_argument
from amok.config import Config
from amok.workspace import Workspace, RunState, PhaseState

import amok.runners.mock
import amok.runners.koji
import amok.runners.copr
from amok.runners import Runner

from amok.phases import Phase
from amok.phases.platform import PlatformPhase
from amok.phases.sources import SourcesPhase
from amok.phases.build_phase import BuildPhase


class Build_command(Command, name = "build"):
	@override
	@staticmethod
	def setup(subparser: argparse.ArgumentParser) -> None:
		subparser.add_argument(
			"-r", "--runner",
			default = "mock",
			choices = list(Runner.registry().keys()),
			help = "Build runner backend (default: mock)",
		)
		subparser.add_argument(
			"-f", "--force",
			nargs = "*",
			metavar = "COMPONENT",
			help = "Rebuild these components (all if none are given) even if they are up to date",
		)
		subparser.add_argument(
			"--refresh-platform",
			action = "store_true",
			help = "Treat the platform as changed and rebuild everything, e.g. to pick up distribution updates",
		)
		add_jobs_argument(subparser)

	@override
	def execute(self) -> None:
		workspace = Workspace(self.args.workspace)
		config = Config.load(workspace.config_file)
		force = self.args.force
		if force:
			unknown = sorted(set(force) - set(config.all_components()))
			if unknown:
				raise SystemExit(f"amok: unknown components: {' '.join(unknown)}")
		forced = (lambda c: False) if force is None else (lambda c: not force or c in force)
		cache = LookasideCache(Path(self.args.cache_dir or config.cache_dir or amok.DEFAULT_CACHE_DIR))
		cache.ensure()

		runner_name = self.args.runner
		runner_cls = Runner.registry().get(runner_name)
		if runner_cls is None:
			raise RuntimeError(f"Unknown runner: {runner_name}")
		runner = runner_cls(workspace.root, config.platform)

		state = RunState(
			run_id = time.strftime("%Y-%m-%dT%H:%M:%S"),
			runner = runner_name,
		)

		logging.info("build started (runner=%s)", runner_name)
		logging.info("stages: %s", ", ".join(config.stage_names()))

		pipeline = self._build_pipeline(config, workspace, runner, cache)

		for phase in pipeline:
			phase_state = phase.execute(state, forced)
			if phase_state.status == "failed":
				logging.error("build stopped: phase '%s' failed", phase.name)
				return

		logging.info("build completed successfully")

	def _build_pipeline(self, config: Config, workspace: Workspace,
	                    runner: Runner, cache: LookasideCache) -> list[Phase]:
		"""Construct the linear pipeline of phases from the config."""
		pipeline: list[Phase] = []

		pipeline.append(PlatformPhase(
			refresh = self.args.refresh_platform,
			workspace = workspace,
			runner = runner,
		))

		if config.all_components():
			pipeline.append(SourcesPhase(
				config = config,
				cache = cache,
				jobs = self.args.jobs,
				workspace = workspace,
				runner = runner,
			))

		earlier: list[str] = []
		for stage in config.stages:
			pipeline.append(BuildPhase(
				stage_name = stage.name,
				stage_config = stage,
				earlier_stages = list(earlier),
				cache = cache,
				workspace = workspace,
				runner = runner,
			))
			earlier.append(stage.name)

		return pipeline

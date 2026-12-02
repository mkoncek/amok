import argparse
import logging
import os

from concurrent.futures import ThreadPoolExecutor
from typing import override

from amok.commands import Command, add_jobs_argument
from amok.config import Config
from amok.util.git import run_git
from amok.workspace import Workspace


class Git_command(Command, name = "git"):
	"""Run a git command in every component clone in rpms/.

	'amok git clone [options]' instead clones the components that are missing from rpms/.
	"""

	@override
	@staticmethod
	def setup(subparser: argparse.ArgumentParser) -> None:
		add_jobs_argument(subparser)
		subparser.add_argument(
			"git_args",
			nargs = argparse.REMAINDER,
			metavar = "GIT_ARGS",
			help = "git command and its options, e.g. 'pull --rebase', 'switch f43' or 'clone'",
		)

	@override
	def execute(self) -> None:
		workspace = Workspace(self.args.workspace)
		config = Config.load(workspace.config_file)
		git_args = self.args.git_args
		if git_args[:1] == ["--"]:
			git_args = git_args[1:]
		if not git_args:
			raise SystemExit("amok: missing git command, e.g. 'amok git pull --rebase'")

		components = config.all_components()
		if git_args[0] == "clone":
			os.makedirs(workspace.rpms_dir, exist_ok = True)
			branch = [] if config.distgit_branch == "HEAD" else ["--branch", config.distgit_branch]
			targets = [c for c in components if not workspace.component_dir(c).exists()]
			commands = {
				c: ["clone", *branch, *git_args[1:],
				    f"{config.distgit_rpm_url}/{c}.git", str(workspace.component_dir(c))]
				for c in targets
			}
		else:
			targets = [c for c in components if (workspace.component_dir(c) / ".git").exists()]
			skipped = len(components) - len(targets)
			if skipped:
				logging.info("skipping %d of %d components that are not git clones in %s (see 'amok list-components --missing')",
				             skipped, len(components), workspace.rpms_dir)
			commands = {c: ["-C", str(workspace.component_dir(c)), *git_args] for c in targets}

		failed = []
		with ThreadPoolExecutor(max_workers = self.args.jobs) as pool:
			results = pool.map(lambda c: run_git(*commands[c]), targets)
			for component, process in zip(targets, results):
				output = (process.stdout + process.stderr).rstrip()
				if process.returncode != 0:
					failed.append(component)
				if output or process.returncode != 0:
					print(f"== {component}" + ("" if process.returncode == 0 else f" (exit code {process.returncode})"), flush = True)
					if output:
						print(output, flush = True)

		if failed:
			logging.error("failed in %d of %d components: %s", len(failed), len(targets), " ".join(failed))
			raise SystemExit(1)

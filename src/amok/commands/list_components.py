import argparse

from typing import override

from amok.commands import Command
from amok.config import Config
from amok.workspace import Workspace


class List_components_command(Command, name = "list-components"):
	"""Print configured components one per line, e.g. for xargs."""

	@override
	@staticmethod
	def setup(subparser: argparse.ArgumentParser) -> None:
		group = subparser.add_mutually_exclusive_group()
		group.add_argument(
			"--missing",
			action = "store_true",
			help = "Only components without a directory in rpms/",
		)
		group.add_argument(
			"--present",
			action = "store_true",
			help = "Only components with a directory in rpms/",
		)

	@override
	def execute(self) -> None:
		workspace = Workspace(self.args.workspace)
		config = Config.load(workspace.config_file)
		for component in config.all_components():
			present = workspace.component_dir(component).exists()
			if (self.args.missing and present) or (self.args.present and not present):
				continue
			print(component)

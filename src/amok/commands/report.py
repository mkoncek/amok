import argparse
import logging

from typing import override

from amok.commands import Command
from amok.workspace import Workspace
from amok.report import generate_report


class Report_command(Command, name = "report"):
	"""Generate an HTML report from the build state."""

	@override
	def execute(self) -> None:
		workspace = Workspace(self.args.workspace)
		state = workspace.load_state()
		report_dir = workspace.report_dir
		generate_report(workspace, state, report_dir)
		logging.info("report written to %s", report_dir / "index.html")

import argparse

from amok.util.abc_named import ABC_named

from abc import abstractmethod

class Command(ABC_named):
	def __init__(self, args: argparse.Namespace) -> None:
		self.args = args
	
	@staticmethod
	def setup(subparser: argparse.ArgumentParser) -> None:
		"""Register command-specific arguments on the subparser."""
		pass
	
	@abstractmethod
	def execute(self) -> None:
		pass

DEFAULT_JOBS = 8

def add_jobs_argument(subparser: argparse.ArgumentParser) -> None:
	subparser.add_argument(
		"-j", "--jobs",
		type = int,
		default = DEFAULT_JOBS,
		help = f"Number of packages processed in parallel (default: {DEFAULT_JOBS})",
	)

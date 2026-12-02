import logging

from typing import override

from amok.runners import (
	Runner, SrpmTask, RpmTask, RepoTask, TaskResult, TaskStatus,
)


class KojiRunner(Runner, name = "koji"):
	"""Build RPMs via Koji side-tag chain builds. (Stub — not yet implemented.)"""

	@override
	def build_srpm(self, task: SrpmTask) -> TaskResult:
		raise NotImplementedError("Koji runner is not yet implemented")

	@override
	def build_rpm(self, task: RpmTask) -> TaskResult:
		raise NotImplementedError("Koji runner is not yet implemented")

	@override
	def create_repo(self, task: RepoTask) -> TaskResult:
		return TaskResult(status = TaskStatus.SKIPPED)

	@override
	def platform_fingerprint(self) -> str:
		raise NotImplementedError("Koji runner is not yet implemented")

	@override
	def generate_mock_config(self, repos, macros):
		raise NotImplementedError("Koji runner is not yet implemented")

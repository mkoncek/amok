import logging
import time

from collections.abc import Callable
from typing import override

from amok.phases import Phase
from amok.stamp import Stamp, current_stamp, fingerprint
from amok.workspace import RunState, PhaseState


class PlatformPhase(Phase, name = "platform"):
	"""Record the identity of the build platform (the runner's distribution config).

	Builds use the distribution's live repositories, whose changes amok cannot see. The
	platform identity therefore changes only when the config does or on refresh, and every
	build depends on it, so a refresh rebuilds everything.
	"""

	def __init__(self, refresh: bool, **kwargs):
		super().__init__(**kwargs)
		self.refresh = refresh

	@override
	def do_execute(self, state: RunState, phase_state: PhaseState, forced: Callable[[str], bool]) -> None:
		phase_dir = self.workspace.ensure_phase_dir("platform")
		stamp_file = phase_dir / "stamp.yaml"
		fp = self.runner.platform_fingerprint()
		if not self.refresh and current_stamp(stamp_file, fp, phase_dir) is not None:
			logging.info("platform is unchanged")
			return
		if stamp_file.exists():
			logging.info("platform %s: all packages will be rebuilt", "refreshed" if self.refresh else "changed")
		Stamp(fingerprint = fp, content = fingerprint(fp, time.time_ns())).save(stamp_file)

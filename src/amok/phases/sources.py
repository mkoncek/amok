import errno
import logging
import os
import shutil
import time

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import override

from amok.cache import LookasideCache, file_digest, parse_sources
from amok.config import Config
from amok.phases import Phase
from amok.util.git import git
from amok.workspace import PhaseState, RunState, TaskState


class SourcesPhase(Phase, name = "sources"):
	"""Check that every component is present in rpms/ and place its lookaside sources there.

	Components are built from their directories as they are; git state is never changed.
	"""

	def __init__(self, config: Config, cache: LookasideCache, jobs: int, **kwargs):
		super().__init__(**kwargs)
		self.config = config
		self.cache = cache
		self.jobs = jobs

	@override
	def do_execute(self, state: RunState, phase_state: PhaseState, forced: Callable[[str], bool]) -> None:
		todo = self.config.all_components()

		with ThreadPoolExecutor(max_workers = self.jobs) as pool:
			for component, task_state in zip(todo, pool.map(self._run, todo)):
				phase_state.tasks[component] = task_state

	def _run(self, component: str) -> TaskState:
		start = time.monotonic()
		try:
			dest = self.workspace.component_dir(component)
			if not dest.is_dir():
				raise RuntimeError(f"{dest} does not exist; clone it, e.g. with 'amok git clone'")
			notes = [self._describe(dest)] if (dest / ".git").exists() else []
			notes += self._link_lookaside(component, dest)
			return TaskState(status = "success", elapsed_s = time.monotonic() - start, note = "; ".join(notes) or None)
		except Exception as e:
			logging.error("sources of '%s' failed: %s", component, e)
			return TaskState(status = "failed", elapsed_s = time.monotonic() - start, error = str(e))

	@staticmethod
	def _describe(dest: Path) -> str:
		branch = git("-C", str(dest), "rev-parse", "--abbrev-ref", "HEAD").strip()
		commit = git("-C", str(dest), "rev-parse", "--short=12", "HEAD").strip()
		modified = git("-C", str(dest), "status", "--porcelain", "--untracked-files=no").strip()
		description = f"{'detached' if branch == 'HEAD' else branch} {commit}"
		return description + ", modified" if modified else description

	def _link_lookaside(self, component: str, dest: Path) -> list[str]:
		sources = dest / "sources"
		if not sources.exists():
			return []

		notes = []
		for algo, filename, digest in parse_sources(sources):
			target = dest / filename
			cached = self.cache.lookaside_dir / algo / digest
			if target.exists():
				if cached.exists() and os.path.samefile(target, cached):
					continue
				if file_digest(target, algo) == digest:
					continue
				logging.warning("'%s': %s does not match its %s in 'sources', keeping it", component, filename, algo)
				notes.append(f"modified {filename} kept")
				continue

			url = f"{self.config.lookaside_url}/rpms/{component}/{filename}/{algo}/{digest}/{filename}"
			blob = self.cache.blob(algo, digest, url)
			try:
				os.link(blob, target)
			except OSError as e:
				# EXDEV: cache on another file system; EPERM: fs.protected_hardlinks
				# forbids linking blobs another cache user downloaded.
				if e.errno not in (errno.EXDEV, errno.EPERM):
					raise
				shutil.copyfile(blob, target)
		return notes

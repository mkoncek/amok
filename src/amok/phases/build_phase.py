import logging
import os
import subprocess
import time

from collections.abc import Callable
from pathlib import Path
from typing import override

from amok.cache import LookasideCache, parse_sources
from amok.config import StageConfig
from amok.phases import Phase
from amok.runners import RepoTask, RpmTask, SrpmTask, TaskStatus
from amok.stamp import Stamp, current_stamp, fingerprint, sha256_file
from amok.util.git import git, tracked_file_hashes
from amok.workspace import PhaseState, RunState, TaskState


def spec_input_files(package_dir: Path, macros: dict[str, str]) -> list[str]:
	"""Names of the Source and Patch files the spec puts into the SRPM, evaluated with the stage macros."""
	spec = sorted(package_dir.glob("*.spec"))[0]
	command = ["rpmspec", "-q", "--srpm", "--qf", "[%{SOURCE}\\n][%{PATCH}\\n]"]
	for key, value in macros.items():
		command += ["--define", f"{key} {value}"]
	process = subprocess.run(
		[*command, spec.name], cwd = package_dir,
		stdin = subprocess.DEVNULL, capture_output = True, text = True,
	)
	if process.returncode != 0:
		raise RuntimeError(f"rpmspec cannot parse {spec}: {process.stderr.strip()}")
	return sorted(set(process.stdout.split()))


def source_fingerprint(package_dir: Path, macros: dict[str, str], cache: LookasideCache) -> list:
	"""Everything in a package directory that can change its SRPM."""
	if not (package_dir / ".git").exists():
		return sorted((str(f.relative_to(package_dir)), sha256_file(f)) for f in package_dir.rglob("*") if f.is_file())

	# rpmautospec derives release and changelog from history, so commits matter, not only content.
	head = git("rev-parse", "HEAD", cwd = package_dir).strip()
	parts: list = [("HEAD", head), tracked_file_hashes(package_dir)]
	try:
		names = spec_input_files(package_dir, macros)
	except (RuntimeError, IndexError) as e:
		# Without the spec's file list, take every untracked file that git does not ignore.
		logging.warning("%s; fingerprinting all untracked files instead", e)
		names = git("ls-files", "-z", "--others", "--exclude-standard", cwd = package_dir).split("\0")
		names = sorted(n for n in names if n)

	listed = {}
	if (package_dir / "sources").exists():
		listed = {filename: (algo, digest) for algo, filename, digest in parse_sources(package_dir / "sources")}
	inputs = []
	for name in names:
		path = package_dir / name
		if not path.is_file():
			inputs.append((name, "missing"))
			continue
		# Tarballs still linked from the lookaside cache were verified there; no need to rehash them.
		if name in listed:
			algo, digest = listed[name]
			blob = cache.lookaside_dir / algo / digest
			if blob.exists() and os.path.samefile(path, blob):
				inputs.append((name, f"{algo}:{digest}"))
				continue
		inputs.append((name, f"sha256:{sha256_file(path)}"))
	parts.append(("inputs", inputs))
	return parts


def srpm_content(srpm: Path) -> str:
	"""Identity of an SRPM's contents; unlike the file itself it is stable across rebuilds."""
	query = "%{NEVR}\\n[%{FILENAMES} %{FILEDIGESTS}\\n][%{REQUIRENEVRS}\\n]"
	output = subprocess.run(
		["rpm", "-qp", "--nosignature", "--qf", query, str(srpm)],
		stdin = subprocess.DEVNULL, capture_output = True, text = True, check = True,
	).stdout
	return fingerprint(output)


class BuildPhase(Phase, name = "build"):
	"""Build a stage of components: SRPM, then binary RPMs, then the stage repository.

	Every step records a stamp (input fingerprint and output hashes) and is skipped while
	its inputs and outputs are unchanged. A stage builds only against the platform and the
	repositories of earlier stages, never its own, so its packages are independent.
	"""

	def __init__(self, stage_name: str, stage_config: StageConfig,
	             earlier_stages: list[str], cache: LookasideCache, **kwargs):
		super().__init__(**kwargs)
		self.stage_name = stage_name
		self.stage_config = stage_config
		self.earlier_stages = earlier_stages
		self.cache = cache
		# ABC_named replaces class-level `name` with "build"; each stage needs its own phase name.
		self.name = stage_name

	@override
	def do_execute(self, state: RunState, phase_state: PhaseState, forced: Callable[[str], bool]) -> None:
		if self.runner is None:
			raise RuntimeError("BuildPhase requires a runner")
		self.workspace.ensure_phase_dir(self.stage_name)

		platform = self._platform_id()
		repos = self._input_repos()
		logging.info("stage '%s': %d components, %d stage repositories",
		             self.stage_name, len(self.stage_config.components), len(repos))

		for component in self.stage_config.components:
			phase_state.tasks[component] = TaskState(status = "running")
			self.workspace.save_state(state)
			phase_state.tasks[component] = self._build_component(component, platform, repos, forced(component))
			self.workspace.save_state(state)

		if all(t.status != "failed" for t in phase_state.tasks.values()):
			self._update_stage_repo()

	def _platform_id(self) -> str:
		platform = Stamp.load(self.workspace.phase_dir("platform") / "stamp.yaml")
		if platform is None:
			raise RuntimeError("the platform has not been recorded")
		return platform.content_id

	def _input_repos(self) -> list[tuple[Path, str]]:
		"""(path, content id) of each earlier stage repository, lowest priority first."""
		repos = []
		for stage in self.earlier_stages:
			stamp = Stamp.load(self._repo_stamp_file(stage))
			if stamp is None:
				raise RuntimeError(f"the repository of stage '{stage}' is missing")
			repos.append((self.workspace.repo_dir(stage), stamp.content_id))
		return repos

	def _repo_stamp_file(self, stage: str) -> Path:
		return self.workspace.phase_dir(stage) / "repo.stamp.yaml"

	def _build_component(self, component: str, platform: str, repos: list[tuple[Path, str]], force: bool) -> TaskState:
		start = time.monotonic()
		task_dir = self.workspace.ensure_task_dir(self.stage_name, component)
		srpm_stamp_file = task_dir / "srpm.stamp.yaml"
		rpm_stamp_file = task_dir / "rpm.stamp.yaml"

		def failed(error: str, keep_srpm: bool = False) -> TaskState:
			if not keep_srpm:
				srpm_stamp_file.unlink(missing_ok = True)
			rpm_stamp_file.unlink(missing_ok = True)
			logging.error("  %s: failed: %s", component, error)
			return TaskState(status = "failed", elapsed_s = time.monotonic() - start, error = error)

		try:
			source_dir = self.workspace.component_dir(component)
			if not source_dir.is_dir():
				return failed(f"source directory not found: {source_dir}")
			repo_paths = [path for path, _ in repos]
			macros = self.stage_config.macros
			mock_config = self.runner.generate_mock_config(repo_paths, macros)

			srpm_fp = fingerprint(
				"srpm", source_fingerprint(source_dir, macros, self.cache),
				mock_config, platform,
			)
			srpm_stamp = None if force else current_stamp(srpm_stamp_file, srpm_fp, task_dir)
			srpm_built = srpm_stamp is None
			if srpm_built:
				logging.info("  %s: building SRPM", component)
				result = self.runner.build_srpm(SrpmTask(
					package = component, source_dir = source_dir, workdir = task_dir,
					repos = repo_paths, macros = macros,
				))
				if result.status != TaskStatus.SUCCESS:
					return failed(result.error or "SRPM build failed")
				srpm = result.artifacts["srpm"]
				srpm_stamp = Stamp.create(srpm_fp, task_dir, [srpm], content = srpm_content(srpm))
				srpm_stamp.save(srpm_stamp_file)
			srpm = task_dir / next(iter(srpm_stamp.outputs))

			rpm_fp = fingerprint("rpm", srpm_stamp.content_id, mock_config, platform, [content for _, content in repos])
			if not force and current_stamp(rpm_stamp_file, rpm_fp, task_dir) is not None:
				note = "up to date" if not srpm_built else "SRPM rebuilt with unchanged content"
				logging.info("  %s: %s", component, note)
				return TaskState(status = "skipped", elapsed_s = time.monotonic() - start, note = note)

			logging.info("  %s: building RPMs", component)
			result = self.runner.build_rpm(RpmTask(
				package = component, srpm_path = srpm, workdir = task_dir,
				repos = repo_paths, macros = macros,
			))
			if result.status != TaskStatus.SUCCESS:
				return failed(result.error or "RPM build failed", keep_srpm = True)
			rpms = sorted(r for r in (task_dir / "rpm").glob("*.rpm") if not r.name.endswith(".src.rpm"))
			Stamp.create(rpm_fp, task_dir, rpms).save(rpm_stamp_file)
			elapsed = time.monotonic() - start
			logging.info("  %s: built in %.1fs", component, elapsed)
			return TaskState(status = "success", elapsed_s = elapsed)
		except Exception as e:
			return failed(str(e))

	def _update_stage_repo(self) -> None:
		rpm_dirs = []
		rpm_hashes = []
		for component in self.stage_config.components:
			task_dir = self.workspace.task_dir(self.stage_name, component)
			stamp = Stamp.load(task_dir / "rpm.stamp.yaml")
			if stamp is None:
				raise RuntimeError(f"no RPMs recorded for '{component}'")
			rpm_dirs.append(task_dir / "rpm")
			rpm_hashes += [(Path(path).name, o["sha256"]) for path, o in stamp.outputs.items()]

		repo_dir = self.workspace.repo_dir(self.stage_name)
		stamp_file = self._repo_stamp_file(self.stage_name)
		fp = fingerprint("repo", sorted(rpm_hashes))
		if current_stamp(stamp_file, fp, repo_dir) is not None:
			logging.info("stage '%s': repository is up to date", self.stage_name)
			return

		result = self.runner.create_repo(RepoTask(repo_dir = repo_dir, rpm_dirs = rpm_dirs))
		if result.status != TaskStatus.SUCCESS:
			stamp_file.unlink(missing_ok = True)
			raise RuntimeError(f"createrepo failed: {result.error}")
		Stamp.create(fp, repo_dir, sorted(repo_dir.glob("*.rpm"))).save(stamp_file)
		logging.info("stage '%s': repository updated", self.stage_name)

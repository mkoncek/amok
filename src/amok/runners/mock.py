import glob
import logging
import os
import shutil
import time

from pathlib import Path
from typing import override

from amok.runners import (
	Runner, SrpmTask, RpmTask, RepoTask, TaskResult, TaskStatus, run_command,
)
from amok.config import PlatformConfig
from amok.stamp import fingerprint


class MockRunner(Runner, name = "mock"):
	"""Build RPMs using mock locally."""

	def __init__(self, workspace_root: Path, platform: PlatformConfig):
		super().__init__(workspace_root, platform)
		# Mock aborts when a config enables a plugin it cannot import.
		if not glob.glob("/usr/lib*/python3*/site-packages/mockbuild/plugins/rpmautospec.py"):
			raise RuntimeError("Mock's rpmautospec plugin is missing; install it with 'sudo dnf install mock-rpmautospec'")

	@override
	def build_srpm(self, task: SrpmTask) -> TaskResult:
		"""Build an SRPM by running rpmbuild -bs inside the source directory."""
		start = time.monotonic()
		os.makedirs(task.workdir, exist_ok = True)
		srpm_out = task.workdir / "srpm"
		# Mock never empties --resultdir; leftovers of an earlier attempt would be taken as artifacts.
		shutil.rmtree(srpm_out, ignore_errors = True)
		os.makedirs(srpm_out)

		spec_files = list(task.source_dir.glob("*.spec"))
		if not spec_files:
			return TaskResult(
				status = TaskStatus.FAILED,
				elapsed_s = time.monotonic() - start,
				error = f"No .spec file found in {task.source_dir}",
			)
		spec_file = spec_files[0]

		self._write_config(task.workdir, task.repos, task.macros)
		command = [
			"mock", "--buildsrpm",
			"--spec", str(spec_file),
			"--sources", str(task.source_dir),
			"-r", str(task.workdir / "mock.cfg"),
			"--resultdir", str(srpm_out),
		]
		rc = run_command(command, task.workdir, task.workdir / "srpm-build.log")
		if rc != 0:
			return TaskResult(
				status = TaskStatus.FAILED,
				elapsed_s = time.monotonic() - start,
				error = f"mock --buildsrpm failed with exit code {rc}",
			)

		srpms = list(srpm_out.glob("*.src.rpm"))
		if not srpms:
			return TaskResult(
				status = TaskStatus.FAILED,
				elapsed_s = time.monotonic() - start,
				error = "mock --buildsrpm produced no .src.rpm",
			)

		return TaskResult(
			status = TaskStatus.SUCCESS,
			elapsed_s = time.monotonic() - start,
			artifacts = {"srpm": srpms[0]},
		)

	@override
	def build_rpm(self, task: RpmTask) -> TaskResult:
		"""Build binary RPMs from an SRPM using mock --rebuild."""
		start = time.monotonic()
		os.makedirs(task.workdir, exist_ok = True)
		rpm_out = task.workdir / "rpm"
		shutil.rmtree(rpm_out, ignore_errors = True)
		os.makedirs(rpm_out)

		self._write_config(task.workdir, task.repos, task.macros)
		command = [
			"mock", "--rebuild", str(task.srpm_path),
			"-r", str(task.workdir / "mock.cfg"),
			"--resultdir", str(rpm_out),
		]
		rc = run_command(command, task.workdir, task.workdir / "rpm-build.log")
		if rc != 0:
			return TaskResult(
				status = TaskStatus.FAILED,
				elapsed_s = time.monotonic() - start,
				error = f"mock --rebuild failed with exit code {rc}",
			)

		rpms = list(rpm_out.glob("*.rpm"))
		rpms = [r for r in rpms if not r.name.endswith(".src.rpm")]
		return TaskResult(
			status = TaskStatus.SUCCESS,
			elapsed_s = time.monotonic() - start,
			artifacts = {"rpms_dir": rpm_out, "rpm_count": len(rpms)},
		)

	def _write_config(self, workdir: Path, repos: list[Path], macros: dict[str, str]) -> None:
		(workdir / "mock.cfg").write_text(self.generate_mock_config(repos, macros))

	@override
	def create_repo(self, task: RepoTask) -> TaskResult:
		"""Create a YUM repository from RPM directories using createrepo_c."""
		start = time.monotonic()
		shutil.rmtree(task.repo_dir, ignore_errors = True)
		os.makedirs(task.repo_dir)

		for rpm_dir in task.rpm_dirs:
			for rpm_file in rpm_dir.glob("*.rpm"):
				if not rpm_file.name.endswith(".src.rpm"):
					shutil.copy2(rpm_file, task.repo_dir / rpm_file.name)

		command = ["createrepo_c", str(task.repo_dir)]
		rc = run_command(command, task.repo_dir, task.repo_dir / "createrepo.log")
		if rc != 0:
			return TaskResult(
				status = TaskStatus.FAILED,
				elapsed_s = time.monotonic() - start,
				error = f"createrepo_c failed with exit code {rc}",
			)
		return TaskResult(
			status = TaskStatus.SUCCESS,
			elapsed_s = time.monotonic() - start,
			artifacts = {"repo_dir": task.repo_dir},
		)

	def mock_config_path(self) -> Path:
		return resolve_mock_config(self.platform.mock_config)

	@override
	def platform_fingerprint(self) -> str:
		path = self.mock_config_path()
		return fingerprint(str(path), path.read_text())

	@override
	def generate_mock_config(self, repos: list[Path], macros: dict[str, str]) -> str:
		"""Generate a Mock config: the platform's stock config plus amok's repos and macros."""
		repo_entries = ""
		for i, repo_path in enumerate(repos):
			# Distribution repos keep dnf's default priority 99. Stage repos beat them, and later
			# stages beat earlier ones: packages are rebuilt, often with the same NEVR.
			repo_entries += (
				f"\n[amok-repo-{i}]\nname=amok-repo-{i}\nbaseurl=file://{repo_path}\n"
				f"priority={98 - i}\ngpgcheck=0\nmodule_hotfixes=1\n"
				# The repo changes between builds; never use cached metadata.
				f"metadata_expire=0\nskip_if_unavailable=0\n"
			)

		lines = [
			f"include({str(self.mock_config_path())!r})",
			"config_opts['root'] = 'amok-' + config_opts['root']",
			"# RPM 6 can enforce signatures, but locally built stage packages are unsigned.",
			"# Mock also writes these files into the bootstrap, whose RPM installs the buildroot.",
			"config_opts['files']['etc/rpm/macros.amok'] = '%_pkgverify_level digest\\n'",
			"# Compute %autorelease and %autochangelog from the clone's git history, like Koji.",
			"config_opts['plugin_conf']['rpmautospec_enable'] = True",
		]
		if repo_entries:
			lines.append(f"config_opts['dnf.conf'] += {repo_entries!r}")
		for key, value in macros.items():
			lines.append(f"config_opts['macros'][{'%' + str(key)!r}] = {str(value)!r}")
		return "\n".join(lines) + "\n"


def resolve_mock_config(name: str | None) -> Path:
	"""Find a Mock config by name, like 'mock -r' does, or take it as a path."""
	if not name:
		raise RuntimeError("platform.mock_config is not set in amok.yaml (e.g. fedora-rawhide-x86_64)")
	if "/" in name or name.endswith(".cfg"):
		candidates = [Path(name).expanduser()]
	else:
		candidates = [Path.home() / ".config" / "mock" / f"{name}.cfg", Path("/etc/mock") / f"{name}.cfg"]
	for path in candidates:
		if path.is_file():
			return path.resolve()
	raise RuntimeError(f"Mock config {name!r} not found (looked in: {', '.join(map(str, candidates))})")

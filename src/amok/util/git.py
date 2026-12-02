import logging
import os
import shlex
import subprocess

from pathlib import Path
from typing import Optional


def run_git(*args: str, cwd: Optional[Path] = None, input: Optional[str] = None) -> subprocess.CompletedProcess:
	command = ["git", *args]
	logging.debug("running: %s", shlex.join(command))
	# Runs unattended, often in parallel: never block on an https credential prompt.
	env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
	return subprocess.run(
		command, cwd = cwd, env = env, text = True, input = input,
		stdin = None if input is not None else subprocess.DEVNULL, capture_output = True,
	)


def git(*args: str, cwd: Optional[Path] = None, input: Optional[str] = None) -> str:
	process = run_git(*args, cwd = cwd, input = input)
	if process.returncode != 0:
		raise RuntimeError(f"{shlex.join(['git', *args])} failed: {process.stderr.strip()}")
	return process.stdout


def tracked_file_hashes(repo: Path) -> list[tuple[str, str]]:
	"""(path, blob hash) of every tracked file as it is in the working tree, uncommitted edits included."""
	deleted = set(git("ls-files", "-z", "--deleted", cwd = repo).split("\0"))
	files = [f for f in git("ls-files", "-z", "--cached", cwd = repo).split("\0") if f and f not in deleted]
	if not files:
		return []
	hashes = git("hash-object", "--stdin-paths", cwd = repo, input = "\n".join(files) + "\n").split()
	return list(zip(files, hashes))

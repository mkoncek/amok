import contextlib
import hashlib
import logging
import os
import re
import subprocess
import tempfile

from pathlib import Path


HEX_RE = re.compile(r"^[0-9a-f]+$")
SOURCES_NEW_RE = re.compile(r"^(\w+) \((.+)\) = ([0-9a-fA-F]+)$")
SOURCES_OLD_RE = re.compile(r"^([0-9a-fA-F]+)\s+(\S+)$")


def file_digest(path: Path, algo: str) -> str:
	with open(path, "rb") as f:
		return hashlib.file_digest(f, algo).hexdigest()


def parse_sources(sources_file: Path) -> list[tuple[str, str, str]]:
	"""Parse a dist-git 'sources' file into (algo, filename, hash) entries."""
	entries = []
	for line in sources_file.read_text().splitlines():
		line = line.strip()
		if not line:
			continue
		if m := SOURCES_NEW_RE.match(line):
			algo, filename, digest = m.group(1).lower(), m.group(2), m.group(3).lower()
		elif m := SOURCES_OLD_RE.match(line):
			digest, filename = m.group(1).lower(), m.group(2)
			algo = "sha512" if len(digest) == 128 else "md5"
		else:
			raise RuntimeError(f"cannot parse line in {sources_file}: {line!r}")
		if algo not in hashlib.algorithms_guaranteed:
			raise RuntimeError(f"unsupported hash algorithm {algo!r} in {sources_file}")
		if "/" in filename or filename in (".", ".."):
			raise RuntimeError(f"invalid file name {filename!r} in {sources_file}")
		entries.append((algo, filename, digest))
	return entries


class LookasideCache:
	"""Machine-wide store of verified lookaside blobs, shared by all workspaces.

	Layout: {root}/lookaside/{algo}/{hash}, files are read-only.
	"""

	def __init__(self, root: Path):
		self.root = root
		self.lookaside_dir = root / "lookaside"

	def ensure(self) -> None:
		try:
			for d in (self.root, self.lookaside_dir):
				self._mkdir(d)
		except PermissionError:
			pass
		if not os.access(self.lookaside_dir, os.W_OK | os.X_OK):
			raise RuntimeError(
				f"cache {self.root} is not writable; create it with "
				f"'sudo install -d -m 2775 -g <group> {self.root}' or pass --cache-dir"
			)

	def blob(self, algo: str, digest: str, url: str) -> Path:
		"""Return the cached path of a lookaside blob, downloading and verifying it if needed."""
		if not HEX_RE.match(digest):
			raise RuntimeError(f"invalid {algo} digest {digest!r}")
		path = self.lookaside_dir / algo / digest
		if path.exists():
			return path
		self._mkdir(path.parent)
		fd, tmp_name = tempfile.mkstemp(dir = path.parent, prefix = f".{digest[:16]}.", suffix = ".part")
		os.close(fd)
		tmp = Path(tmp_name)
		try:
			logging.info("downloading %s", url)
			process = subprocess.run(
				["curl", "-fsSL", "--retry", "3", "-o", str(tmp), url],
				stdin = subprocess.DEVNULL, capture_output = True, text = True,
			)
			if process.returncode != 0:
				raise RuntimeError(f"failed to download {url}: {process.stderr.strip()}")
			actual = file_digest(tmp, algo)
			if actual != digest:
				raise RuntimeError(f"{url}: {algo} mismatch, expected {digest}, got {actual}")
			os.chmod(tmp, 0o444)
			os.replace(tmp, path)
		finally:
			tmp.unlink(missing_ok = True)
		return path

	def digests(self, package_dir: Path) -> list[tuple[str, str, str]]:
		"""(file name, algo, actual digest) of each lookaside file listed in the package's 'sources'."""
		sources = package_dir / "sources"
		if not sources.exists():
			return []
		result = []
		for algo, filename, digest in parse_sources(sources):
			target = package_dir / filename
			cached = self.lookaside_dir / algo / digest
			# Blobs linked from the cache were verified on download.
			if not (cached.exists() and os.path.samefile(target, cached)):
				digest = file_digest(target, algo)
			result.append((filename, algo, digest))
		return result

	@staticmethod
	def _mkdir(path: Path) -> None:
		if path.is_dir():
			return
		os.makedirs(path, exist_ok = True)
		# setgid keeps the cache's group on new entries so all members can write
		with contextlib.suppress(PermissionError):
			os.chmod(path, 0o2775)

import hashlib
import os

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ruamel.yaml import YAML


def fingerprint(*parts: Any) -> str:
	"""Hash nested str/int/list/tuple/dict values unambiguously."""
	h = hashlib.sha256()
	_feed(h, parts)
	return h.hexdigest()


def _feed(h: "hashlib._Hash", value: Any) -> None:
	if isinstance(value, (list, tuple)):
		h.update(b"[%d:" % len(value))
		for item in value:
			_feed(h, item)
		h.update(b"]")
	elif isinstance(value, dict):
		_feed(h, sorted((str(k), v) for k, v in value.items()))
	else:
		data = str(value).encode()
		h.update(b"s%d:" % len(data))
		h.update(data)


def sha256_file(path: Path) -> str:
	with open(path, "rb") as f:
		return hashlib.file_digest(f, "sha256").hexdigest()


@dataclass
class Stamp:
	"""Record of a successful task: the fingerprint of its inputs and the state of its outputs.

	Outputs are stored relative to a base directory as {sha256, size, mtime_ns};
	files whose size and mtime are unchanged are not rehashed.
	"""
	fingerprint: str
	outputs: dict[str, dict[str, Any]] = field(default_factory = dict)
	content: Optional[str] = None

	@property
	def content_id(self) -> str:
		"""Identity of what the task produced, used as an input of the tasks that consume it."""
		if self.content is not None:
			return self.content
		return fingerprint(sorted((path, o["sha256"]) for path, o in self.outputs.items()))

	@classmethod
	def create(cls, fp: str, base: Path, files: list[Path], content: Optional[str] = None) -> "Stamp":
		outputs = {}
		for f in files:
			st = f.stat()
			outputs[str(f.relative_to(base))] = {"sha256": sha256_file(f), "size": st.st_size, "mtime_ns": st.st_mtime_ns}
		return cls(fingerprint = fp, outputs = outputs, content = content)

	def outputs_intact(self, base: Path) -> bool:
		for path, o in self.outputs.items():
			try:
				st = (base / path).stat()
			except FileNotFoundError:
				return False
			if st.st_size != o["size"]:
				return False
			if st.st_mtime_ns != o["mtime_ns"] and sha256_file(base / path) != o["sha256"]:
				return False
		return True

	def save(self, path: Path) -> None:
		yaml = YAML(typ = "safe", pure = True)
		yaml.default_flow_style = False
		data: dict[str, Any] = {"fingerprint": self.fingerprint, "outputs": self.outputs}
		if self.content is not None:
			data["content"] = self.content
		tmp = path.with_name(path.name + ".tmp")
		with open(tmp, "w") as f:
			yaml.dump(data, f)
		os.replace(tmp, path)

	@classmethod
	def load(cls, path: Path) -> Optional["Stamp"]:
		if not path.exists():
			return None
		with open(path) as f:
			data = YAML(typ = "safe", pure = True).load(f) or {}
		return cls(fingerprint = data["fingerprint"], outputs = data.get("outputs") or {}, content = data.get("content"))


def current_stamp(path: Path, fp: str, base: Path) -> Optional[Stamp]:
	"""Return the stamp at `path` if it matches `fp` and its outputs under `base` are unchanged."""
	stamp = Stamp.load(path)
	if stamp is not None and stamp.fingerprint == fp and stamp.outputs_intact(base):
		return stamp
	return None

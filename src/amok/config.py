import logging
import re

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from ruamel.yaml import YAML


STAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
# Stage outputs live next to these entries in the workspace's target/ directory.
RESERVED_STAGE_NAMES = {"platform", "sources", "report", "plan.yaml", "state.yaml"}


@dataclass
class PlatformConfig:
	"""The distribution builds run on, given as a Mock config (name or path)."""
	mock_config: Optional[str] = None


@dataclass
class StageConfig:
	"""A build stage: list of components + optional macros."""
	name: str
	components: list[str] = field(default_factory = list)
	macros: dict[str, str] = field(default_factory = dict)


@dataclass
class Config:
	"""Parsed amok.yaml configuration.

	Supports both the amok.yaml format and the mbici-config bootstrap YAML format.
	"""
	lookaside_url: str = ""
	distgit_rpm_url: str = ""
	distgit_module_url: str = ""
	distgit_branch: str = "HEAD"
	cache_dir: Optional[str] = None
	platform: PlatformConfig = field(default_factory = PlatformConfig)
	global_macros: dict[str, str] = field(default_factory = dict)
	stages: list[StageConfig] = field(default_factory = list)

	@classmethod
	def load(cls, config_file: Path) -> "Config":
		with open(config_file, "r") as f:
			raw = YAML(typ = "safe", pure = True).load(f)
		return cls.from_dict(raw)

	@classmethod
	def from_dict(cls, raw: dict[str, Any]) -> "Config":
		"""Parse config from a dict, supporting both amok and mbici-config formats."""
		cfg = cls()

		cfg.lookaside_url = raw.get("lookaside_url", "")
		cfg.distgit_rpm_url = raw.get("distgit_rpm_url", "")
		cfg.distgit_module_url = raw.get("distgit_module_url", "")
		cfg.distgit_branch = raw.get("distgit_branch", "HEAD")
		cfg.cache_dir = raw.get("cache_dir")

		platform_raw = raw.get("platform") or {}
		unknown = sorted(set(platform_raw) - {"mock_config"}) if isinstance(platform_raw, dict) else ["(not a mapping)"]
		if unknown:
			raise ValueError(
				f"platform: unsupported keys {', '.join(unknown)}; the platform is defined only by "
				f"'mock_config', the name of a Mock config such as fedora-rawhide-x86_64"
			)
		cfg.platform = PlatformConfig(mock_config = platform_raw.get("mock_config") or None)

		cfg.global_macros = raw.get("macros", {})

		phases = raw.get("phases") or {}
		if not isinstance(phases, dict):
			raise ValueError(
				"phases must map each stage name to its components, e.g. "
				"'phases: {b2: [javapackages-bootstrap]}', in build order"
			)
		for name, entry in phases.items():
			cfg.stages.append(cls._parse_stage(str(name), entry, cfg.global_macros))

		# mbici-config format: stages are top-level keys like b2, b3, nb2, etc.
		stage_macros_keys = {k for k in raw if k.endswith("-macros")}
		stage_keys = []
		for key in raw:
			if key in ("platform", "test-platform", "macros", "lookaside_url",
			           "distgit_rpm_url", "distgit_module_url", "distgit_branch",
			           "cache_dir", "phases"):
				continue
			if key in stage_macros_keys:
				continue
			value = raw[key]
			if isinstance(value, list) and all(isinstance(item, str) for item in value):
				stage_keys.append(key)

		if stage_keys and not cfg.stages:
			for key in stage_keys:
				macros_key = f"{key}-macros"
				stage_macros = raw.get(macros_key, {})
				merged_macros = {**cfg.global_macros, **stage_macros}
				cfg.stages.append(StageConfig(
					name = key,
					components = raw[key],
					macros = merged_macros,
				))

		cls._check_stage_names(cfg.stages)
		return cfg

	@staticmethod
	def _parse_stage(name: str, entry: Any, global_macros: dict[str, str]) -> StageConfig:
		if isinstance(entry, list):
			entry = {"components": entry}
		if not isinstance(entry, dict) or not isinstance(entry.get("components"), list):
			raise ValueError(
				f"phases: stage {name!r} must be a list of components or a mapping with "
				f"'components' and optional 'macros'"
			)
		unknown = sorted(set(entry) - {"components", "macros"})
		if unknown:
			raise ValueError(f"phases: stage {name!r} has unknown keys: {', '.join(unknown)}")
		return StageConfig(
			name = name,
			components = entry["components"],
			macros = {**global_macros, **entry.get("macros", {})},
		)

	@staticmethod
	def _check_stage_names(stages: list[StageConfig]) -> None:
		seen: set[str] = set()
		for stage in stages:
			if not STAGE_NAME_RE.match(stage.name):
				raise ValueError(f"invalid stage name {stage.name!r}: use letters, digits, '.', '_', '+' and '-'")
			if stage.name in RESERVED_STAGE_NAMES:
				raise ValueError(f"stage name {stage.name!r} is reserved")
			if stage.name in seen:
				raise ValueError(f"duplicate stage name {stage.name!r}")
			seen.add(stage.name)

	def all_components(self) -> list[str]:
		"""Return a flat list of all components across all stages."""
		result: list[str] = []
		seen: set[str] = set()
		for stage in self.stages:
			for comp in stage.components:
				if comp not in seen:
					result.append(comp)
					seen.add(comp)
		return result

	def stage_names(self) -> list[str]:
		return [s.name for s in self.stages]

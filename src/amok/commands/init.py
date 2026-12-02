import argparse
import logging
import os
import platform
import shutil

from dataclasses import dataclass
from typing import override
from ruamel.yaml import YAML

from amok.commands import Command
from amok.runners.mock import resolve_mock_config

@dataclass
class Template():
	lookaside_url: str = ""
	distgit_rpm_url: str = ""
	distgit_module_url: str = ""
	distgit_branch: str = "HEAD"
	mock_config: str | None = None

def get_template(name: str, version: str | None) -> Template:
	if name != "fedora":
		raise RuntimeError(f"unknown template {name!r}, available: fedora")
	version = version or "rawhide"
	if version != "rawhide" and not version.isdigit():
		raise RuntimeError(f"invalid Fedora version {version!r}, expected a number or 'rawhide'")
	mock_config = f"fedora-{version}-{platform.machine()}"
	resolve_mock_config(mock_config)
	return Template(
		lookaside_url = "https://src.fedoraproject.org/lookaside/pkgs",
		distgit_rpm_url = "https://src.fedoraproject.org/rpms",
		distgit_module_url = "https://src.fedoraproject.org/modules",
		distgit_branch = "rawhide" if version == "rawhide" else f"f{version}",
		mock_config = mock_config,
	)

class Init_command(Command, name = "init"):
	@override
	@staticmethod
	def setup(subparser: argparse.ArgumentParser) -> None:
		subparser.add_argument(
			"-t", "--template",
			default = None,
			help = "Template to initialize from: fedora (Rawhide) or fedora:<version>",
		)
		subparser.add_argument(
			"-f", "--force",
			action = "store_true",
			help = "Delete and re-initialize an existing workspace",
		)

	@override
	def execute(self) -> None:
		workspace = self.args.workspace
		config_file = workspace / "amok.yaml"
		if workspace.exists() and not workspace.is_dir():
			raise SystemExit(f"amok: {workspace} exists and is not a directory")

		if self.args.template is None:
			template = Template()
		else:
			template_os, _, template_version = self.args.template.partition(":")
			try:
				template = get_template(template_os, template_version or None)
			except RuntimeError as e:
				raise SystemExit(f"amok: {e}")

		# Only delete directories that are amok workspaces, never an arbitrary -w target.
		if config_file.exists():
			if not self.args.force:
				raise SystemExit(f"amok: {workspace} is already initialized, use -f to re-initialize it")
			logging.info("deleting workspace %s", workspace)
			shutil.rmtree(workspace)

		os.makedirs(workspace, exist_ok = True)
		with open(config_file, "w") as ostream:
			yaml = YAML(typ = "safe", pure = True)
			yaml.default_flow_style = False
			yaml.sort_base_mapping_type_on_output = False
			yaml.dump({
				"lookaside_url": template.lookaside_url,
				"distgit_rpm_url": template.distgit_rpm_url,
				"distgit_module_url": template.distgit_module_url,
				"distgit_branch": template.distgit_branch,
				"platform": {
					"mock_config": template.mock_config,
				},
				"phases": {},
			}, ostream)
		for subdir in ("rpms", "modules", "tests", "target"):
			os.makedirs(workspace / subdir, exist_ok = True)
		logging.info("initialized workspace %s", workspace)

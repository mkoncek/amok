import logging

from typing import override
from ruamel.yaml import YAML

from amok.commands import Command
from amok.config import Config


class Plan_command(Command, name = "plan"):
	"""Compile amok.yaml into a summary of the build plan."""

	@override
	def execute(self) -> None:
		config = Config.load(self.args.workspace / "amok.yaml")
		plan = {
			"platform": {
				"mock_config": config.platform.mock_config,
			},
			"stages": [
				{
					"name": stage.name,
					"components": stage.components,
					"macros": stage.macros,
				}
				for stage in config.stages
			],
			"total_components": len(config.all_components()),
		}
		plan_file = self.args.workspace / "target" / "plan.yaml"
		logging.info("writing build plan to %s", plan_file)
		with open(plan_file, "w") as ostream:
			yaml = YAML(typ = "safe", pure = True)
			yaml.default_flow_style = False
			yaml.sort_base_mapping_type_on_output = False
			yaml.dump(plan, ostream)
		logging.info("plan: %d stages, %d total components",
			len(config.stages), len(config.all_components())
		)

#!/usr/bin/python3

import argparse
import os
import sys
import logging

from pathlib import Path

import amok
import amok.commands
import amok.commands.init
import amok.commands.plan
import amok.commands.build
import amok.commands.report
import amok.commands.list_components
import amok.commands.git

VERSION = "0.0.1"

if __name__ == '__main__':
	arg_parser = argparse.ArgumentParser(
		prog = "amok",
		description = "Run a sequence of Mock builds",
	)
	arg_parser.add_argument("-v", "--version", action = "version", version = VERSION)
	arg_parser.add_argument("-d", "--debug", action = "store_true")
	arg_parser.add_argument("-w", "--workspace", type = Path)
	arg_parser.add_argument(
		"-c", "--cache-dir", type = Path,
		help = f"Shared lookaside cache (default: cache_dir in amok.yaml, else {amok.DEFAULT_CACHE_DIR})",
	)

	subparsers = arg_parser.add_subparsers(dest = "command")
	for name, cmd_class in amok.commands.Command.registry().items():
		sub = subparsers.add_parser(name)
		cmd_class.setup(sub)
		sub.set_defaults(command_class = cmd_class)
	args = arg_parser.parse_args()

	if args.debug:
		logging.basicConfig(level = logging.DEBUG, format = "%(levelname)s: %(message)s")
	else:
		logging.basicConfig(level = logging.INFO, format = "%(levelname)s: %(message)s")
	logging.debug("Amok version: %s", VERSION)

	if args.workspace is None:
		args.workspace = amok.DEFAULT_WORKSPACE_DIR
	elif not args.workspace.is_absolute():
		args.workspace = amok.DEFAULT_WORKSPACE_DIR / args.workspace

	if hasattr(args, "command_class"):
		cmd = args.command_class(args)
		cmd.execute()
	else:
		logging.error("no command specified")
		arg_parser.print_help()
		sys.exit(1)

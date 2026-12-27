#!/usr/bin/env python3
import argparse
import subprocess
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from boxprint import box_top, box_bottom, box_line


def main():
    parser = argparse.ArgumentParser(
        description="Run a command and print its combined stdout+stderr after it finishes.",
        usage="capture [-o FILE] [-f] <command> [args...]",
        epilog="Use -of FILE to save output and overwrite an existing file. Commands run in an interactive zsh shell.",
    )
    parser.add_argument("-o", "--output", type=Path, help="save output to FILE instead of printing", metavar="FILE")
    parser.add_argument("-f", "--force", action="store_true", help="overwrite the output file")
    parser.add_argument("-of", "-fo", type=Path, dest="force_output", help="save output and overwrite FILE", metavar="FILE")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="command to run")
    args = parser.parse_args()

    if args.command and args.command[0] == "--":
        args.command.pop(0)
    if not args.command:
        parser.error("a command is required")
    if args.output is not None and args.force_output is not None:
        parser.error("use either -o or -of")
    output_file = args.force_output if args.force_output is not None else args.output
    force = args.force or args.force_output is not None
    if force and output_file is None:
        parser.error("-f requires -o FILE")

    cmd_str = " ".join(args.command)
    try:
        if output_file is None:
            result = subprocess.run(
                ["zsh", "-i", "-c", cmd_str],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            sys.stdout.buffer.write(result.stdout)
            sys.stdout.buffer.flush()
        else:
            # Exclusive creation protects existing files unless overwrite was requested.
            with output_file.open("wb" if force else "xb") as output:
                result = subprocess.run(
                    ["zsh", "-i", "-c", cmd_str],
                    stdout=output,
                    stderr=subprocess.STDOUT,
                )
            box_top()
            box_line(f"   Output saved to '{output_file}' ({output_file.stat().st_size} bytes)")
            box_bottom()
    except FileExistsError:
        parser.exit(1, f"capture: '{output_file}' already exists; use -of to overwrite\n")
    except OSError as error:
        parser.exit(1, f"capture: {error}\n")

    sys.exit(result.returncode)


if __name__ == "__main__":
    main()

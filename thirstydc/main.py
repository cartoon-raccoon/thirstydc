"""
Subcommands:

`run`: Generates the input files, runs OpenDC, and then postprocesses the results.

For every combination of workload, host count and region, this:
1. writes input/topologies/<workload>/<hosts>/<region>.json and
   input/experiments/<workload>/<hosts>/<region>.json,
2. runs OpenDC, which writes to
   output/<workload>/<hosts>/<region>/<workload>-<hosts>-<region>/raw-output/0/seed=0/,
3. post-processes that run directory.

With no other arguments, `run` uses the default setup of the STEAM paper for each
workload (Table II): surf on 277 hosts in NL, marconi on 972 hosts in IT and
borg on 1534 hosts in US-NY-NYIS.

Experiments run one after another, because each of them is extremely RAM-intensive.

Examples:
    python thirstydc.py run
    python thirstydc.py run --workloads surf
    python thirstydc.py run --workloads surf --hosts 200 277 --regions NL DE
    python thirstydc.py run --workloads surf --temp 30 --humidity 0.4

`sweep`: Sweeps the model over a range of temperatures and a defined number of steps.

Example:
    python thirstydc.py sweep -n 20 -e 1000 -t 10,35 -r 0.3,0.9
"""

import argparse
from pathlib import Path

from . import config
from . import model
from .config import (
    DEFAULT_RH,
    DEFAULT_TEMP_C,
    DEFAULT_EXECUTABLE,
    OUTPUT_DIR,
    WORKLOADS,
)
from .workload import Params, Workload, WorkloadName
from .sweep import Sweep


def fraction(value: str) -> float:
    """argparse type for a number from 0.0 to 1.0."""
    try:
        result = config.fraction(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{e}")
    return result


def temperature(value: str) -> float:
    """argparse type for a temperature from -20 to +50 deg C."""
    try:
        result = config.temperature(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{e}")
    return result


def positive_int(value: str) -> int:
    """argparse type for a whole number of 1 or more."""
    try:
        result = config.positive_int(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{e}")
    return result


def positive_float(value: str) -> float:
    """argparse type for a finite number greater than 0."""
    try:
        result = config.positive_float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{e}")
    return result


def valuerange(parse_one):
    """Return an argparse type for a 'start,end' pair, where parse_one checks each value."""
    def parse(value: str) -> tuple:
        parts = value.split(",")
        if len(parts) != 2:
            raise argparse.ArgumentTypeError(f"{value!r} is not a start,end pair")
        tup = tuple(parse_one(part.strip()) for part in parts)
        if tup[0] >= tup[1]:
            raise argparse.ArgumentTypeError(f"{tup[0]} cannot be greater than or equal to {tup[1]}")
        return tup
    
    return parse


def cmd_run(args):
    """Generate the inputs, run OpenDC and post-process each run."""
    params = Params(args.temp, args.humidity)

    workloads = [
        Workload(WorkloadName(name), args.hosts, args.regions, params)
        for name in args.workloads
    ]

    for workload in workloads:
        workload.run(args.opendc)


def cmd_sweep(args):
    """Sweep the water model and export the results to output/sweep.parquet"""

    sweep = Sweep(args.energy, args.temp, args.humidity, args.steps)

    if args.min:
        sweep.min_run()

    sweep.run()
    sweep.write_to_file()


def construct_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="generate inputs, run OpenDC and post-process each run")
    run_parser.add_argument("-W", "--workloads", nargs="+", choices=WORKLOADS, default=list(WORKLOADS))
    run_parser.add_argument("-H", "--hosts", nargs="+", type=int, help="host counts (default: per-workload value from the paper)")
    run_parser.add_argument("-G", "--regions", nargs="+", help="carbon regions (default: per-workload region from the paper)")
    run_parser.add_argument("-e", "--opendc", default=DEFAULT_EXECUTABLE, help="OpenDC executable")
    run_parser.add_argument("-t", "--temp", type=float, default=DEFAULT_TEMP_C,
                            help=f"constant dry-bulb temperature in deg C (default: {DEFAULT_TEMP_C})")
    run_parser.add_argument("-r", "--humidity", type=fraction, default=DEFAULT_RH,
                            help=f"constant relative humidity, 0.0 to 1.0 (default: {DEFAULT_RH})")
    run_parser.set_defaults(func=cmd_run)

    sweep_parser = subparsers.add_parser("sweep", help="sweep the water model over temperature and humidity")
    sweep_parser.add_argument("-n", "--steps", type=positive_int, required=True,
                              help="number of steps in each sweep")
    sweep_parser.add_argument("-e", "--energy", type=positive_float, required=True,
                              help="constant IT energy in kWh")
    sweep_parser.add_argument("-t", "--temp", type=valuerange(temperature), default=(-20, 50), metavar="START,END",
                              help="dry-bulb temperature range in deg C, each value -20 to +50")
    sweep_parser.add_argument("-r", "--humidity", type=valuerange(fraction), default=(0.05, 1.0), metavar="START,END",
                              help="relative humidity range, each value 0.0 to 1.0")
    sweep_parser.add_argument("-m", "--min", action="store_true",
                              help="additionally run a min sweep, defaults to just a full sweep")
    sweep_parser.set_defaults(func=cmd_sweep)

    subparsers = {}
    subparsers["run"] = run_parser
    subparsers["sweep"] = sweep_parser

    return parser, subparsers


def run():
    parser, _ = construct_parser()

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    run()

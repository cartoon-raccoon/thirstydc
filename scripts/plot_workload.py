#!/usr/bin/env python3

"""
Plots the results of workload runs.

For each combination of workload, host count and region, this loads the
postprocessed results from output/. It only does the work that is missing:
- If the postprocessed results exist, it loads them.
- Else, if the OpenDC output exists, it only postprocesses it.
- Else, it runs OpenDC first, and then postprocesses.

Use --reprocess to postprocess again, for example after a change to the model.

Plots go to plots/, one PNG per run:
- timeseries: water usage, IT energy and weather over time.
- wue: water usage effectiveness (L/kWh) against wet-bulb temperature.

Examples:
    python scripts/plot_workload.py timeseries -W surf
    python scripts/plot_workload.py wue -W surf -H 200 277 -G NL --reprocess
"""

import argparse
from pathlib import Path
import sys

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from thirstydc.config import (
    DEFAULT_EXECUTABLE,
    DEFAULT_RH,
    DEFAULT_TEMP_C,
    DEFAULT_TRACE_FILENAME,
    OUTPUT_FILEEXT,
    WORKLOADS,
)
from thirstydc.experiments import generate_name
from thirstydc.main import fraction
from thirstydc.workload import (
    Params, Workload, WorkloadName, generate, run_dir, run_opendc, run_output_dir,
)

PLOT_DIR = Path("./plots")
FILEEXT = ".png"

# categorical colours, checked for colour-blind separation on a white background
COLOUR_1 = "#257de0"  # blue
COLOUR_2 = "#f47230"  # orange
COLOUR_3 = "#7b2d8e"  # purple


def load_results(workload: Workload, hosts: int, region: str,
                 opendc: str, reprocess: bool) -> pd.DataFrame:
    """Return the postprocessed results of one run. Only do the work that is missing."""
    name = workload.name.value

    try:
        run = run_output_dir(name, hosts, region)
    except FileNotFoundError:
        print(f"No OpenDC output for {generate_name(name, hosts, region)}, starting OpenDC", flush=True)
        experiment = generate(name, hosts, region)
        run_opendc(experiment, run_dir(name, hosts, region), opendc)
        run = run_output_dir(name, hosts, region)
        # new OpenDC output always needs postprocessing
        reprocess = True

    results_file = run / (DEFAULT_TRACE_FILENAME + OUTPUT_FILEEXT)
    if reprocess or not results_file.exists():
        workload.postprocess(hosts, region)

    return pd.read_parquet(results_file)


def check_columns(results: pd.DataFrame, columns: list[str], label: str):
    """Stop with a clear message if the results come from an older model."""
    missing = [c for c in columns if c not in results.columns]
    if missing:
        raise SystemExit(
            f"{label}: the results have no column(s) {', '.join(missing)}. "
            "They may come from an older model. Run again with --reprocess."
        )


def plot_timeseries(results: pd.DataFrame, title: str, path: Path):
    """
    Plot water usage, IT energy and weather over time, as three rows that share the time axis.

    This shows whether the water use follows the load or the weather.
    """
    time = results["time"]

    fig, (ax_water, ax_energy, ax_weather) = plt.subplots(
        3, 1, sharex=True, figsize=(10, 8), layout="constrained"
    )

    # currently we use the (noisier) per-timestep water consumption as the primary plot.
    water = results.set_index("time")["total_water"]
    ax_water.plot(time, water.rolling("24h").mean().to_numpy(), color=COLOUR_1, linewidth=0.5,
                  alpha=0.4, label="24 h rolling mean")
    ax_water.plot(time, water.to_numpy(), color=COLOUR_1, linewidth=1,
                  label="Per timestep")
    ax_water.set_ylabel("Water Usage (L)")
    ax_water.legend(loc="upper left")

    # energy: split into CPU and GPU if the topology has GPUs
    if results["gpu_energy"].gt(0).any():
        ax_energy.stackplot(time, results["cpu_energy"], results["gpu_energy"],
                            colors=[COLOUR_1, COLOUR_2], labels=["CPU", "GPU"], linewidth=0)
        ax_energy.legend(loc="upper left")
    else:
        ax_energy.plot(time, results["energy"], color=COLOUR_1, linewidth=1)
    ax_energy.set_ylabel("IT Energy (kWh)")

    # weather: shade the timesteps where the economizer replaces the chiller
    ax_weather.fill_between(time, 0, 1, where=results["economizer"].astype(bool),
                            transform=ax_weather.get_xaxis_transform(),
                            color="0.5", alpha=0.15, linewidth=0, label="Economizer on")
    ax_weather.plot(time, results["t_dry"], color=COLOUR_1, linewidth=1, label="Dry bulb")
    ax_weather.plot(time, results["t_wet"], color=COLOUR_2, linewidth=1, label="Wet bulb")
    ax_weather.set_ylabel("Temperature ($^\\circ$C)")
    ax_weather.set_xlabel("Time (UTC)")
    ax_weather.legend(loc="upper left")

    for ax in (ax_water, ax_energy, ax_weather):
        ax.grid(alpha=0.3)

    # the default date labels overlap at the ends of the axis
    locator = mdates.AutoDateLocator()
    ax_weather.xaxis.set_major_locator(locator)
    ax_weather.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))

    fig.suptitle(title)
    fig.savefig(path, dpi=200, transparent=False)
    plt.close(fig)


def plot_wue(results: pd.DataFrame, title: str, path: Path):
    """
    Plot the water usage effectiveness (WUE) of each timestep against the wet-bulb temperature.

    WUE removes the size of the load, so the spread of the points comes from the weather
    and from the CPU/GPU mix of the load.
    """
    # a timestep with no energy has no WUE
    data = results[results["energy"] > 0]
    wue = data["total_water"] / data["energy"]
    econ = data["economizer"].astype(bool)

    fig, ax = plt.subplots(figsize=(7, 5), layout="constrained")

    # marker shape as well as colour, so the two groups do not depend on colour alone
    groups = [
        (False, COLOUR_1, "o", "Chiller on"),
        (True, COLOUR_2, "^", "Economizer on"),
    ]
    for on, colour, marker, label in groups:
        mask = econ == on
        if mask.any():
            ax.scatter(data.loc[mask, "t_wet"], wue[mask], s=12, color=colour, marker=marker,
                       alpha=0.5, linewidths=0, label=label)

    ax.set_xlabel("Wet-Bulb Temperature ($^\\circ$C)")
    ax.set_ylabel("WUE (L/kWh)")
    ax.grid(alpha=0.3)
    ax.legend(loc="upper left")

    fig.suptitle(title)
    fig.savefig(path, dpi=200, transparent=False)
    plt.close(fig)


def plot_wue_range(runs: dict[str, pd.DataFrame], title: str, path: Path):
    """Plot the WUE range (min to max) of each cooling mode, one bar per run, with the overlap of the two ranges."""
    fig, ax = plt.subplots(figsize=(7, 1 + len(runs)), layout="constrained")

    for i, (label, results) in enumerate(runs.items()):
        data = results[results["energy"] > 0]
        wue = (data["total_water"] / data["energy"]).groupby(data["economizer"].astype(bool))
        (c0, e0), (c1, e1) = wue.min(), wue.max()
        lo, hi = max(c0, e0), min(c1, e1)
        ax.barh(label, e1 - e0, left=e0, color=COLOUR_2, label=None if i else "Economizer")
        ax.barh(label, c1 - c0, left=c0, color=COLOUR_1, label=None if i else "Chiller")
        ax.barh(label, max(hi - lo, 0), left=lo, color=COLOUR_3, label=None if i else "Overlap")

    ax.invert_yaxis()
    ax.set_xlim(left=0)
    ax.set_xlabel("WUE (L/kWh)")
    ax.grid(axis="x", alpha=0.3)
    ax.set_axisbelow(True)
    handles, labels = ax.get_legend_handles_labels()
    ax.legend([handles[i] for i in (0, 2, 1)], [labels[i] for i in (0, 2, 1)],
              loc="lower left", bbox_to_anchor=(0, 1), ncols=3, frameon=False)

    fig.suptitle(title)
    fig.savefig(path, dpi=200, transparent=False)
    plt.close(fig)


# plot name: (plot function, columns that it reads)
PLOTS = {
    "timeseries": (plot_timeseries, ["time", "total_water", "energy", "cpu_energy",
                                     "gpu_energy", "t_dry", "t_wet", "economizer"]),
    "wue": (plot_wue, ["total_water", "energy", "t_wet", "economizer"]),
    "wue_range": (plot_wue_range, ["total_water", "energy", "economizer"]),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)

    parser.add_argument("plot", choices=list(PLOTS), help="the plot to make")
    # required, because a missing run starts OpenDC, and each run uses a lot of RAM
    parser.add_argument("-W", "--workloads", nargs="+", choices=WORKLOADS, required=True)
    parser.add_argument("-H", "--hosts", nargs="+", type=int,
                        help="host counts (default: per-workload value from the paper)")
    parser.add_argument("-G", "--regions", nargs="+",
                        help="carbon regions (default: per-workload region from the paper)")
    parser.add_argument("-e", "--opendc", default=DEFAULT_EXECUTABLE,
                        help="OpenDC executable, only used if a run is missing")
    parser.add_argument("-t", "--temp", type=float, default=DEFAULT_TEMP_C,
                        help="constant dry-bulb temperature in deg C, only used when postprocessing "
                             f"(default: {DEFAULT_TEMP_C})")
    parser.add_argument("-r", "--humidity", type=fraction, default=DEFAULT_RH,
                        help="constant relative humidity, 0.0 to 1.0, only used when postprocessing "
                             f"(default: {DEFAULT_RH})")
    parser.add_argument("--reprocess", action="store_true",
                        help="postprocess the OpenDC output again, even if results exist")

    args = parser.parse_args()

    plot, columns = PLOTS[args.plot]
    params = Params(args.temp, args.humidity)
    PLOT_DIR.mkdir(exist_ok=True)
    runs = {}

    for name in args.workloads:
        workload = Workload(WorkloadName(name), args.hosts, args.regions, params)

        # FIXME: the weather does not depend on the region. process_results picks the
        # weather file by workload name only (see weather_file in thirstydc/parquet.py).
        # So all regions of one workload get the same weather, and their plots differ
        # only in load.
        for hosts in workload.hosts:
            for region in workload.regions:
                label = generate_name(name, hosts, region)

                results = load_results(workload, hosts, region, args.opendc, args.reprocess)
                check_columns(results, columns, label)

                if args.plot == "wue_range":
                    runs[name] = results
                    continue

                path = PLOT_DIR / f"{args.plot}_{label}{FILEEXT}"
                plot(results, f"{name} — {hosts} hosts — {region}", path)
                print(f"Plot written to {path}")

    if runs:
        path = PLOT_DIR / f"wue_range_{'_'.join(args.workloads)}{FILEEXT}"
        plot(runs, "WUE Ranges by Cooling Mode", path)


if __name__ == "__main__":
    main()
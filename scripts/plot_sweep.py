#!/usr/bin/env python3

"""
Runs a full model sweep as well as a min-sweep, and then generates plots for each.

Creates a new directory `plots/` if needed, and then outputs visualizations to it.
For each sweep type, a different plot is outputted:
- A full sweep gets a contour plot per model output variable, for a total of three.
- Min sweeps get two line graphs for each axis, with all three model output variables sharing one plot.
"""

import argparse
import matplotlib.pyplot as plt
from pathlib import Path
import pandas as pd
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from thirstydc.sweep import Sweep, CoolingSweep
from thirstydc.main import (
    valuerange, temperature, fraction, positive_float, positive_int
)

def contour_title(variable):
    match variable:
        case "water_use":
            return "Water Usage against Temperature and Relative Humidity"
        case "latent_frac":
            return "Latent Heat Fraction against Temperature and Relative Humidity"
        case "t_exit":
            return "Exit Temperature against Temperature and Relative Humidity"


def contour_cbar_label(variable):
    match variable:
        case "water_use":
            return "Water Usage (L)"
        case "latent_frac":
            return "Latent Heat Fraction"
        case "t_exit":
            return "Exit Air Temperature ($^\\circ$C)"


def generate_contours(sweep: Sweep, filename=None):
    """Generate a contour plot for each variable outputted by the model."""
    assert sweep.has_run(), "Sweep has not run, cannot generate contour"

    fileext = ".png"

    output_dir = Path("./plots")
    output_dir.mkdir(exist_ok=True)

    for variable in ["water_use", "latent_frac", "t_exit"]:
        name = filename or "contour_" + sweep.name()
        output_filename = name + "_" + variable + fileext
        output_path = output_dir / output_filename
        generate_single_contour(sweep.get_data(), output_path, variable)


def generate_single_contour(data: pd.DataFrame, file, variable):
    """Generate a filled contour plot of one model output variable."""

    grid = data.pivot(index="rh", columns="t_dry", values=variable)

    x = grid.columns.to_numpy()   # dry-bulb temperatures
    y = grid.index.to_numpy()     # relative humidities
    z = grid.to_numpy()           # shape (len(y), len(x))

    fig, ax = plt.subplots(layout="constrained")

    cs = ax.contourf(x, y, z, levels=20, cmap="viridis")
    ax.set_title(contour_title(variable))
    ax.set_xlabel("Dry-Bulb Temperature ($^\\circ$C)")
    ax.set_ylabel("Relative Humidity")

    cbar = fig.colorbar(cs)
    cbar.ax.set_ylabel(contour_cbar_label(variable))

    fig.savefig(file, dpi=200, transparent=False)
    plt.close(fig)


def generate_lineplots(sweep: Sweep, filename=None):
    """
    Generate a line plot from the min-sweep data.

    This generates a single PNG from the full Sweep. It is a 3 row, 2 column grid;
    rows are the output variables of the model, columns are the independent variable being swept.

    Each row shares the same x-axis, and each column the same y-axis.
    """

    temp_df, rh_df = sweep.get_min_data()

    fileext = ".png"

    output_dir = Path("./plots")
    output_dir.mkdir(exist_ok=True)

    name = filename or sweep.name(min=True) # var=None, both sweeps will be in the same png
    output_filename = name + fileext
    output_path = output_dir / output_filename

    # one row per output variable: (column, y-axis label)
    rows = [
        ("water_use",   "Water Usage (L)"),
        ("latent_frac", "Latent Heat Fraction"),
        ("t_exit",      "Exit Air Temperature ($^\\circ$ C)"),
    ]
    # one column per sweep run: (data, x column, x-axis label)
    cols = [
        (temp_df, "t_dry", "Dry-Bulb Temperature ($^\\circ$ C)"),
        (rh_df,   "rh",    "Relative Humidity"),
    ]

    fig, axes = plt.subplots(
        len(rows), len(cols),
        sharex="col", sharey="row",
        figsize=(9, 9), layout="constrained"
    )

    for i, (y_col, y_label) in enumerate(rows):
        for j, (data, x_col, x_label) in enumerate(cols):
            ax = axes[i, j]
            ax.plot(data[x_col], data[y_col])
            ax.grid(alpha=0.3)

            # shared axes only need labels on the outer edge
            if i == len(rows) - 1:
                ax.set_xlabel(x_label)
            if j == 0:
                ax.set_ylabel(y_label)

    # show the value each run holds constant
    axes[0, 0].set_title(f"RH held at {temp_df['rh'].iloc[0]:.2f}")
    axes[0, 1].set_title(f"Temperature held at {rh_df['t_dry'].iloc[0]:.1f}$^\\circ$C")

    fig.suptitle("Model Outputs, One Variable at a Time")
    fig.savefig(output_path, dpi=200, transparent=False)
    plt.close(fig)


def generate_cooling_contour(sweep: CoolingSweep, filename=None):
    fileext = ".png"

    output_dir = Path("./plots")
    output_dir.mkdir(exist_ok=True)

    name = filename or "contour_" + sweep.name()
    output_path = output_dir / (name + fileext)

    data = sweep.get_data()
    data = data.assign(air_pct=data["air_energy"] / sweep.e_it * 100)
    grid = data.pivot(index="air_pct", columns="t_dry", values="water_use")

    x = grid.columns.to_numpy() # dry-bulb temp
    y = grid.index.to_numpy() # share of air cooled energy
    z = grid.to_numpy() # shape len y, len x

    fig, ax = plt.subplots(layout="constrained")

    cs = ax.contourf(x, y, z, levels=20, cmap="viridis")
    ax.set_xlabel("Dry-Bulb Temperature (C degrees)")
    ax.set_ylabel("IT Energy on Air-Cooled Hardware (%)")

    cbar = fig.colorbar(cs)
    cbar.ax.set_ylabel("Water Usage (L)")

    fig.savefig(output_path, dpi=200, transparent=False)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)

    parser.add_argument("-n", "--steps", type=positive_int, default=100,
                        help="number of steps to use in the sweep (default 100)")
    parser.add_argument("-e", "--energy", type=positive_float, default=100.0,
                        help="energy to use in kWh (default 100)")
    parser.add_argument("-t", "--temp-range", type=valuerange(temperature), default=(-20, 50), metavar="START,END",
                        help="dry-bulb temperature range in deg C (default -20-50C)")
    parser.add_argument("-r", "--humidity-range", type=valuerange(fraction), default=(0.05, 0.99), metavar="START,END",
                        help="relative humidity as a fraction (default 0.0-1.0)")
    parser.add_argument("-R", "--humidity", type=fraction, default=None,
                        help="fixed humidity for the cooling sweep")
    parser.add_argument("-m", "--mode", type=str, default=None,
                            help="tower cooling mode")

    args = parser.parse_args()

    sweep = Sweep(args.energy, args.temp_range, args.humidity_range, args.steps)

    sweep.run()
    sweep.min_run()

    sweep.write_to_file()

    coolingsweep = CoolingSweep(args.energy, args.steps, rh=args.humidity, mode=args.mode, temp_range=args.temp_range)

    coolingsweep.run()

    coolingsweep.write_to_file()

    generate_contours(sweep)
    generate_lineplots(sweep)
    generate_cooling_contour(coolingsweep)

if __name__ == "__main__":
    main()
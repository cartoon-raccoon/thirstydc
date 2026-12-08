import pyarrow.parquet as pq
import pandas as pd

from pathlib import Path

from .config import WEATHER_DIR, cpu_cooling_model, gpu_cooling_model, tower_mode
from . import model


def _pivot(samples: pd.DataFrame, column: str) -> pd.DataFrame:
    """Pivot one column of host.parquet into a table indexed on timestamp, with one column per host."""
    return samples.pivot(index="timestamp", columns="host_id", values=column).sort_index()


def process_results(workload: str, run: Path, db_temp, rh, f_dry: float) -> pd.DataFrame:
    """
    Processes OpenDC's output for that run, combining in weather data (if present), and returning
    the results in a single DataFrame.

    Each host's energy is split into a CPU part and a GPU part. Each part goes through the cooling model
    set in the `cooling` section of the config file. The towers then run as set by `models.tower-mode`.

    The DataFrame is indexed on timestamp, and has the following columns:
    - time (in pd.DateTime format): the timestamp.
    - one column per host, pulled from host.parquet and meta/host.parquet. Each column contains the
    water usage for that host, calculated from its power draw.
    - total_water: total water usage in L, summed from all hosts.
    - latent_frac, t_exit: the latent heat fraction (usually 0.0-1.0) and exit air temperature (in C)
    of the tower. In split mode, there is one pair per tower, named with the tower as a suffix,
    for example latent_frac_air and t_exit_liquid.
    - energy: total IT energy in kWh.
    - cpu_energy, gpu_energy: the CPU and GPU parts of the IT energy in kWh.
    - tower_heat: heat sent to the towers in kWh.
    - cooling_energy: energy used by the cooling system in kWh (fans, pumps, chiller).
    - economizer: True where the air cooling economizer replaces the chiller.
    - dry_frac: share of the liquid loop's heat removed by the dry cooler. Only present if liquid cooling is used.
    - t_dry: the dry bulb temperature in C.
    - t_wet: the web bulb temperature in C.
    - rh: relative humidity, 0.0-1.0.
    """
    names = (
        pd.read_parquet(run / "meta" / "host.parquet")
        .set_index("host_id")["host_name"]
    )
    start_ms = pd.read_parquet(run / "meta" / "simulation.parquet")["start_time"].iloc[0]

    host_file = run / "host.parquet"
    # topologies with GPUs have one gpu_power_draw_N column per GPU package
    gpu_columns = [c for c in pq.read_schema(host_file).names if c.startswith("gpu_power_draw_")]
    samples = pd.read_parquet(
        host_file, columns=["timestamp", "host_id", "energy_usage", "power_draw", *gpu_columns]
    )

    weather_file = WEATHER_DIR / (workload + ".parquet")

    # energy_usage is cumulative, in J, since the start of the simulation.
    cumulative = _pivot(samples, "energy_usage").ffill().fillna(0.0).astype("float64")
    # Energy per timestep in kWh. The first timestep starts at 0 J.
    energy_kwh = cumulative.diff().fillna(cumulative) / 3.6e6

    # host.parquet has GPU power, but no GPU energy. So split each host's energy by the GPU's share of
    # its power draw at that sample. power_draw includes the GPU, so the share is between 0.0 and 1.0.
    # A host with no power draw gives 0 / 0, so fill that with 0.
    if gpu_columns:
        samples["gpu_power_draw"] = samples[gpu_columns].sum(axis=1)
        gpu_share = (_pivot(samples, "gpu_power_draw") / _pivot(samples, "power_draw")).fillna(0.0)
        gpu_kwh = energy_kwh * gpu_share
    else:
        gpu_kwh = energy_kwh * 0.0
    cpu_kwh = energy_kwh - gpu_kwh

    # OpenDC timestamps are ms since the simulation start; make them absolute UTC times.
    time = pd.to_datetime(start_ms + energy_kwh.index, unit="ms", utc=True).rename("time")
    energy_kwh.index = cpu_kwh.index = gpu_kwh.index = time

    # if weather file exists, use that, otherwise fallback to provided constant db_temp and rh
    if weather_file.exists():
        print(f"Found weather file {weather_file.relative_to(weather_file.parent)} for workload {workload}")
        weather = pd.read_parquet(weather_file).set_index("time")
        weather = weather.reindex(time, method="ffill", tolerance=pd.Timedelta("1h"))
        db_temp = weather["temperature_2m"]
        rh = weather["relative_humidity_2m"] / 100.0

    towers, cooling_energy, diagnostics = model.COOLING[cpu_cooling_model()](cpu_kwh, db_temp, rh)
    if gpu_columns:
        gpu_towers, gpu_cooling, gpu_diag = model.COOLING[gpu_cooling_model()](gpu_kwh, db_temp, rh)
        towers = model.merge_towers(towers, gpu_towers)
        cooling_energy = cooling_energy + gpu_cooling
        # diagnostics with the same name are the same, since they only depend on the weather
        diagnostics = {**diagnostics, **gpu_diag}

    water, tower_stats = model.tower_water(towers, db_temp, rh, tower_mode(), f_dry)
    water.columns = water.columns.map(names).rename("host")

    tower_columns = {}
    for name, (latent_frac, t_exit) in tower_stats.items():
        suffix = "" if name == "combined" else f"_{name}"
        tower_columns[f"latent_frac{suffix}"] = latent_frac
        tower_columns[f"t_exit{suffix}"] = t_exit

    # total_water is summed before the weather columns are added, so it covers only the hosts.
    # assign broadcasts a scalar to the full column, and aligns a Series on the index.
    results = water.assign(
        # compulsory columns
        total_water=water.sum(axis=1, skipna=False),
        **tower_columns,
        # optional columns
        energy=energy_kwh.sum(axis=1),
        cpu_energy=cpu_kwh.sum(axis=1),
        gpu_energy=gpu_kwh.sum(axis=1),
        tower_heat=sum(heat for heat, _ in towers.values()).sum(axis=1),
        cooling_energy=cooling_energy.sum(axis=1),
        **diagnostics,
        t_dry=db_temp,
        t_wet=model.wet_bulb(db_temp, rh),
        rh=rh,
    )

    return results

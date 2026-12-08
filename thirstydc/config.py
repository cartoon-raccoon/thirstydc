"""
Shared paths and defaults for generating and running the OpenDC experiments.

The workload and carbon traces are read directly from the OpenDC-STEAM artifact,
so they are not copied into this repository. Set the STEAM_ARTIFACT environment
variable if the artifact is not next to this repository.
"""

import math
import os
from pathlib import Path
import toml
import sys

PROJECT_NAME = "thirstydc"

CONFIG_FILE = f"{PROJECT_NAME}.toml"

FALLBACK_CONFIG = "config.toml"

CURRENT_DIR = Path.cwd()

def parse_config_file() -> dict:
    config_path = Path(".") / CONFIG_FILE

    # first check locally
    if not config_path.exists():
        config_path = Path(".") / CONFIG_FILE

    # if no file could be found, fall back to a generic config name in PWD
    if not config_path.exists():
        config_path = Path(".") / FALLBACK_CONFIG

    config_dir = Path(
        os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
    ).resolve()

    # if still not found, fall back to global config: ~/.config/thirstydc.toml
    if not config_path.exists():
        config_path = config_dir / CONFIG_FILE

    # if STILL not found, fall back to the other configuration structure:
    # ~/.config/thirstydc/config.toml
    if not config_path.exists():
        config_path = config_dir / PROJECT_NAME / FALLBACK_CONFIG

    if config_path.exists():
        with open(config_path, "r") as f:
            return toml.load(f)
    else:
        # return an empty dict to defaults can be supplied through get calls
        return {}

CONFIG = parse_config_file()

def steam_artifact() -> Path:
    raw = None
    if CONFIG is not None:
        raw = CONFIG.get("general", {}).get("steam-artifact", None)

    if raw is None:
        raw = os.environ.get("STEAM_ARTIFACT", CURRENT_DIR.parent / "STEAM-Artifact")

    return Path(raw)

DEFAULT_EXECUTABLE = CONFIG.get("general", {}).get("opendc-command", "opendc")

STEAM_ARTIFACT = steam_artifact().resolve()

def get_trace(trace, fallback):
    return Path(CONFIG.get("general", {}).get("traces", {}).get(trace, fallback))

WORKLOAD_TRACES = STEAM_ARTIFACT / get_trace("workload", "workload_traces")
CARBON_TRACES = STEAM_ARTIFACT / get_trace("carbon", "carbon_traces")

# Generated files. Both directories are git-ignored and created on demand.
INPUT_DIR = Path("./input")
OUTPUT_DIR = Path("./output")

TOPOLOGY_DIR = INPUT_DIR / "topologies"
EXPERIMENT_DIR = INPUT_DIR / "experiments"
WEATHER_DIR = INPUT_DIR / "weather"

WORKLOADS = ("surf", "marconi", "borg")

# Default datacenter per workload (STEAM paper, Table II), and the carbon region
# that the STEAM artifact uses for the single-region experiments.
DEFAULT_WORKLOADS = {
    "surf": {"hosts": [277], "region": ["NL"]},
    "marconi": {"hosts": [972], "region": ["IT"]},
    "borg": {"hosts": [1534], "region": ["US-CAR-DUK"]},
}

# ThirstyDC outputs parquet files.
OUTPUT_FILEEXT = ".parquet"

DEFAULT_TRACE_FILENAME = CONFIG.get("general", {}).get("trace-filename", PROJECT_NAME)

# STEAM aligns the first task of every workload to this time, so all workloads
# use the same period of the 2021-2024 carbon traces.
SUBMISSION_TIME = "2024-03-01T00:00:00"

def fraction(value: str) -> float:
    """validation for a number from 0.0 to 1.0."""
    try:
        result = float(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a number")
    if not 0.0 <= result <= 1.0:  # also rejects nan
        raise ValueError(f"{value} is not between 0.0 and 1.0")
    return result


def temperature(value: str) -> float:
    """
    validation for a temperature from -20 to +50 deg C.

    This is the range of values the Stull (2011) formula is valid for.
    """
    try:
        result = float(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a number")
    if not -50.0 <= result <= 50.0:  # also rejects nan
        raise ValueError(f"{value} is not between -20 and +50")
    return result


def positive_int(value: str) -> int:
    """validation for a whole number of 1 or more."""
    try:
        result = int(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a whole number")
    if result < 1:
        raise ValueError(f"{value} is less than 1")
    return result


def positive_float(value: str) -> float:
    """validation for a finite number greater than 0."""
    try:
        result = float(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a number")
    if not (math.isfinite(result) and result > 0.0):
        raise ValueError(f"{value} is not a finite number greater than 0")
    return result

COOLING_MODELS = ("air", "liquid")
TOWER_MODES = ("combined", "split")

def get_choice(section, key, default, options):
    """Read a config value that must be one of `options`."""
    value = CONFIG.get(section, {}).get(key, default)
    if value not in options:
        print(f"error while parsing configuration key `{section}.{key}`: "
              f"{value!r} is not one of {', '.join(options)}")
        sys.exit(2)
    return value

def cooling_model(component, default):
    return get_choice("cooling", component, default, COOLING_MODELS)

def cpu_cooling_model():
    return cooling_model("cpu", "air")

def gpu_cooling_model():
    return cooling_model("gpu", "liquid")

def tower_mode():
    return get_choice("models", "tower-mode", "combined", TOWER_MODES)

def get_air_param(param, default, validate):
    try:
        return validate(CONFIG.get("models", {}).get("air", {}).get(param, default))
    except ValueError as e:
        print(f"error while parsing configuration key `models.air.{param}`: {e}")
        sys.exit(2)

def air_chiller_cop():
    return get_air_param("chiller-cop", 5, positive_float)

def air_water_temp():
    return get_air_param("water-temp", 15, temperature)

def air_econ_approach():
    return get_air_param("econ-approach", 3, positive_float)

def air_overhead():
    return get_air_param("overhead", 0.03, fraction)

def get_liquid_param(param, default, validate):
    try:
        return validate(CONFIG.get("models", {}).get("liquid", {}).get(param, default))
    except ValueError as e:
        print(f"error while parsing configuration key `models.liquid.{param}`: {e}")
        sys.exit(2)

def liq_capture_frac():
    return get_liquid_param("capture-frac", 0.8, fraction)

def liq_supply_temp():
    return get_liquid_param("supply-temp", 35, temperature)

def liq_loop_range():
    return get_liquid_param("loop-range", 5, positive_float)

def liq_dry_approach():
    return get_liquid_param("dry-approach", 5, positive_float)

def get_parameter(param, default, validate):
    try:
        return validate(CONFIG.get("parameters", {}).get(param, default))
    except ValueError as e:
        print(f"error while parsing configuration key `parameters.{param}`: {e}")
        sys.exit(2)

DEFAULT_TEMP_C = get_parameter("temp", 25.0, temperature)

DEFAULT_RH = get_parameter("humidity", 0.6, fraction)

DEFAULT_F_DRY = get_parameter("f-dry", 0.0, fraction)

def get_constant(const, default, validate):
    try:
        return validate(CONFIG.get("parameters", {}).get("constants", {}).get(const, default))
    except ValueError as e:
        print(f"error while parsing configuration key `parameters.constants.{const}`: {e}")
        sys.exit(2)

def h_fg():
    return get_constant("h-fg", 2.4583, positive_float)

def coc():
    return get_constant("coc", 3, positive_int)

def cp_air():
    return get_constant("cp-air", 1.006, positive_float)

def p_atm():
    return get_constant("p-atm", 1013.25, positive_float)

def approach():
    return get_constant("approach", 3.0, positive_float)

def twr_range():
    return get_constant("range", 5.6, positive_float)

def kappa():
    return get_constant("kappa", 0.5, fraction)

def t_cold_min():
    return get_constant("t-cold-min", 15, temperature)

def carbon_trace_path(region: str) -> Path:
    return CARBON_TRACES / f"{region}_2021-2024.parquet"


def workload_trace_path(workload: str) -> Path:
    return WORKLOAD_TRACES / workload

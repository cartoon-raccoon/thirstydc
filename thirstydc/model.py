import numpy as np
import pandas as pd
import copy

from . import config

AIR_CHILLER_COP = config.air_chiller_cop()
AIR_WATER_TEMP = config.air_water_temp()
AIR_ECON_APPROACH = config.air_econ_approach()
AIR_OVERHEAD = config.air_overhead()

LIQ_CAPTURE_FRAC = config.liq_capture_frac()
LIQ_SUPPLY_TEMP = config.liq_supply_temp()
LIQ_LOOP_RANGE = config.liq_loop_range()
LIQ_DRY_APPROACH = config.liq_dry_approach()

# heat of vaporization of water (in MJ/kg)
H_FG = config.h_fg()

# cycles of concentration
COC = config.coc()

# specific heat of dry air at constant pressure (in kJ/(kg*K))
CP_AIR = config.cp_air()

# atmospheric pressure (in hPa), assumed constant
P_ATM = config.p_atm()

# tower approach: how far above wet-bulb the cold water leaves the tower (in C)
APPROACH = config.approach()

# tower range: temperature drop of the water through the tower (in C)
RANGE = config.twr_range()

# where the exit air temperature sits between cold (0.0) and hot (1.0) water
KAPPA = config.kappa()

# minimum cold water temperature, held by fan cycling in cold weather (in C)
T_COLD_MIN = config.t_cold_min()  # 15 deg C


def sat_vapour_pressure(t_c):
    """Saturation vapour pressure over water (in hPa) at t_c (in deg C), Magnus formula."""
    return 6.112 * np.exp(17.62 * t_c / (243.12 + t_c))


def humidity_ratio(p_v):
    """Humidity ratio (kg water vapour per kg dry air) for vapour pressure p_v (in hPa)."""
    return 0.622 * p_v / (P_ATM - p_v)


def wet_bulb(t_c, rh):
    """
    Wet-bulb temperature (in deg C) from dry-bulb t_c (in deg C) and rh (0.0-1.0).
    Uses the formula outlined in Stull (2011). Valid for 5-99% RH and -20 to 50 deg C at sea-level pressure.
    """
    rh_pct = rh * 100
    return (t_c * np.arctan(0.151977 * np.sqrt(rh_pct + 8.313659))
            + np.arctan(t_c + rh_pct)
            - np.arctan(rh_pct - 1.676331)
            + 0.00391838 * rh_pct**1.5 * np.arctan(0.023101 * rh_pct)
            - 4.686035)


class Consts:
    """Constants used by the model."""
    def __init__(self, **constants):
        self.H_FG = constants.get("h_fg", H_FG)
        self.COC = constants.get("coc", COC)
        self.CP_AIR = constants.get("cp_air", CP_AIR)
        self.APPROACH = constants.get("approach", APPROACH)
        self.RANGE = constants.get("range", RANGE)
        self.KAPPA = constants.get("kappa", KAPPA)
        self.T_COLD_MIN = constants.get("t_cold_min", T_COLD_MIN)    

        self.AIR_CHILLER_COP = constants.get("air_chiller_cop", AIR_CHILLER_COP)
        self.AIR_WATER_TEMP = constants.get("air_water_temp", AIR_WATER_TEMP)
        self.AIR_ECON_APPROACH = constants.get("air_econ_approach", AIR_ECON_APPROACH)
        self.AIR_OVERHEAD = constants.get("air_overhead", AIR_OVERHEAD)

        self.LIQ_CAPTURE_FRAC = constants.get("liq_capture_frac", LIQ_CAPTURE_FRAC)
        self.LIQ_SUPPLY_TEMP = constants.get("liq_supply_temp", LIQ_SUPPLY_TEMP)
        self.LIQ_LOOP_RANGE = constants.get("liq_loop_range", LIQ_LOOP_RANGE)
        self.LIQ_DRY_APPROACH = constants.get("liq_dry_approach", LIQ_DRY_APPROACH)


def _scale(e, factor):
    """
    Multiply energy by a factor. If e is a per-host DataFrame and factor is a per-timestep Series,
    match the factor to the rows (the time axis), not the columns.
    """
    if isinstance(e, pd.DataFrame) and isinstance(factor, pd.Series):
        return e.mul(factor, axis=0)
    return e * factor


def _where(cond, a, b):
    """np.where, but keeps the index if cond is a Series."""
    out = np.where(cond, a, b)
    return pd.Series(out, index=cond.index) if isinstance(cond, pd.Series) else out


def air(e_it, temp, rh, consts=None):
    """
    Air cooling: server fans, a cold room, a chiller, and a cooling tower.

    When the wet bulb is low enough, the tower makes the chilled water directly
    (water-side economizer) and the chiller is off.

    Returns a tuple of:
    - towers: {"air": (tower heat in kWh, tower constants)}.
    - cooling energy in kWh: fans, pumps and the chiller.
    - diagnostics: {"economizer": True where the economizer replaces the chiller}.
    """
    c = consts or Consts()
    t_wb = wet_bulb(temp, rh)

    # coldest water the tower must make for the economizer to replace the chiller
    econ_floor = c.AIR_WATER_TEMP - c.AIR_ECON_APPROACH
    econ = t_wb + c.APPROACH <= econ_floor

    # fans and pumps add their own heat to the room
    room_heat = e_it * (1 + c.AIR_OVERHEAD)

    # with the chiller on, the tower also removes the compressor's heat
    chiller_frac = _where(econ, 0.0, 1 / c.AIR_CHILLER_COP)
    tower_heat = _scale(room_heat, 1 + chiller_frac)

    cooling_energy = e_it * c.AIR_OVERHEAD + _scale(room_heat, chiller_frac)

    # economizer: fans hold the tower at the economizer setpoint
    # chiller: fans hold the tower at the chiller's minimum condenser water temperature
    tower = copy.copy(c)
    tower.T_COLD_MIN = _where(econ, econ_floor, c.T_COLD_MIN)

    return {"air": (tower_heat, tower)}, cooling_energy, {"economizer": econ}


def liquid(e_it, temp, rh, consts=None):
    """
    Liquid cooling: cold plates on a warm water loop, a dry cooler and a cooling tower in series.
    Heat that the cold plates do not capture goes to air cooling.

    The dry cooler cools the return water as far as it can. The tower removes the rest.

    Returns a tuple of:
    - towers: {"liquid": (tower heat in kWh, tower constants), "air": (...)}.
      The "air" tower takes the heat that the cold plates do not capture.
    - cooling energy in kWh. This only covers the air part: dry cooler fans and loop pumps are not modelled.
    - diagnostics: {"dry_frac": share of the loop's heat that the dry cooler removes, "economizer": ...}.
    """
    c = consts or Consts()

    e_liq = e_it * c.LIQ_CAPTURE_FRAC
    e_air = e_it * (1 - c.LIQ_CAPTURE_FRAC)

    # share of the loop's heat that the dry cooler removes
    t_return = c.LIQ_SUPPLY_TEMP + c.LIQ_LOOP_RANGE
    t_dry_out = temp + c.LIQ_DRY_APPROACH
    f_dry = np.clip((t_return - t_dry_out) / c.LIQ_LOOP_RANGE, 0.0, 1.0)

    # the tower takes the water from the dry cooler outlet down to the loop supply temperature
    tower = copy.copy(c)
    tower.T_COLD_MIN = c.LIQ_SUPPLY_TEMP
    tower.RANGE = c.LIQ_LOOP_RANGE * (1 - f_dry)

    air_towers, air_cooling, air_diag = air(e_air, temp, rh, c)

    towers = {"liquid": (_scale(e_liq, 1 - f_dry), tower), **air_towers}

    return towers, air_cooling, {"dry_frac": f_dry, **air_diag}


# cooling models by name, as used in the `cooling` section of the config file
COOLING = {"air": air, "liquid": liquid}


def merge_towers(*towers):
    """
    Merge the tower dicts of several cooling model calls. Heat for towers with the same name is added.

    Towers with the same name have the same constants if the calls used the same weather and Consts,
    since the cooling models only change the constants based on those.
    """
    merged = {}
    for t in towers:
        for name, (heat, consts) in t.items():
            if name in merged:
                merged[name] = (merged[name][0] + heat, merged[name][1])
            else:
                merged[name] = (heat, consts)
    return merged


def tower_water(towers, temp, rh, mode):
    """
    Calculate the water usage (in L) of the towers returned by the cooling models.

    In "split" mode, each tower runs on its own. In "combined" mode, all heat goes to one shared tower.
    The shared tower must make the coldest water that any loop needs, so it uses the air tower's
    constants if there is one.

    Returns (water in L, {tower name: (latent heat fraction, exit air temperature)}).
    In "combined" mode, the only tower name is "combined".
    """
    if mode == "combined":
        heat = sum(h for h, _ in towers.values())
        consts = towers["air"][1] if "air" in towers else next(iter(towers.values()))[1]
        towers = {"combined": (heat, consts)}

    water = 0
    stats = {}
    for name, (heat, consts) in towers.items():
        w, latent_frac, t_exit = water_usage(heat, temp, rh, consts)
        water = water + w
        stats[name] = (latent_frac, t_exit)

    return water, stats


def water_usage(e_it, temp, rh, consts=None):
    """
    Given the heat sent to the tower (in kWh), ambient dry-bulb temperature (in degrees C)
    and relative humidity (0.0-1.0), calculate the water loss in L for that timestep,
    the latent heat fraction, and the tower exit air temperature (in C).
    """
    c = consts or Consts()

    # Step 1: Weather

    # dry bulb temperature
    t_db = temp
    # wet bulb temperature
    t_wb = wet_bulb(t_db, rh)

    # Step 2: Tower Temperatures

    # cold water temperature
    t_cold = np.maximum(t_wb + c.APPROACH, c.T_COLD_MIN)
    # exit air temperature
    t_exit = t_cold + c.KAPPA * c.RANGE

    # Step 3: Latent Heat Fraction

    # air-side energy balance per kg of dry air
    w_in = humidity_ratio(rh * sat_vapour_pressure(t_db))
    w_exit = humidity_ratio(sat_vapour_pressure(t_exit))
    # latent heat transfer: energy lost through evaporation.
    q_lat = c.H_FG * 1000 * (w_exit - w_in)   # kJ/kg
    # sensible heat transfer: energy lost through heat transfer to the air.
    q_sens = c.CP_AIR * (t_exit - t_db)       # kJ/kg

    # IMPORTANT: it is possible for this to rise above 1. This happens when the outside air (temp)
    # is hotter than the exit temperature, so the outside air is also being cooled by the tower.
    latent_frac = q_lat / (q_lat + q_sens)

    # Step 4: Overall Water Use

    # we need this if-else expression for the case where temp and rh are non-constant pd.Series.
    # overloaded multiplication of a pd.Series by a pd.DataFrame matches column-wise, which leads
    # to garbage data. So, we need to specify the axis to multiply on, so we have to call .mul directly.
    evap = (e_it.mul(latent_frac, axis=0)
            if isinstance(e_it, pd.DataFrame)
            else latent_frac * e_it) * (3.6 / c.H_FG)
    
    # https://h2ocooling.com/cooling-tower-blowdown-calculation/
    blowdown = evap / (c.COC - 1)
    total = evap + blowdown

    return total, latent_frac, t_exit


def sweep(e_it, temp_range, rh_range, nsteps) -> pd.DataFrame:
    """
    Perform a "full" sweep: sweep the model over every (temperature, relative humidity) pair.

    Each range is split into `nsteps` equal intervals. This gives `nsteps + 1`
    points per axis, including both ends. The model is then evaluated at every
    combination of those points, so (nsteps + 1)**2 rows in total.

    Returns a Pandas DataFrame with the following columns:

    - t_dry: the dry bulb temperature
    - rh: the relative humidity
    - water_use: the water usage as calculated by the model
    - latent_frac: the latent heat fraction as calculated by the model
    - t_exit: the exit air temperature as calculated by the model
    """

    # nsteps intervals gives nsteps + 1 evenly spaced points, both ends included
    temps = np.linspace(temp_range[0], temp_range[1], nsteps + 1)
    rhs = np.linspace(rh_range[0], rh_range[1], nsteps + 1)

    # build the coordinate space using meshgrid
    t_grid, rh_grid = np.meshgrid(temps, rhs, indexing="ij")

    # flatten the grids
    t_dry = t_grid.ravel()
    rh = rh_grid.ravel()

    water_use, latent_frac, t_exit = water_usage(e_it, t_dry, rh)

    return pd.DataFrame({
        "t_dry": t_dry,
        "rh": rh,
        "water_use": water_use,
        "latent_frac": latent_frac,
        "t_exit": t_exit,
    })


def min_sweep(e_it, temp_range, rh_range, nsteps) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Perform a "min" sweep: sweep the model over temperature and humidity separately,
    while holding the other constant.

    Each range is split into `nsteps` equal intervals. This gives `nsteps + 1`
    points per axis, including both ends. The model then does two runs:

    - varying temperature, holding humidity at the mean
    - varying humidity, holding temperature at the mean

    Returns a tuple of two Pandas DataFrames, each with the following columns:

    - t_dry: the dry bulb temperature
    - rh: the relative humidity
    - water_use: the water usage as calculated by the model
    - latent_frac: the latent heat fraction as calculated by the model
    - t_exit: the exit air temperature as calculated by the model

    The first DataFrame contains the data for the temperature run, and the second for the humidity run.
    """

    temp_mean = (temp_range[1] + temp_range[0]) / 2
    rh_mean = (rh_range[1] + rh_range[0]) / 2

    # nsteps intervals gives nsteps + 1 evenly spaced points, both ends included
    temps = np.linspace(temp_range[0], temp_range[1], nsteps + 1)
    rhs = np.linspace(rh_range[0], rh_range[1], nsteps + 1)

    water_temp, latent_frac_temp, t_exit_temp = water_usage(e_it, temps, rh_mean)
    water_rh, latent_frac_rh, t_exit_rh = water_usage(e_it, temp_mean, rhs)

    temp_df = pd.DataFrame({
        "t_dry": temps,
        "rh": np.full_like(temps, rh_mean),
        "water_use": water_temp,
        "latent_frac": latent_frac_temp,
        "t_exit": t_exit_temp,
    })

    rh_df = pd.DataFrame({
        "t_dry": np.full_like(rhs, temp_mean),
        "rh": rhs,
        "water_use": water_rh,
        "latent_frac": latent_frac_rh,
        "t_exit": t_exit_rh,
    })

    return temp_df, rh_df


def cooling_sweep(e_it, nsteps, temp=None, rh=None, mode=None):
    """
    Perform a sweep over cooling technology.

    Sweeps the model from entirely air-cooled to entirely liquid-cooled over nsteps,
    given a constant temperature and RH. The step is the share of IT energy on liquid-cooled
    hardware. Liquid-cooled hardware still sends part of its heat to air cooling (see `liquid`).

    Returns a Pandas DataFrame containing the following columns:

    - liquid_share: the share of IT energy on liquid-cooled hardware, from 0.0 to 1.0.
    - air_energy: the IT energy (in kWh) on air-cooled hardware.
    - liquid_energy: the IT energy (in kWh) on liquid-cooled hardware.
    - tower_heat: the heat (in kWh) sent to the towers.
    - cooling_energy: the energy (in kWh) used by the cooling system.
    - water_use: the water use (in L) for that step.
    - wue: the water usage effectiveness, water_use / e_it (in L/kWh).
    - pue_cooling: 1 + cooling_energy / e_it. This is a partial PUE: it only counts cooling.
    - latent_frac, t_exit: the latent heat fraction and exit air temperature of the tower.
      In split mode, one pair per tower, with the tower as a suffix (latent_frac_air, ...).
    - economizer, dry_frac: the cooling model diagnostics. These are constant, since the weather is.
    - t_dry, rh: the weather.
    """

    temp = config.DEFAULT_TEMP_C if temp is None else temp
    rh = config.DEFAULT_RH if rh is None else rh
    mode = config.tower_mode() if mode is None else mode

    # share of IT energy on liquid-cooled hardware, from 0 (all air) to 1 (all liquid)
    liquid_share = np.linspace(0.0, 1.0, nsteps + 1)
    e_liq = liquid_share * e_it
    e_air = e_it - e_liq

    air_towers, air_cooling, air_diag = air(e_air, temp, rh)
    liq_towers, liq_cooling, liq_diag = liquid(e_liq, temp, rh)
    towers = merge_towers(air_towers, liq_towers)

    water, stats = tower_water(towers, temp, rh, mode)
    cooling_energy = air_cooling + liq_cooling

    tower_columns = {}
    for name, (latent_frac, t_exit) in stats.items():
        suffix = "" if name == "combined" else f"_{name}"
        tower_columns[f"latent_frac{suffix}"] = latent_frac
        tower_columns[f"t_exit{suffix}"] = t_exit

    return pd.DataFrame({
        "liquid_share": liquid_share,
        "air_energy": e_air,
        "liquid_energy": e_liq,
        "tower_heat": sum(heat for heat, _ in towers.values()),
        "cooling_energy": cooling_energy,
        "water_use": water,
        "wue": water / e_it,
        "pue_cooling": 1 + cooling_energy / e_it,
        **tower_columns,
        **air_diag,
        **liq_diag,
        "t_dry": temp,
        "rh": rh,
    })


def cooling_temp_sweep(e_it, temp_range, nsteps, rh=None, mode=None):
    temps = np.linspace(temp_range[0], temp_range[1], nsteps + 1)
    return pd.concat([cooling_sweep(e_it, nsteps, t, rh, mode) for t in temps], ignore_index=True)

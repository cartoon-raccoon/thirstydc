# Design

## Model

A physics-based water model for datacenter cooling. It accounts for the cooling technology, the cooling tower, blowdown, and the ambient weather.

The model takes the energy that a datacenter uses in one timestep. It then calculates the water that its cooling towers lose in that timestep. The model has two layers:

- **Cooling technology models** decide how much heat goes to each cooling tower, and how that tower runs.
- **The tower model** calculates the water that one tower loses for a given heat and weather.

The model works in these steps:

1. Split the IT energy of each host into a CPU part and a GPU part.
2. Send each part through its cooling technology model (air or liquid). This gives the heat for each tower, and the settings of each tower.
3. Combine the towers into one shared tower, or keep them separate (the *tower mode*).
4. For each tower:
    1. Find the wet-bulb temperature from the ambient weather.
    2. Find the water and air temperatures in the tower.
    3. Find the fraction of tower heat that leaves through evaporation.
    4. Find the evaporation loss and the blowdown loss.

### Scope

The model calculates *on-site* water consumption: the water that the cooling towers evaporate, plus blowdown. This is the water that the Water Usage Effectiveness (WUE) metric counts (The Green Grid, 2011).

The model does not include *off-site* water: the water that power plants use to generate the datacenter's electricity. Off-site water can be large. Siddik et al. (2021) estimate that about three-quarters of the water footprint of U.S. datacenters is indirect, mainly from electricity generation. Li et al. (2023) call these on-site and off-site parts "scope 1" and "scope 2". Mytton (2021) gives a general review of datacenter water use.

### Parameters

1. *IT energy*, $E_{IT}$ (kWh). This is the energy that OpenDC reports for each host in each timestep, and is the primary parameter. We treat it as the heat generated, since almost all of the energy drawn by the system gets converted to heat.
2. *CPU and GPU energy*, $E_{CPU}$ and $E_{GPU}$ (kWh), with $E_{CPU} + E_{GPU} = E_{IT}$. See [CPU and GPU energy](#cpu-and-gpu-energy).
3. *Cooling technology* for the CPU part and for the GPU part: `air` or `liquid`. Set in the `[cooling]` section of the config file. The defaults are `air` for the CPU and `liquid` for the GPU.
4. *Tower mode*: `combined` or `split`. Set by `models.tower-mode` in the config file. The default is `combined`. See [Tower modes](#tower-modes).
5. *Dry-bulb temperature*, $T_{db}$ (°C). This is the ambient air temperature. It comes from a weather trace if one exists for the workload, or else from a constant.
6. *Relative humidity*, $\phi$ (fraction, $0 \le \phi \le 1$). This is the ambient relative humidity. It comes from the same source as $T_{db}$.

### Constants

All constants are configurable in the config file.

#### Tower constants

| Symbol    | Value   | Unit      | Meaning                                                                              |
|-----------|---------|-----------|--------------------------------------------------------------------------------------|
| $h_{fg}$  | 2.4583  | MJ/kg     | Heat of vaporization of water at 18 °C.                                              |
| $C$       | 3       | –         | Cycles of concentration.                                                             |
| $c_{p}$   | 1.006   | kJ/(kg·K) | Specific heat of dry air at constant pressure.                                       |
| $P$       | 1013.25 | hPa       | Atmospheric pressure. We assume sea-level pressure.                                  |
| $a$       | 3.0     | °C        | Tower approach: how far above wet-bulb the cold water leaves the tower.              |
| $r$       | 5.6     | °C        | Tower range: the temperature drop of the water through the tower.                    |
| $\kappa$  | 0.5     | –         | Position of the exit air temperature between cold (0) and hot (1) water.             |
| $T_{min}$ | 15      | °C        | Minimum cold water temperature. The cooling technology models change this per tower. |

The approach and range values come from the ASHRAE handbook (ASHRAE, *HVAC Systems and Equipment*). The heat of vaporization comes from the [Engineering Toolbox](https://www.engineeringtoolbox.com/water-properties-d_1573.html).

#### Air cooling constants

| Symbol         | Value | Unit | Meaning                                                                   |
|----------------|-------|------|---------------------------------------------------------------------------|
| $\mathrm{COP}$ | 5     | –    | Chiller coefficient of performance: heat removed per unit of electricity. |
| $T_{chw}$      | 15    | °C   | Chilled water supply temperature.                                         |
| $a_{hx}$       | 3     | °C   | Economizer heat exchanger approach.                                       |
| $o$            | 0.03  | –    | Fan and pump overhead, as a fraction of IT energy.                        |

Water-cooled chillers typically have a COP of about 5–7 (ASHRAE, *HVAC Systems and Equipment*). Gordon and Ng (2001) describe how COP depends on the chiller's operating temperatures. Chilled water at about 10–18 °C serves servers that need inlet air in the 18–27 °C range that ASHRAE TC 9.9 (2021) recommends.

#### Liquid cooling constants

| Symbol    | Value | Unit | Meaning                                                                              |
|-----------|-------|------|--------------------------------------------------------------------------------------|
| $\beta$   | 0.8   | –    | Capture fraction: the share of heat that goes into the liquid. The rest goes to air. |
| $T_{sup}$ | 35    | °C   | Loop supply temperature.                                                             |
| $r_{L}$   | 5     | °C   | Loop range: return temperature minus supply temperature.                             |
| $a_{dry}$ | 5     | °C   | Dry cooler approach: how far above dry-bulb the dry cooler can cool the water.       |

A supply temperature of 35 °C falls in the ASHRAE W40 liquid cooling class. ASHRAE TC 9.9 (2021) defines the classes W17, W27, W32, W40, W45 and W+ by their maximum supply water temperature. The capture fraction and dry cooler approach depend on the vendor. We treat them as parameters for a sensitivity analysis, not as fixed values.

### Components

This section describes the tower model: the water that one cooling tower loses for a given heat $Q_{tower}$ and weather. The [cooling technology models](#cooling-technology-models) give $Q_{tower}$, and the tower's $T_{min}$ and $r$.

The water loss model consists of two main parts: evaporation loss and blowdown loss. To calculate the evaporation loss, the model first needs the state of the air around and inside the tower.

#### Psychrometric relations

The model uses two standard relations for moist air (ASHRAE, 2017).

The *saturation vapour pressure* $p_s$ (hPa) at temperature $T$ (°C) uses the Magnus formula (Alduchov and Eskridge, 1996):

$$
p_s(T) = 6.112 \cdot \exp\left(\frac{17.62\,T}{243.12 + T}\right)
$$

These coefficients differ slightly from the ones that Alduchov and Eskridge recommend (17.625 and 243.04). They appear to be the values in the WMO observation guide (WMO, 2018), but this source is still to be confirmed.

The *humidity ratio* $W$ is the mass of water vapour per mass of dry air (kg/kg). For a vapour pressure $p_v$ (hPa), it is:

$$
W(p_v) = 0.622 \cdot \frac{p_v}{P - p_v}
$$

#### Step 1: Weather

The model finds the wet-bulb temperature $T_{wb}$ (°C) from $T_{db}$ and $\phi$. It uses the empirical formula from Stull (2011). Let $\Phi = 100\,\phi$ be the relative humidity in percent. Then:

$$
\begin{aligned}
T_{wb} = {} & T_{db} \cdot \arctan\left(0.151977\,\sqrt{\Phi + 8.313659}\right) + \arctan\left(T_{db} + \Phi\right) \\
& - \arctan\left(\Phi - 1.676331\right) + 0.00391838\,\Phi^{3/2} \arctan\left(0.023101\,\Phi\right) - 4.686035
\end{aligned}
$$

#### Step 2: Tower temperatures

The cold water leaves the tower at the approach above the wet-bulb temperature. When the weather is cold enough, the tower cycles its fans to keep the cold water at or above $T_{min}$. So the cold water temperature is:

$$
T_{cold} = \max\left(T_{wb} + a,\ T_{min}\right)
$$

$T_{min}$ depends on what the tower serves. The cooling technology models set it:

| Tower serves                                | $T_{min}$                  | Reason                                               |
|---------------------------------------------|----------------------------|------------------------------------------------------|
| Chiller condenser (air cooling, chiller on) | 15 °C (the tower constant) | Chillers need a minimum condenser water temperature. |
| Economizer (air cooling, chiller off)       | $T_{chw} - a_{hx}$         | The tower makes the chilled water directly.          |
| Liquid cooling loop                         | $T_{sup}$                  | The loop only needs water at its supply temperature. |

The hot water enters the tower at $T_{cold} + r$. We assume that the exit air temperature sits between the cold and hot water temperatures, at position $\kappa$:

$$
T_{exit} = T_{cold} + \kappa\,r
$$

#### Step 3: Latent heat fraction

The tower rejects heat to the air in two ways:

- *Latent heat*: the energy that leaves through evaporation of water.
- *Sensible heat*: the energy that leaves as a rise in air temperature.

We do an energy balance per kilogram of dry air that passes through the tower. The inlet air has the ambient humidity. We assume that the exit air is saturated. This is the main assumption of the Merkel method of cooling tower analysis (Kloppers and Kröger, 2005). So the humidity ratios are:

$$
W_{in} = W\left(\phi \cdot p_s(T_{db})\right), \qquad W_{exit} = W\left(p_s(T_{exit})\right)
$$

The latent and sensible heat per kilogram of dry air (kJ/kg) are:

$$
q_{lat} = 1000\,h_{fg} \left(W_{exit} - W_{in}\right), \qquad q_{sens} = c_p \left(T_{exit} - T_{db}\right)
$$

The factor 1000 converts $h_{fg}$ from MJ/kg to kJ/kg. The *latent heat fraction* $\lambda$ is the share of tower heat that leaves through evaporation:

$$
\lambda = \frac{q_{lat}}{q_{lat} + q_{sens}}
$$

#### Step 4: Evaporation loss

The evaporation loss $V_{evap}$ (L) is the latent part of the tower heat $Q_{tower}$ (kWh), divided by the heat of vaporization:

$$
V_{evap} = \frac{3.6\,\lambda\,Q_{tower}}{h_{fg}}
$$

The factor 3.6 converts kWh to MJ. This gives a mass in kg. We assume a water density of 1 kg/L, so the mass in kg equals the volume in L.

#### Step 5: Blowdown loss

Evaporation leaves dissolved minerals behind in the tower water. The tower drains some water to keep the mineral concentration below a limit. This drain is the *blowdown*. The cycles of concentration $C$ is the ratio of the mineral concentration in the tower water to the concentration in the make-up water. The blowdown loss $V_{bd}$ (L) is (ASHRAE, *HVAC Systems and Equipment*; see also [H2O Cooling](https://h2ocooling.com/cooling-tower-blowdown-calculation/)):

$$
V_{bd} = \frac{V_{evap}}{C - 1}
$$

#### Total water loss

The total water loss $V$ (L) of one tower for the timestep is the sum of the two parts:

$$
V = V_{evap} + V_{bd} = \frac{C}{C - 1} \cdot \frac{3.6\,\lambda\,Q_{tower}}{h_{fg}}
$$

$\lambda$ depends only on the weather and the tower's settings. It does not depend on $Q_{tower}$. So, for one tower, $V$ is linear in $Q_{tower}$.

### Cooling technology models

Heat moves from the chips to the outdoors through a chain of heat exchangers. Heat only flows from hot to cold, so each step must be colder than the step before it. The cooling technology decides how many steps there are, and how cold the water must be. This decides how much heat the cooling tower must reject, and at what temperature.

Each cooling technology model takes an energy $E$ (kWh) and the weather. It returns:

- the heat for each tower it uses, and the settings ($T_{min}$, $r$) of each tower;
- the *cooling energy* (kWh): the electricity that the cooling system uses;
- diagnostics, such as whether the economizer is on.

The models do not need water, only heat. Any heat could go to the outdoor air through dry coolers and chillers. Evaporation is just the cheapest way to get cold water in warm weather. So the real trade-off is water against electricity (Karimi et al., 2022). This is why the models also report cooling energy.

#### CPU and GPU energy

OpenDC reports the cumulative energy of each host (`energy_usage`), and the power draw of the host and of each GPU (`power_draw`, `gpu_power_draw_0`, `gpu_power_draw_1`, ...). It does not report GPU energy directly.

So the model splits each host's energy by the GPU's share of the power draw at that sample:

$$
E_{GPU} = E_{IT} \cdot \frac{\sum_i P_{GPU,i}}{P_{host}}, \qquad E_{CPU} = E_{IT} - E_{GPU}
$$

$P_{host}$ includes the GPUs, so the share is between 0 and 1. A host with no power draw gets a share of 0. A topology with no GPUs gets $E_{GPU} = 0$.

The CPU part and the GPU part each go through their own cooling technology model.

#### Air cooling

Air cooling is the standard design: server fans, a cold room, a chiller and a cooling tower (ASHRAE, *HVAC Applications*). Room air cools the servers. Chilled water cools the room air. The chiller makes the chilled water, and the tower removes the chiller's heat.

When the weather is cold enough, the tower can make the chilled water directly, and the chiller turns off. This is a *water-side economizer*. The tower must make water at:

$$
T_{econ} = T_{chw} - a_{hx}
$$

The economizer is on when the tower can reach this temperature:

$$
T_{wb} + a \le T_{econ}
$$

Fans and pumps add their own heat to the room. So the room heat is:

$$
Q_{room} = (1 + o)\,E
$$

With the chiller on, the chiller uses electricity to move the room heat to the tower. That electricity also becomes heat, so the tower must remove it as well. The tower heat and the cooling energy are:

| Mode       | Tower heat $Q_{tower}$                            | Cooling energy                         | Tower $T_{min}$   |
|------------|---------------------------------------------------|----------------------------------------|-------------------|
| Chiller    | $Q_{room}\left(1 + \frac{1}{\mathrm{COP}}\right)$ | $o\,E + \frac{Q_{room}}{\mathrm{COP}}$ | $T_{min}$ (15 °C) |
| Economizer | $Q_{room}$                                        | $o\,E$                                 | $T_{econ}$        |

The air tower uses the default tower range $r$.

#### Liquid cooling

Liquid cooling puts cold plates directly on the chips. Water flows through the plates. Chips tolerate high temperatures, and the water skips the air steps, so the loop can run warm (ASHRAE TC 9.9, 2021). A dry cooler, a radiator with fans, can remove heat from warm water on most days without evaporation. A cooling tower trims the rest on hot days.

The cold plates do not capture all heat. Memory, power supplies and drives still use air. So the model splits the energy:

$$
E_{liq} = \beta\,E, \qquad E_{air} = (1 - \beta)\,E
$$

$E_{air}$ goes through the [air cooling](#air-cooling) model.

The dry cooler and the tower run in series. The return water enters the dry cooler at $T_{ret} = T_{sup} + r_L$. The dry cooler can cool the water down to $T_{db} + a_{dry}$. The tower cools the rest of the way, down to $T_{sup}$. So the share of the loop's heat that the dry cooler removes is:

$$
f_{dc} = \mathrm{clip}\left(\frac{T_{ret} - (T_{db} + a_{dry})}{r_L},\ 0,\ 1\right)
$$

- When $T_{db} + a_{dry} \le T_{sup}$, $f_{dc} = 1$. The dry cooler removes all heat.
- When $T_{db} + a_{dry} \ge T_{ret}$, $f_{dc} = 0$. The tower removes all heat.
- In between, the split changes linearly.

The liquid tower gets the heat that the dry cooler leaves, and only the part of the range that the dry cooler leaves:

$$
Q_{tower} = (1 - f_{dc})\,E_{liq}, \qquad T_{min} = T_{sup}, \qquad r = (1 - f_{dc})\,r_L
$$

The cooling energy of the liquid model is the cooling energy of its air part only.

#### Tower modes

The cooling technology models give heat for two kinds of tower: an *air* tower and a *liquid* tower. Towers of the same kind are merged: the CPU's air tower and the GPU's air tower have the same settings, because the settings depend only on the weather and the constants.

The tower mode decides how the towers run:

- **Split**: each kind of tower runs on its own, with its own settings. The total water is the sum over the towers. This models a site where the warm water loop and the chiller plant each have their own heat rejection.
- **Combined**: all heat goes to one shared tower. One tower makes one cold water temperature, so it must meet the colder need. It uses the air tower's settings.

The two modes give the same water when the liquid tower gets no heat ($f_{dc} = 1$ at all times). They differ only in hot weather.

### Outputs

For each timestep, the model gives:

1. *Water loss per host*, and the *total water loss* $V$ (L), summed over all hosts.
2. *Latent heat fraction*, $\lambda$, and *exit air temperature*, $T_{exit}$ (°C), for each tower. In combined mode there is one pair (`latent_frac`, `t_exit`). In split mode there is one pair per tower, with the tower as a suffix (for example `latent_frac_air`, `t_exit_liquid`).
3. *IT energy* $E_{IT}$, *CPU energy* $E_{CPU}$ and *GPU energy* $E_{GPU}$ (kWh).
4. *Tower heat*: the total heat sent to the towers (kWh).
5. *Cooling energy* (kWh).
6. *Economizer*: true where the economizer replaces the chiller.
7. *Dry cooler fraction*, $f_{dc}$. Only present if a part uses liquid cooling.
8. The weather: $T_{db}$, $T_{wb}$ and $\phi$.

### Parameter sweep

The model can do a sensitivity sweep of the tower model. The sweep uses a constant tower heat $Q_{tower}$ and the default tower settings. It does not use the cooling technology models.

The sweep takes a temperature range $[T_0, T_1]$, a humidity range $[\phi_0, \phi_1]$ and a number of steps $n$. It then generates all temperature-humidity pairs, and runs on each pair. The resulting coordinate space can then be used to plot a contour graph.

A *min sweep* varies one of temperature or humidity, and holds the other at the middle of its range. It gives one line plot per variable.

### Validation

The model's results can be compared to published values as WUE: litres of on-site water per kWh of IT energy (The Green Grid, 2011). Lei and Masanet (2022) estimate WUE with thermodynamic models by climate and cooling technology, which is the closest match to this model. Shehabi et al. (2024) give PUE and WUE ranges by cooling type for U.S. datacenters. Karimi et al. (2022) give measured data from datacenters in a hot, dry climate.

Lei et al. (2025) rank the main drivers of datacenter water use. These include server efficiency, server utilization, cooling system type and climate zone, which this model and OpenDC cover.

### Assumptions and limitations

- All IT energy becomes heat.
- The atmospheric pressure is constant at sea level.
- $h_{fg}$ is constant. It does not change with the water temperature. Future improvements to the model may include a function for dynamically calculating $h_{fg}$ from dry-bulb temperature.
- The exit air is saturated.
- The model does not include drift loss.
- The model does not include off-site water from electricity generation. Macknick et al. (2012) give water factors per generation technology, which a future version could use.
- The Stull (2011) formula is valid for $5\% \le \Phi \le 99\%$ and $-20 \le T_{db} \le 50$ °C.
- $\lambda$ can be greater than 1. This happens when the ambient air is hotter than the exit air ($T_{db} > T_{exit}$). Then $q_{sens} < 0$, because the tower also cools the incoming air. That extra cooling also comes from evaporation, so the tower evaporates more water than the IT heat alone needs.
- $\kappa$ is our own simplification. The saturated exit air assumption supports its structure, but not its value. We treat it as a parameter for sensitivity analysis.
- $T_{min}$ causes a sharp change in the model's output where $T_{wb} + a$ crosses it. A real tower controller would make a smoother change.
- The chiller COP is constant. In reality, COP falls as the condenser water gets warmer (Gordon and Ng, 2001).
- The economizer is either fully on or fully off. A partial economizer, where the tower pre-cools the water and the chiller does the rest, is not modelled.
- The cooling energy of liquid cooling does not include the dry cooler fans or the loop pumps. So it is too low.
- If $T_{wb} + a > T_{sup}$, the liquid loop cannot reach its supply temperature. The model does not handle this case. It is rare, because it needs a wet-bulb temperature above 32 °C with the default constants.
- The CPU/GPU energy split is approximate. OpenDC reports power only at each sample, but energy over the whole export interval. With a 1 h export interval, the GPU energy from the power share and the GPU energy from power × time differ by about 5% on the Marconi workload. A shorter export interval makes this error smaller.
- A tower that gets no heat still reports $\lambda$ and $T_{exit}$. These values have no meaning, because its water loss is zero.
- The capture fraction $\beta$, the dry cooler approach $a_{dry}$ and the overhead $o$ depend on the vendor. We treat them as parameters for sensitivity analysis.

## References

Entries marked † still need their edition, year or details confirmed.

- Alduchov, O. A. and Eskridge, R. E. (1996). Improved Magnus form approximation of saturation vapor pressure. *Journal of Applied Meteorology*, 35(4), 601–609. <https://doi.org/10.1175/1520-0450(1996)035<0601:IMFAOS>2.0.CO;2>
- ASHRAE (2017). *ASHRAE Handbook — Fundamentals*. Psychrometrics chapter. ASHRAE, Atlanta.
- ASHRAE. *ASHRAE Handbook — HVAC Systems and Equipment*. Cooling towers chapter. ASHRAE, Atlanta. †
- ASHRAE. *ASHRAE Handbook — HVAC Applications*. Data centers chapter. ASHRAE, Atlanta. †
- ASHRAE TC 9.9 (2021). *Thermal Guidelines for Data Processing Environments*, 5th edition. ASHRAE, Atlanta.
- ASHRAE TC 9.9. *Emergence and Expansion of Liquid Cooling in Mainstream Data Centers* (white paper). † <https://www.ashrae.org/File%20Library/Technical%20Resources/Bookstore/Emergence-and-Expansion-of-Liquid-Cooling-in-Mainstream-Data-Centers_WP.pdf>
- Engineering Toolbox. Water — Properties. <https://www.engineeringtoolbox.com/water-properties-d_1573.html>
- Gordon, J. M. and Ng, K. C. (2001). *Cool Thermodynamics: The Engineering and Physics of Predictive, Diagnostic and Optimization Methods for Cooling Systems*. Cambridge International Science Publishing.
- H2O Cooling. Cooling tower blowdown calculation. <https://h2ocooling.com/cooling-tower-blowdown-calculation/>
- Karimi, L. et al. (2022). Water-energy tradeoffs in data centers: A case study in hot-arid climates. *Resources, Conservation and Recycling*, 181, 106194. <https://doi.org/10.1016/j.resconrec.2022.106194>
- Kloppers, J. C. and Kröger, D. G. (2005). A critical investigation into the heat and mass transfer analysis of counterflow wet-cooling towers. *International Journal of Heat and Mass Transfer*, 48(3–4).
- Lei, N. and Masanet, E. (2022). Climate- and technology-specific PUE and WUE estimations for U.S. data centers using a hybrid statistical and thermodynamics-based approach. *Resources, Conservation and Recycling*, 182, 106323.
- Lei, N., Lu, J., Shehabi, A. and Masanet, E. (2025). The water use of data center workloads: A review and assessment of key determinants. *Resources, Conservation and Recycling*, 219, 108310. <https://doi.org/10.1016/j.resconrec.2025.108310>
- Li, P., Yang, J., Islam, M. A. and Ren, S. (2023). Making AI less "thirsty": Uncovering and addressing the secret water footprint of AI models. arXiv:2304.03271. Accepted in *Communications of the ACM*. <https://arxiv.org/abs/2304.03271>
- Macknick, J., Newmark, R., Heath, G. and Hallett, K. C. (2012). Operational water consumption and withdrawal factors for electricity generating technologies: a review of existing literature. *Environmental Research Letters*, 7(4), 045802. <https://doi.org/10.1088/1748-9326/7/4/045802>
- Mytton, D. (2021). Data centre water consumption. *npj Clean Water*, 4, 11. <https://doi.org/10.1038/s41545-021-00101-w>
- Shehabi, A. et al. (2024). *2024 United States Data Center Energy Usage Report*. Lawrence Berkeley National Laboratory, LBNL-2001637. <https://eta-publications.lbl.gov/sites/default/files/2024-12/us_data_center_energy_usage_report_lbnl-2001637.pdf>
- Siddik, M. A. B., Shehabi, A. and Marston, L. (2021). The environmental footprint of data centers in the United States. *Environmental Research Letters*, 16. <https://doi.org/10.1088/1748-9326/abfba1>
- Stull, R. (2011). Wet-bulb temperature from relative humidity and air temperature. *Journal of Applied Meteorology and Climatology*, 50(11), 2267–2269. <https://doi.org/10.1175/JAMC-D-11-0143.1>
- The Green Grid (2011). *WP#35 — Water Usage Effectiveness (WUE): A Green Grid Data Center Sustainability Metric*. M. Patterson (ed.). <https://thegreengrid.org/en/resources/library-and-tools/238-WP>
- WMO (2018). *Guide to Instruments and Methods of Observation* (WMO-No. 8). World Meteorological Organization. Possible source of the Magnus coefficients in the model. †

### Recent preprints

These are close to this work, but are not peer reviewed. We have only seen their titles so far.

- Data center cooling choices shift water impacts across the grid: An integrated water-energy model for sustainable data center development. arXiv:2609.25437. <https://arxiv.org/abs/2609.25437>
- Estimating data center water use: Best practices and critical questions. arXiv:2610.04735. <https://arxiv.org/abs/2610.04735>
- Modeling liquid-cooled data centers in EnergyPlus. arXiv:2610.33148. <https://arxiv.org/abs/2610.33148>

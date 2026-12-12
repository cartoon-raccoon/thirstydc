# ThirstyDC

A postprocessing water model for datacenter water usage

ThirstyDC is a water model that calculates datacenter water usage based on energy draw, dry-bulb temperature, relative humidity, and dry heat fraction. It wraps the OpenDC project, by calling it and running the model on its output.

ThirstyDC builds on the work done by the [OpenDC-STEAM](https://arxiv.org/pdf/2603.12381) project. It uses the workloads defined by that project (Surf, Marconi, and Google Borg) as its source material, and uses the traces outputted by OpenDC as its input.

## Requirements

ThirstyDC was developed on a Unix-like system, and so uses conventions specific to Unix. It has not been tested on Windows.

ThirstyDC uses Python 3.12 for the model and Java 21 to build OpenDC. 

Once you install these dependencies, run from the project root:

1. Get OpenDC submodule and build it:

   ```bash
   git submodule update --init
   cd opendc && ./gradlew :opendc-cli:installDist && cd ..
   ```

2. Install Python env:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. Download the OpenDC-STEAM workload and carbon traces from [Zenodo](https://zenodo.org/records/19134788) into `../STEAM-Artifact`:

   ```bash
   scripts/fetch_steam_artifacts.sh
   ```

4. Fetch the weather traces (see [Weather Traces](#weather-traces)):

   ```bash
   python scripts/fetch_weather.py
   ```

## Usage

Run `./thirstydc.py --help` to see example usage and CLI arguments.

### Weather Traces

The `fetch_weather.py` script in `scripts/` pulls weather traces from OpenMeteo for each of the workload sites:

- SURF: Amsterdam Science Park, Amsterdam, NL
- Marconi: CINECA Datacenter, Casalecchio Di Reno, IT
- Borg: Google Datacenter, Lenoir, NC, US (stand-in, Borg cell locations are undisclosed)

It then converts the pulled CSVs into Parquet files readable by ThirstyDC.

Run it from the project root as `scripts/fetch_weather.py`, otherwise you will get import errors.

## Operation

ThirstyDC creates an `input` directory into which it generates the experiment and topology files expected by OpenDC. It then calls OpenDC on the requested workloads, which then generates the `output` directory containing the `.parquet` traces. ThirstyDC reuses this directory as its own output directory as well.

### Output

ThirstyDC has two operating modes: sweep and run, which affect its output.

In sweep mode, ThirstyDC sweeps the model over a prespecified range of temperatures and humidities along a constant energy draw and dry heat fraction, and outputs it as a `.parquet` file directly in `output`, so as to not clash with any OpenDC-generated files. The filename will start with `sweep`.

In run mode, ThirstyDC runs OpenDC on the specified workloads, and then runs the model on its output, specifically the `host.parquet` file, which contains the energy draw per timestep. It then outputs a `thirstydc.parquet` file (configurable) directly alongside all other OpenDC-generated Parquet files. This file can be used on its own for all further processing and visualizations, as it contains all required columns.

### Configuration

ThirstyDC can be configured at invocation through its command-line arguments, or through a configuration file. It searches for the configuration file in the following order:

1. `./thirstydc.toml`
2. `./config.toml`
3. `$XDG_CONFIG_HOME/thirstydc.toml`
4. `$XDG_CONFIG_HOME/thirstydc/config.toml`

See `thirstydc.toml` in this directory for the expected configuration shape and default values.

## Report

As part of this project, a report will also be written. It will be made public on this repository as soon as it is published.

## AI Disclosure

AI was used to generate the first adaption of the topology and input generation code from OpenDC-STEAM due to version disparity, as well as to implement command-line argument parsing. The generated code was subsequently heavily hand-modified to fit the workflow. The core model (`model.py`) was hand-written, as was any code that reads Parquet files, and model sensitivity sweep code, with AI only being used for code review.

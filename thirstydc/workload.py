from pathlib import Path
from enum import StrEnum
import subprocess
from typing import List

from .config import (
    WORKLOADS,
    DEFAULT_WORKLOADS,
    DEFAULT_TEMP_C,
    DEFAULT_RH,
    DEFAULT_TRACE_FILENAME,
    OUTPUT_FILEEXT,
    OUTPUT_DIR,
    carbon_trace_path,
    workload_trace_path,
)
from .experiments import generate_experiment, generate_name
from . import parquet

class WorkloadName(StrEnum):
    SURF = WORKLOADS[0]
    MARCONI = WORKLOADS[1]
    BORG = WORKLOADS[2]


def run_opendc(experiment: Path, output: Path, opendc: str | Path) -> None:
    """Run one experiment file with OpenDC."""
    subprocess.run(
        [str(opendc), "run", "--no-progress", "--output", str(output), str(experiment)],
        check=True,
    )


def generate(workload: str, num_hosts: int, region: str) -> Path:
    """Write the topology and experiment files, and return the experiment path."""
    if not workload_trace_path(workload).is_dir():
        raise SystemExit(f"workload trace not found: {workload_trace_path(workload)}")
    if not carbon_trace_path(region).is_file():
        raise SystemExit(f"carbon trace not found: {carbon_trace_path(region)}")
    return generate_experiment(workload, num_hosts, region)


def run_dir(workload: str, hosts: int, region: str):
    return OUTPUT_DIR / workload / str(hosts) / str(region)


def run_output_dir(workload: str, hosts: int, region: str,
            scenario: int = 0, seed: int = 0) -> Path:
    """
    Return the OpenDC output directory of one run: the directory that holds
    host.parquet, powerSource.parquet, service.parquet and meta/.

    If you leave out hosts or region, the paper's default for that workload is used.
    """
    path = (
        run_dir(workload, hosts, region)
        / generate_name(workload, hosts, region)
        / "raw-output" / str(scenario) / f"seed={seed}"
    )
    if not (path / "meta").is_dir():
        raise FileNotFoundError(f"no OpenDC output at {path}")
    return path


class Params:
    """
    Parameters that control the model. Per-workload.
    """
    def __init__(self, temp=None, rh=None):
        self.temp = DEFAULT_TEMP_C if temp is None else temp
        self.rh = DEFAULT_RH if rh is None else rh


    def __repr__(self):
        return f"(temp={self.temp}, rh={self.rh})"


class Workload:
    """A single workload."""

    def __init__(self, name: WorkloadName, hosts=None, regions=None, parameters=None):
        self.name = name
        self.params = parameters or Params()
        self.hosts = hosts or DEFAULT_WORKLOADS[name]["hosts"]
        self.regions = regions or DEFAULT_WORKLOADS[name]["region"]


    def __repr__(self):
        return \
            f"Workload(\"{str(self.name)}\", " + \
            f"params={repr(self.params)} hosts={repr(self.hosts)}, regions={repr(self.regions)})"


    def run(self, opendc: str | Path):
        """Run this workload for all specified hosts and regions."""
        runs = [
            (hosts, region)
            for hosts in self.hosts
            for region in self.regions
        ]

        experiments = [generate(self.name.value, *r) for r in runs]

        for (hosts, region), experiment in zip(runs, experiments):
            output = OUTPUT_DIR / self.name / str(hosts) / region
            print(
                f"Starting OpenDC ==> {self.name} {hosts} {region} -> {output.relative_to(OUTPUT_DIR.parent)}",
                flush=True
            )
            run_opendc(experiment, output, opendc)
            print(f"Starting preprocessing for run {self.name} {hosts} {region}")
            self.postprocess(hosts, region)
    

    def postprocess(self, hosts, region):
        """Post-process one finished run at temperature temp (deg C) and RH rh (0.0-1.0)."""

        # this method is part of the public API, so perform at least some validation.
        if hosts not in self.hosts:
            raise ValueError(f"{hosts} hosts is not a defined run parameter for this workload")

        if region not in self.regions:
            raise ValueError(f"{hosts} hosts is not a defined run parameter for this workload")

        run = run_output_dir(self.name.value, hosts, region)

        results = parquet.process_results(str(self.name), run, self.params.temp, self.params.rh)

        output_file = run / (DEFAULT_TRACE_FILENAME + OUTPUT_FILEEXT)

        results.reset_index().to_parquet(output_file, index=False)

        print(f"Postprocessing complete. Output is located at {output_file}.")

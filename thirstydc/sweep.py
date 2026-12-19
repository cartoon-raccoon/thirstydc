from pathlib import Path
import pandas as pd

from . import model
from .config import OUTPUT_DIR, OUTPUT_FILEEXT, DEFAULT_TEMP_C, DEFAULT_RH, tower_mode

class Sweep:
    """
    A sweep operation over the model, with respect to weather.
    """

    def __init__(self, energy, temp_range, rh_range, nsteps):
        self.e_it = energy
        self.temp_range = temp_range
        self.rh_range = rh_range
        self.nsteps = nsteps
        self.full_data = None
        self.min_data = None


    def name(self, min=False, var=None) -> str:
        if not min:
            return "sweep_{}kWh_{}-{}C_{}-{}_x{}".format(
                self.e_it,
                self.temp_range[0],
                self.temp_range[1],
                self.rh_range[0],
                self.rh_range[1],
                self.nsteps
            )
        else:
            if var is None:
                return "minsweep_{}kWh_{}-{}C_{}-{}_x{}".format(
                    self.e_it,
                    self.temp_range[0],
                    self.temp_range[1],
                    self.rh_range[0],
                    self.rh_range[1],
                    self.nsteps
                )
            
            return "minsweep_{}_{}kWh_{}-{}C_{}-{}_x{}".format(
                var,
                self.e_it,
                self.temp_range[0],
                self.temp_range[1],
                self.rh_range[0],
                self.rh_range[1],
                self.nsteps
            )


    def output_filepath(self, min=False, var=None) -> Path:
        output_base = OUTPUT_DIR

        output_filestr = self.name(min, var) + OUTPUT_FILEEXT

        return output_base / output_filestr


    def has_run(self) -> bool:
        """Returns True if the sweep has already been performed."""
        return self.full_data is not None


    def run(self):
        """Run the model sweep, saving the results internally."""
        self.full_data = model.sweep(self.e_it, self.temp_range, self.rh_range, self.nsteps)

    def min_run(self):
        """Run the min sweep, saving the results internally."""
        self.min_data = model.min_sweep(self.e_it, self.temp_range, self.rh_range, self.nsteps)


    def get_data(self) -> pd.DataFrame:
        """Get the internal result data. Returns None if the sweep has not yet run."""
        return self.full_data


    def get_min_data(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Get the internal result data for the minsweep. Returns None if the sweep has not yet run."""
        return self.min_data
    

    def write_to_file(self):
        """Write to a Parquet file in output/."""
        assert self.has_run(), "Sweep has not run, cannot write to file"

        if self.full_data is not None:
            output_path = self.output_filepath(False)
            output_path.parent.mkdir(parents=True, exist_ok=True)

            self.full_data.to_parquet(output_path, index=False)

        if self.min_data is not None:
            output_path = self.output_filepath(True, "temp")
            output_path.parent.mkdir(parents=True, exist_ok=True)

            self.min_data[0].to_parquet(output_path, index=False)

            output_path = self.output_filepath(True, "rh")
            self.min_data[1].to_parquet(output_path, index=False)

class CoolingSweep:
    """
    A sweep across the model, with respect to cooling technology.
    """

    def __init__(self, energy, nsteps, temp=None, rh=None, mode=None, temp_range=None):
        self.e_it = energy
        self.nsteps = nsteps
        # if a temp range is given, temp is unused
        self.temp_range = temp_range
        self.temp = temp if temp is not None else DEFAULT_TEMP_C
        self.rh = rh if rh is not None else DEFAULT_RH
        self.mode= mode if mode is not None else tower_mode()
        self.data = None


    def name(self) -> str:
        if self.temp_range is None:
            temp = self.temp
        else:
            temp = "{}-{}".format(self.temp_range[0], self.temp_range[1])

        return "coolingsweep_{}_{}kWh_{}C_{}_x{}".format(
            self.mode,
            self.e_it,
            temp,
            self.rh,
            self.nsteps
        )

    def output_filepath(self) -> Path:
        output_base = OUTPUT_DIR

        output_filestr = self.name() + OUTPUT_FILEEXT

        return output_base / output_filestr


    def has_run(self) -> bool:
        """Returns True if the sweep has already been performed."""
        return self.data is not None


    def run(self):
        """Run the model sweep, saving the results internally."""
        if self.temp_range is None:
            self.data = model.cooling_sweep(self.e_it, self.nsteps, self.temp, self.rh, self.mode)
        else:
            self.data = model.cooling_temp_sweep(self.e_it, self.temp_range, self.nsteps, self.rh, self.mode)


    def get_data(self) -> pd.DataFrame:
        return self.data


    def write_to_file(self):
        """Write to a Parquet file in output/."""
        assert self.has_run(), "Sweep has not run, cannot write to file"

        if self.data is not None:
            output_path = self.output_filepath()
            output_path.parent.mkdir(parents=True, exist_ok=True)

            self.data.to_parquet(output_path, index=False)

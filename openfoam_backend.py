#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Fri Aug 14 11:37:56 2026

@author: gabriele
"""

# =====================================================================
# 3.0 Modules Import
# =====================================================================

import os
import re
import subprocess
import threading

import numpy as np

# =====================================================================
# 3.1 Constants
# =====================================================================

# Which residual of a time step is plotted when a field is solved more than
# once in the same step (PISO/PIMPLE with several correctors):
#   "first" -> initial residual at the beginning of the step (usual convention)
#   "last"  -> last solve of the step
#   "max"   -> worst residual of the step
RESIDUAL_MODE = "first"

# Matches: "Solving for Ux, Initial residual = 0.00124, ..."  (also alpha.water, p_rgh...)
RESIDUAL_PATTERN = re.compile(r"Solving for ([\w\.]+).*Initial residual\s*=\s*([0-9eE\.\-\+]+)")

# Lines (anchored at the beginning of the line) that delimit a time step.
# "Time = " opens a step, "ExecutionTime = " closes it: the step is committed
# on whichever comes first, so the last step is available without waiting for
# the next one.
STEP_START = re.compile(r"^Time = ([0-9eE\.\-\+]+)")     # also "Time = 0.1s" (Foundation)
STEP_END = "ExecutionTime = "

# postProcessing files that are read as tables (probe files have no extension)
POST_EXTENSIONS = ("", ".dat", ".txt")

_PROBE_HEADER = re.compile(r"^#\s*Probe\s+(\d+)")
_TIME_HEADER = re.compile(r"^#\s*Time\b(.*)$")


# =====================================================================
# 3.2 Incremental parser of the solver log (residuals)
# =====================================================================

class ResidualTracker:
    """ Reads the solver log only once: every call parses just the new complete lines """

    def __init__(self):
        self.reset()

    def reset(self):
        self.log_path = None
        self.offset = 0                     # bytes already consumed
        self.data = {"iterations": []}      # {"iterations": [...], "Ux": [...], ...}
        self.counter = 0
        self.step = {}                      # residuals of the step being read
        self.times = []                     # value of "Time" of every committed step
        self.current_time = float("nan")    # "Time" of the step being read

    def read_new(self, log_path):
        """ Returns True if at least one new time step has been added to self.data """
        size = os.path.getsize(log_path)

        # New file or file recreated/truncated -> start from scratch
        if log_path != self.log_path or size < self.offset:
            self.reset()
            self.log_path = log_path

        with open(log_path, "rb") as f:
            f.seek(self.offset)
            chunk = f.read()

        last_newline = chunk.rfind(b"\n")
        if last_newline == -1:
            return False
        self.offset += last_newline + 1

        changed = False
        text = chunk[:last_newline + 1].decode("utf-8", errors="ignore")
        for line in text.splitlines():
            match = RESIDUAL_PATTERN.search(line)
            if match:
                try:
                    self._store(match.group(1), float(match.group(2)))
                except ValueError:
                    pass
            elif line.startswith("Time = "):
                if self.step:                       # previous step not closed by ExecutionTime
                    self._commit_step()
                    changed = True
                start = STEP_START.match(line)
                self.current_time = float(start.group(1)) if start else float("nan")
            elif line.startswith(STEP_END) and self.step:
                self._commit_step()
                changed = True
        return changed

    def iterations_for_times(self, times):
        """ Converts physical times (e.g. from postProcessing) into the iteration numbers
        used by the residuals, using the "Time = ..." lines of the log.
        Returns an array (nan where the time is not in the log) or None if the log has no steps. """
        logged = np.asarray(self.times, dtype=float)
        iterations = np.asarray(self.data["iterations"], dtype=float)
        valid = np.isfinite(logged)
        if not valid.any():
            return None
        logged, iterations = logged[valid], iterations[valid]
        order = np.argsort(logged, kind="stable")
        logged, iterations = logged[order], iterations[order]

        times = np.asarray(times, dtype=float)
        right = np.clip(np.searchsorted(logged, times), 0, len(logged) - 1)
        left = np.clip(right - 1, 0, len(logged) - 1)
        diff_left = np.abs(times - logged[left])
        diff_right = np.abs(times - logged[right])
        nearest = np.where(diff_left <= diff_right, left, right)
        diff = np.minimum(diff_left, diff_right)

        # Accept a match only if it is closer than half the time step
        spacing = np.diff(logged)
        spacing = spacing[spacing > 0]
        tolerance = 0.5 * spacing.min() if spacing.size else 1e-6 * np.maximum(1.0, np.abs(times))
        return np.where(diff <= tolerance, iterations[nearest], np.nan)

    def _store(self, field, value):
        if RESIDUAL_MODE == "first":
            self.step.setdefault(field, value)
        elif RESIDUAL_MODE == "max":
            self.step[field] = max(self.step.get(field, value), value)
        else:
            self.step[field] = value

    def _commit_step(self):
        n_done = len(self.data["iterations"])

        # Fields discovered now: fill the past steps with None
        for field in self.step:
            if field not in self.data:
                self.data[field] = [None] * n_done

        self.counter += 1
        self.data["iterations"].append(self.counter)
        self.times.append(self.current_time)

        # None when a field is not solved in this step
        for field, values in self.data.items():
            if field != "iterations":
                values.append(self.step.get(field))

        self.step = {}


# =====================================================================
# 3.3 Reader of the postProcessing folder (coefficients, probes, ...)
# =====================================================================

def _is_number(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


def _parse_row(line):
    """ '0.1 (1 2 3) (4 5 6)' -> [0.1, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0]; None if not numeric """
    cleaned = line.replace("(", " ").replace(")", " ")
    try:
        return [float(token) for token in cleaned.split()]
    except ValueError:
        return None


class _PostSource:
    """ One tabular file of postProcessing, read incrementally """

    def __init__(self, path):
        self.path = path
        self._reset_data()

    def _reset_data(self):
        self.offset = 0
        self.header_names = []     # names from the '# Time Cd Cl ...' line
        self.probe_ids = []        # ids from the '# Probe N (x y z)' lines
        self.names = None          # final column names (decided at the first data row)
        self.time = []
        self.columns = {}          # name -> list of values

    def read_new(self):
        """ Returns True if new rows have been read """
        try:
            if os.path.getsize(self.path) < self.offset:
                self._reset_data()
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                chunk = f.read()
        except OSError:
            return False

        last_newline = chunk.rfind(b"\n")
        if last_newline == -1:
            return False
        self.offset += last_newline + 1

        changed = False
        for raw in chunk[:last_newline + 1].decode("utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                if self.names is None:
                    self._read_header_line(line)
                continue

            values = _parse_row(line)
            if not values or len(values) < 2:
                continue

            if self.names is None:
                self.names = self._build_names(len(values) - 1)
                self.columns = {name: [] for name in self.names}
            if len(values) - 1 != len(self.names):
                continue                      # malformed/partial row

            self.time.append(values[0])
            for name, value in zip(self.names, values[1:]):
                self.columns[name].append(value)
            changed = True
        return changed

    def _read_header_line(self, line):
        match = _PROBE_HEADER.match(line)
        if match:
            self.probe_ids.append(int(match.group(1)))
            return
        match = _TIME_HEADER.match(line)
        if match:
            self.header_names = match.group(1).split()

    def _build_names(self, n_values):
        base = os.path.basename(self.path)

        if self.header_names and len(self.header_names) == n_values:
            names = list(self.header_names)                       # forceCoeffs, residuals...
        elif self.probe_ids and n_values % len(self.probe_ids) == 0:
            comps = n_values // len(self.probe_ids)               # probes: scalar/vector
            names = []
            for probe_id in self.probe_ids:
                for c in range(comps):
                    suffix = "" if comps == 1 else ("xyz"[c] if comps == 3 else f"[{c}]")
                    names.append(f"{base}{suffix} probe{probe_id}")
        else:
            names = [f"col{i + 1}" for i in range(n_values)]      # e.g. forces.dat

        # Column names must be unique (they are dictionary keys)
        unique, seen = [], {}
        for name in names:
            seen[name] = seen.get(name, 0) + 1
            unique.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
        return unique


class PostProcessingReader:
    """ Finds the tables inside <case>/postProcessing and reads them incrementally """

    def __init__(self):
        self.case_path = None
        self.sources = {}          # "functionObject/file" -> _PostSource

    def reset(self):
        self.case_path = None
        self.sources = {}

    def scan(self, case_path):
        """ Returns the sorted list of the available sources, e.g. ['forceCoeffs1/coefficient.dat'] """
        if case_path != self.case_path:
            self.sources = {}
            self.case_path = case_path

        found = {}
        base = os.path.join(case_path, "postProcessing")
        try:
            for function_object in sorted(os.listdir(base)):
                fo_dir = os.path.join(base, function_object)
                if not os.path.isdir(fo_dir):
                    continue

                # postProcessing/<name>/<startTime>/<file>: after a restart a new
                # start-time folder is created. Only the most recent one is used.
                time_dirs = [d for d in os.listdir(fo_dir)
                             if os.path.isdir(os.path.join(fo_dir, d)) and _is_number(d)]
                if not time_dirs:
                    continue
                latest_dir = os.path.join(fo_dir, max(time_dirs, key=float))

                for file_name in sorted(os.listdir(latest_dir)):
                    file_path = os.path.join(latest_dir, file_name)
                    extension = os.path.splitext(file_name)[1].lower()
                    if (file_name.startswith(".") or not os.path.isfile(file_path)
                            or extension not in POST_EXTENSIONS):
                        continue
                    found[f"{function_object}/{file_name}"] = file_path
        except OSError:
            pass    # folder missing or being modified while scanning

        for key, file_path in found.items():
            source = self.sources.get(key)
            if source is None or source.path != file_path:
                self.sources[key] = _PostSource(file_path)
        for key in list(self.sources):
            if key not in found:
                del self.sources[key]

        return sorted(self.sources)

    def read(self, key):
        """ Returns ({"time": [...], "columns": {name: [...]}}, changed) or (None, False) """
        source = self.sources.get(key)
        if source is None:
            return None, False
        changed = source.read_new()
        return {"time": source.time, "columns": source.columns}, changed


# =====================================================================
# 3.4 Definition of the Class which will manage the back-end
# =====================================================================

class OpenFoamRunner:
    def __init__(self, logger=print):
        # Store the active subprocess instance globally inside the runner class
        self.folder_path = None
        self.solver = None
        self.current_process = None
        self.logger = logger

        # Incremental readers (state lives here, the GUI only draws)
        self._residuals = ResidualTracker()
        self._postprocessing = PostProcessingReader()
        self._reset_callbacks = []
        self._last_read_error = None

# =====================================================================
# 3.5 Definition of the Fuctions that will be used in the Dashboard
# =====================================================================

    # FUNCTION 1: it chesks if the current path contains the minimum OpeanFoam structure to run a simulation
    def check_folder(self, path):
        if not path:
            return False

        path_0 = os.path.join(path, "0")
        path_constant = os.path.join(path, "constant")
        path_system = os.path.join(path, "system")

        return os.path.isdir(path_0) and os.path.isdir(path_constant) and os.path.isdir(path_system)

    #FUNCTION 2: it open in read-only mode the controDict file to check the specified solver
    def check_solver(self, path):
        base_folder = path
        complete_path = os.path.join(base_folder, "system", "controlDict")
        solver = ""
        pattern = re.compile(r"application\s+(\w+)")
        if not os.path.exists(complete_path):
            return ""
        try:
            with open(complete_path, "r") as f:
                for line in f:
                    match = pattern.search(line)
                    if match:
                        solver = match.group(1)
                        break
        except Exception as check_solver_result:
            self.logger(f"Error reading controlDict: {check_solver_result}", text_color="#C8453F")
            return ""
        return solver


    # FUNCTION 3: Run simulation
    def run_command(self, solver, path, on_finish=None):
        log_name = f"log.{solver}"
        complete_path = os.path.join(path, log_name)

        if os.path.exists(complete_path):
            try:
                os.remove(complete_path)
            except OSError as e:
                self.logger(f"Error occurred during deleting the old log file: {e}", text_color="#C8453F")
                if on_finish:
                    on_finish()
                return

        def start_simulation():
            try:
                with open(complete_path, "w") as log_file:
                    self.current_process = subprocess.Popen(
                        [solver],
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        cwd=path
                    )
                    self.logger(f"Simulation started. Process PID: {self.current_process.pid}", text_color="#1A181B")

                    status_code = self.current_process.wait()

                if status_code == 0:
                    self.logger("Simulation completed successfully.", text_color="#2E9E6B")
                elif status_code < 0:
                    self.logger(f"Simulation terminated by user (signal {-status_code}).", text_color="#F97316")
                else:
                    self.logger(f"Simulation ended with error code: {status_code}", text_color="#C8453F")

            except Exception as e:
                self.logger(f"Error during solver initialization: {e}", text_color="#C8453F")

            finally:
                self.current_process = None
                if on_finish:
                    on_finish()

        sim_thread = threading.Thread(target=start_simulation, daemon=True)
        sim_thread.start()


    # FUNCTION 4: Stop simulation
    def stop_simulation(self):
        proc = self.current_process
        if proc and proc.poll() is None:
            self.logger(f"Interrupting simulation process (PID: {proc.pid})...", text_color="#F97316")
            try:
                proc.terminate()
            except Exception as e:
                self.logger(f"Error while terminating the process: {e}", text_color="#C8453F")
        else:
            self.logger("No active simulation to interrupt.", text_color="#2E9E6B")


    # FUNCTION 5: Reset of the data read so far (new case selected / new run started)
    def register_reset_callback(self, callback):
        """ The GUI registers here what must be cleaned when the case state is reset """
        self._reset_callbacks.append(callback)

    def reset_case_state(self):
        """ Forgets residuals and postProcessing data and notifies the registered views.
        Must be called from the GUI thread. """
        self._residuals.reset()
        self._postprocessing.reset()
        self._last_read_error = None
        for callback in self._reset_callbacks:
            try:
                callback()
            except Exception as e:
                self.logger(f"Error while resetting the views: {e}", text_color="#C8453F")


    # FUNCTION 6: it reads ONLY the new lines of the log file and updates the residuals
    def read_new_residuals(self, log_path):
        """ Returns the whole residuals dictionary {"iterations": [...], "Ux": [...], ...}
        if new time steps have been read, otherwise None (nothing to redraw). """
        try:
            changed = self._residuals.read_new(log_path)
        except OSError as e:
            self._log_read_error(f"Error while reading the log file: {e}", text_color="#C8453F")
            return None
        self._last_read_error = None
        return self._residuals.data if changed else None

    def _log_read_error(self, message, text_color="#C8453F"):
        # The reader is called every second: do not repeat the same message
        if message != self._last_read_error:
            self._last_read_error = message
            self.logger(message, text_color=text_color)


    # FUNCTION 6b: link between the residuals (iterations) and the postProcessing data (time)
    def times_to_iterations(self, times):
        """ Iteration number of each time (nan if not found); None if no step has been logged yet """
        return self._residuals.iterations_for_times(times)

    def residual_step_count(self):
        """ Number of time steps read from the log so far """
        return len(self._residuals.data["iterations"])


    # FUNCTION 7: postProcessing tables (coefficients, probes...)
    def scan_postprocessing(self, case_path):
        """ List of the tables available in <case>/postProcessing ('functionObject/file') """
        return self._postprocessing.scan(case_path)

    def read_postprocessing(self, key):
        """ Returns ({"time": [...], "columns": {name: [...]}}, changed) for one source """
        return self._postprocessing.read(key)
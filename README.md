# OpenFOAM Dashboard

As a personal project, I had the goal to improve my Python skills while partially replicating the Star-ccm+ experience I'm used to in an open-source environment. The result is a lightweight desktop dashboard (Python + CustomTkinter) to launch an OpenFOAM solver and monitor it in real time: live residuals, force coefficients, probes and the resources of your machine.

![OpenFOAM Dashboard Demo](demo.gif)

## Features

- **Case selection and checks** – pick a case folder; the dashboard verifies that `0`, `constant` and `system` exist and reads the solver name from the `application` entry of `system/controlDict`.
- **Start / Stop** – runs the solver inside the case folder, writes the output to `log.<solver>` and reports the exit status (completed, terminated by a signal, error code). The interface is locked while the simulation runs.
- **Live residuals** – initial residuals plotted against the iterations. Fields are discovered dynamically (`Ux`, `p`, `p_rgh`, `k`, `epsilon`, `alpha.water`, ...) and the log is read incrementally, so large logs stay responsive.
- **Coefficients and probes** – reads the tables written in `postProcessing/` (e.g. `forceCoeffs`, probes, `residuals`) and lets you choose the data source and which variables to plot.
  - X axis: **Iterations** (same axis as the residuals) or **Time**.
  - Linear or logarithmic scale.
- **System monitor** – CPU and RAM usage, with a colour warning when the memory gets critical (requires `psutil`, optional).
- **Status box** – messages from the back-end are shown in the sidebar.

## Requirements

- Python 3.9 or newer (with Tk support)
- A working OpenFOAM installation, **with its environment loaded in the terminal you use to start the dashboard** (the solver is launched by name, e.g. `simpleFoam`)
- Python packages:

| Package | Use |
| --- | --- |
| `customtkinter` | GUI |
| `matplotlib` | plots |
| `numpy` | data handling |
| `Pillow` | button icons |
| `psutil` | CPU/RAM monitor (optional) |

On Debian/Ubuntu Tk may need to be installed separately:

```bash
sudo apt install python3-tk
```

## Installation

```bash
git clone https://github.com/<your-user>/<your-repo>.git
cd <your-repo>
pip install customtkinter matplotlib numpy pillow psutil
```

## Usage

1. Open a terminal and load the OpenFOAM environment, for example:
   ```bash
   source /opt/openfoam<version>/etc/bashrc
   ```
2. Start the dashboard **from the project folder** (theme and icons are looked up with relative paths):
   ```bash
   python Main.py
   ```
3. Click **Browse** and select the case folder. The case status and the solver are shown in the sidebar.
4. Press **Start** to run the simulation, **Stop** to terminate it.
5. Follow the **Residuals** tab during the run. In **Coefficients / Probes** choose a source, tick the variables to show, and select Iterations or Time for the X axis.

The Coefficients / Probes tab also works on a case that has already been computed: selecting the folder is enough.

## Project structure

```
.
├── Main.py              # application entry point, builds the window and the shared runner
├── sidebar.py           # left panel: case selection, Start/Stop, status messages, CPU/RAM
├── control_frame.py     # plots: residuals tab and coefficients/probes tab
├── openfoam_backend.py  # solver process, incremental log parser, postProcessing reader
├── Theme.json           # optional CustomTkinter theme
├── Pictures/            # optional Start_Button.png and Stop_Button.png
```

## Notes and limitations

- Developed on Linux.
- **Testing is still undergoing.**

## License

This project is released under the **MIT** license.

## Author

Gabriele

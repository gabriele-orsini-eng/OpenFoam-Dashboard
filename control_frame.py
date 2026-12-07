#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Fri Aug 14 11:35:54 2026

@author: gabriele
"""

import os
import numpy as np
import customtkinter as ctk
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# =====================================================================
# Constants
# =====================================================================

UPDATE_INTERVAL_MS = 1000     # refresh period of the plots
POST_SCAN_EVERY = 3           # the postProcessing folder is scanned every N refreshes
NO_SOURCE_TEXT = "No data"
X_ITERATIONS = "Iterations"   # same x axis of the residuals (needs the solver log)
X_TIME = "Time"               # physical time written in the postProcessing files
RESIDUALS_TAB = "Residuals"
POST_TAB = "Coefficients / Probes"
LEGEND_STYLE = dict(facecolor="#cad6e2", edgecolor="none", labelcolor="#1A181B")


class ControlFrame(ctk.CTkFrame):

    def __init__(self, master, runner, **kwargs):
        super().__init__(master, **kwargs)

        self.runner = runner
        self._after_id = None
        self._tick = 0
        self._last_loop_error = None
        self._last_step_count = -1     # steps of the log used for the last redraw of the post plot

        # Configure layout grid weights to make the tabs stretchable
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.tabview = ctk.CTkTabview(self)
        self.tabview.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        tab_residuals = self.tabview.add(RESIDUALS_TAB)
        tab_post = self.tabview.add(POST_TAB)

        self._build_residuals_tab(tab_residuals)
        self._build_post_tab(tab_post)

        # The runner calls clear_plots() when a new case is selected or a new run starts:
        # the sidebar does not need to know anything about the plots
        self.runner.register_reset_callback(self.clear_plots)

        # Trigger the automatic loop background refresher task
        self.update_plot_loop()

    # =================================================================
    # Construction of the two tabs
    # =================================================================

    def _make_figure(self, parent, title, xlabel, ylabel, log_scale):
        """ Dark Matplotlib figure embedded in `parent`. Returns (fig, ax, canvas) """
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        # facecolor matches standard CustomTkinter dark background aesthetics
        fig = Figure(figsize=(6, 4), facecolor="#EDF1F5")
        ax = fig.add_subplot(111)
        ax.set_facecolor("#EDF1F5")
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        ax.spines['bottom'].set_color("#C3D1DE")
        ax.spines['left'].set_color("#C3D1DE")
        ax.set_title(title, color="#1A181B", fontsize=12, pad=10)
        ax.set_xlabel(xlabel, color="#1A181B", fontsize=10)
        ax.set_ylabel(ylabel, color="#1A181B", fontsize=10)
        if log_scale:
            ax.set_yscale("log")
        ax.tick_params(colors="#1A181B")
        ax.grid(True, which="both", linestyle="--", alpha=0.3, color="gray")

        canvas = FigureCanvasTkAgg(fig, master=parent)
        canvas.get_tk_widget().grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
        return fig, ax, canvas

    def _build_residuals_tab(self, tab):
        # OpenFOAM residuals require logarithmic scale
        self.fig, self.ax, self.canvas = self._make_figure(
            tab, "OpenFOAM Residuals Trends", "Iterations", "Residuals Value", log_scale=True
        )
        # Dictionary to quickly update active plot line instances
        self.lines = {}

    def _build_post_tab(self, tab):
        tab.grid_columnconfigure(0, weight=0)    # controls: fixed width
        tab.grid_columnconfigure(1, weight=1)    # plot: takes the rest
        tab.grid_rowconfigure(0, weight=1)

        # ---- left panel: data source + variables
        panel = ctk.CTkFrame(tab, width=250, corner_radius=8)
        panel.grid(row=0, column=0, padx=(0, 10), pady=0, sticky="ns")
        panel.grid_propagate(False)
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(panel, text="Data source", font=("Roboto", 13, "bold")).grid(
            row=0, column=0, padx=15, pady=(15, 5), sticky="w")

        self.source_menu = ctk.CTkOptionMenu(
            panel, values=[NO_SOURCE_TEXT], command=self._on_source_selected, dynamic_resizing=False)
        self.source_menu.grid(row=1, column=0, padx=15, pady=(0, 10), sticky="ew")

        ctk.CTkLabel(panel, text="Variables", font=("Roboto", 13, "bold")).grid(
            row=2, column=0, padx=15, pady=(10, 5), sticky="w")

        self.vars_scroll = ctk.CTkScrollableFrame(panel)
        self.vars_scroll.grid(row=3, column=0, padx=10, pady=(0, 10), sticky="nsew")

        ctk.CTkLabel(panel, text="X axis", font=("Roboto", 13, "bold")).grid(
            row=4, column=0, padx=15, pady=(5, 5), sticky="w")

        self.x_selector = ctk.CTkSegmentedButton(
            panel, values=[X_ITERATIONS, X_TIME], command=self._on_xaxis_changed)
        self.x_selector.set(X_ITERATIONS)
        self.x_selector.grid(row=5, column=0, padx=15, pady=(0, 10), sticky="ew")

        self.log_switch = ctk.CTkSwitch(panel, text="Log scale", command=self._on_scale_toggle)
        self.log_switch.grid(row=6, column=0, padx=15, pady=(0, 15), sticky="w")

        # ---- right side: plot (linear scale)
        plot_frame = ctk.CTkFrame(tab, fg_color="transparent")
        plot_frame.grid(row=0, column=1, sticky="nsew")
        self.post_fig, self.post_ax, self.post_canvas = self._make_figure(
            plot_frame, "Coefficients / Probes", X_ITERATIONS, "Value", log_scale=False
        )

        # State of the view
        self._post_sources = []          # sources found in postProcessing
        self._selected_source = None
        self._preferred_source = None    # re-selected automatically after a reset
        self._post_lines = {}            # column name -> Line2D (one per variable)
        self._post_vars = {}             # column name -> BooleanVar of its checkbox
        self._post_checkboxes = []
        self._post_built = False
        self._post_last = None           # last data read: {"time": [...], "columns": {...}}

    # =================================================================
    # Update loop
    # =================================================================

    def update_plot_loop(self):
        """ Single timer for both tabs: it reads only the NEW data at every refresh """
        try:
            self._update_residuals()
            self._update_postprocessing()
        except Exception as e:
            # Keep the timer alive, but do not repeat the same message every second
            message = f"Plot update error: {e}"
            if message != self._last_loop_error:
                self._last_loop_error = message
                self.runner.logger(message)

        self._tick += 1
        self._after_id = self.after(UPDATE_INTERVAL_MS, self.update_plot_loop)

    def destroy(self):
        # Cancel the pending timer, otherwise Tk may complain when the window is closed
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        super().destroy()

    # =================================================================
    # Residuals tab
    # =================================================================

    def _update_residuals(self):
        path = self.runner.folder_path
        solver = self.runner.solver
        if not (path and solver):
            return

        complete_log_path = os.path.join(path, f"log.{solver}")
        if os.path.exists(complete_log_path):
            # None when no new time step has been written: no redraw needed
            data = self.runner.read_new_residuals(complete_log_path)
            if data is not None:
                self.refresh_canvas_lines(data)

    def refresh_canvas_lines(self, data):
        """ Updates the canvas lines values dynamically and triggers redraws """
        if not data:
            return

        iterations = data.get("iterations", [])
        if not iterations:
            return

        new_line_added = False

        # Iterate over all fields parsed dynamically
        for key, values in data.items():
            if key == "iterations":
                continue

            # If the variable sequence isn't on the graph yet, initialize it
            if key not in self.lines:
                self.lines[key], = self.ax.plot([], [], label=key, linewidth=1.5)
                new_line_added = True

            # None -> nan: the curve is interrupted where the field was not solved
            self.lines[key].set_data(iterations, np.array(values, dtype=float))

        # The legend is rebuilt only when a new variable appears
        if new_line_added:
            self.ax.legend(**LEGEND_STYLE)

        self.ax.relim()
        self.ax.autoscale_view()
        self.canvas.draw_idle()

    # =================================================================
    # Explicit clean-up (called through runner.reset_case_state)
    # =================================================================

    def clear_plots(self):
        """ Removes every curve/legend and forgets the selected source """
        # Residuals
        for line in self.lines.values():
            line.remove()
        self.lines.clear()
        self._remove_legend(self.ax)
        self._reset_limits(self.ax, log_scale=True)
        self.canvas.draw_idle()

        # Coefficients / probes
        self._post_sources = []
        self._selected_source = None
        self.source_menu.configure(values=[NO_SOURCE_TEXT])
        self.source_menu.set(NO_SOURCE_TEXT)
        self._clear_post_view()

    @staticmethod
    def _remove_legend(ax):
        legend = ax.get_legend()
        if legend:
            legend.remove()

    @staticmethod
    def _reset_limits(ax, log_scale):
        # auto=True keeps the autoscale active for the next data
        ax.set_xlim(0, 1, auto=True)
        ax.set_ylim(1e-8 if log_scale else 0, 1, auto=True)

    # =================================================================
    # Coefficients / Probes tab
    # =================================================================

    def _update_postprocessing(self):
        path = self.runner.folder_path
        if not path:
            return

        # Look for new files only from time to time (cheap, but not needed every second)
        if self._tick % POST_SCAN_EVERY == 0:
            sources = self.runner.scan_postprocessing(path)
            if sources != self._post_sources:
                self._apply_sources(sources)

        self._update_selected_source()

    def _apply_sources(self, sources):
        self._post_sources = list(sources)

        if not sources:
            self._selected_source = None
            self.source_menu.configure(values=[NO_SOURCE_TEXT])
            self.source_menu.set(NO_SOURCE_TEXT)
            self._clear_post_view()
            return

        self.source_menu.configure(values=sources)
        if self._selected_source in sources:
            return    # the current choice is still valid

        choice = self._preferred_source if self._preferred_source in sources else sources[0]
        self.source_menu.set(choice)
        self._select_source(choice)

    def _on_source_selected(self, key):
        if key in self._post_sources:
            self._select_source(key)

    def _select_source(self, key):
        self._selected_source = key
        self._preferred_source = key
        self._clear_post_view()
        self._update_selected_source()

    def _update_selected_source(self):
        """ Reads the new rows of the selected source and updates only the visible curves """
        if not self._selected_source:
            return

        data, changed = self.runner.read_postprocessing(self._selected_source)
        if data is None or not data["columns"]:
            return    # file without data rows yet

        if not self._post_built:
            self._build_post_columns(list(data["columns"]))
            changed = True

        self._post_last = data

        # With the iterations axis the points are placed using the "Time = ..." lines of the log:
        # when the log advances, points that had no match yet may now be drawable
        # (only worth doing while the tab is visible)
        step_count = self.runner.residual_step_count()
        if (self.x_selector.get() == X_ITERATIONS and step_count != self._last_step_count
                and self.tabview.get() == POST_TAB):
            changed = True
            self._last_step_count = step_count

        if changed:
            self._refresh_post_lines()

    def _build_post_columns(self, names):
        """ One curve and one checkbox per variable; only the first one is visible """
        for index, name in enumerate(names):
            line, = self.post_ax.plot([], [], label=name, linewidth=1.5)
            line.set_visible(index == 0)
            self._post_lines[name] = line

            var = ctk.BooleanVar(value=(index == 0))
            checkbox = ctk.CTkCheckBox(self.vars_scroll, text=name, variable=var,
                                       command=self._on_post_toggle)
            checkbox.pack(anchor="w", padx=5, pady=3)
            self._post_vars[name] = var
            self._post_checkboxes.append(checkbox)

        self._post_built = True
        self._update_post_legend()

    def _post_x_values(self, data):
        """ X values of the post-processing points: iterations (like the residuals) or time """
        times = np.asarray(data["time"], dtype=float)
        if self.x_selector.get() == X_ITERATIONS:
            iterations = self.runner.times_to_iterations(times)   # None: no log available
            if iterations is not None:
                self.post_ax.set_xlabel(X_ITERATIONS)
                return iterations
            self.post_ax.set_xlabel("Time (solver log not available)")
            return times
        self.post_ax.set_xlabel(X_TIME)
        return times

    def _set_post_line_data(self, line, x_values, y_values):
        # Points without a matching iteration (nan) are not drawn
        y_values = np.asarray(y_values, dtype=float)
        valid = np.isfinite(x_values)
        line.set_data(x_values[valid], y_values[valid])

    def _refresh_post_lines(self):
        data = self._post_last
        x_values = self._post_x_values(data)
        for name, line in self._post_lines.items():
            if line.get_visible():
                self._set_post_line_data(line, x_values, data["columns"][name])
        self._rescale_post()

    def _on_post_toggle(self):
        """ Show/hide a curve: no file is read again, data are already in memory """
        data = self._post_last
        x_values = self._post_x_values(data) if data else None
        for name, line in self._post_lines.items():
            visible = bool(self._post_vars[name].get())
            line.set_visible(visible)
            if visible and data:
                self._set_post_line_data(line, x_values, data["columns"][name])
        self._update_post_legend()
        self._rescale_post()

    def _on_xaxis_changed(self, _value=None):
        """ Iterations <-> Time: data are already in memory, only the x values change """
        if self._post_last:
            self._refresh_post_lines()
        else:
            self.post_ax.set_xlabel(self.x_selector.get())
            self.post_canvas.draw_idle()

    def _on_scale_toggle(self):
        self.post_ax.set_yscale("log" if self.log_switch.get() else "linear")
        self._rescale_post()

    def _rescale_post(self):
        # Hidden curves do not take part in the axis limits
        self.post_ax.relim(visible_only=True)
        self.post_ax.autoscale_view()
        self.post_canvas.draw_idle()

    def _update_post_legend(self):
        self._remove_legend(self.post_ax)
        handles = [line for line in self._post_lines.values() if line.get_visible()]
        if handles:
            self.post_ax.legend(handles=handles, labels=[h.get_label() for h in handles], **LEGEND_STYLE)

    def _clear_post_view(self):
        """ Empties the plot and the list of checkboxes of the Coefficients / Probes tab """
        for line in self._post_lines.values():
            line.remove()
        self._post_lines.clear()
        self._post_vars.clear()
        for checkbox in self._post_checkboxes:
            checkbox.destroy()
        self._post_checkboxes.clear()

        self._remove_legend(self.post_ax)
        self._reset_limits(self.post_ax, log_scale=bool(self.log_switch.get()))
        self.post_canvas.draw_idle()

        self._post_built = False
        self._post_last = None
        self._last_step_count = -1
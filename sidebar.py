#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Fri Aug 14 11:35:13 2026

@author: gabriele
"""

# =====================================================================
# 2.0 Modules Import
# =====================================================================

import customtkinter as ctk
from tkinter import filedialog
from PIL import Image

# psutil is optional: without it only the resources monitor is disabled
try:
    import psutil
except ImportError:
    psutil = None

# =====================================================================
# 2.1 Definition of the Class which will manage the lateral sidebar
# =====================================================================

class SidebarFrame(ctk.CTkFrame):

    def __init__(self, master, runner, **kwargs):
        # Do the original operation (frame) before building components
        super().__init__(master, **kwargs)
        self.runner = runner
        self._metrics_after_id = None

        # Avoid the frame size reduction
        self.grid_propagate(False)

        # Set up of the internal column to allow button widening
        self.grid_columnconfigure(0, weight=1)

        # Row 6 is an empty "spring": it takes all the free height, so the
        # resources monitor (row 7) always stays at the bottom and is never cut
        self.grid_rowconfigure(6, weight=1)

        # ROW 0: Folder selection (dedicated invisible sub-frame for entry + button)
        self.folder_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.folder_frame.grid(row=0, column=0, padx=20, pady=20, sticky="ew")
        self.folder_frame.grid_columnconfigure(0, weight=1)
        self.folder_frame.grid_columnconfigure(1, weight=0)

        # Text window that shows the selected path
        self.entry_path = ctk.CTkEntry(self.folder_frame, placeholder_text="No folder...")
        self.entry_path.grid(row=0, column=0, padx=(0, 5), sticky="ew")

        # Browse button to navigate through PC's folders
        self.btn_browse = ctk.CTkButton(self.folder_frame, text="Browse", text_color="#EDF1F5", fg_color="#5d4655", hover_color="#382a33", width=70, command=self.folder_selection)
        self.btn_browse.grid(row=0, column=1, padx=(5, 0), sticky="ew")

        # Pictures loading with fallback mechanism to avoid crashes if files are missing
        icon_warning = None

        try:
            immagine_start = Image.open("./Pictures/Start_Button.png")
            immagine_stop = Image.open("./Pictures/Stop_Button.png")
            icon_start = ctk.CTkImage(light_image=immagine_start, dark_image=immagine_start, size=(30, 30))
            icon_stop = ctk.CTkImage(light_image=immagine_stop, dark_image=immagine_stop, size=(40, 40))
        except FileNotFoundError:
            icon_warning = "Warning: Button icons not found. Using text-based buttons instead."
            icon_start = None
            icon_stop = None

        # ROW 1: Label to visualize the validity status of the case folder
        self.label_stato = ctk.CTkLabel(self, text="Select an OpenFOAM case", corner_radius=6, fg_color="#EDF1F5", text_color="#F97316")
        self.label_stato.grid(row=1, column=0, padx=20, pady=10, sticky="ew")

        # ROW 2: Label to visualize the solver used in the controlDict file
        self.label_stato_sol = ctk.CTkLabel(self, text="Solver: Unknown", corner_radius=6, fg_color="#EDF1F5", text_color="#F97316")
        self.label_stato_sol.grid(row=2, column=0, padx=20, pady=10, sticky="ew")

        # ROW 3: Start button
        self.button_start = ctk.CTkButton(
            self,
            text="Start" if not icon_start else "",
            command=self._on_start_clicked,
            height=47,
            image=icon_start
        )
        self.button_start.grid(row=3, column=0, padx=20, pady=(20, 10), sticky="ew")

        # ROW 4: Stop button
        self.button_stop = ctk.CTkButton(
            self,
            text="Stop" if not icon_stop else "",
            command=self.stop_command,
            fg_color="#E5484D",
            hover_color="#e85e63",
            height=40,
            image=icon_stop
        )
        self.button_stop.grid(row=4, column=0, padx=20, pady=(20, 10), sticky="ew")

        # ROW 5: Box for the system status (always visible)
        self.error_box = ctk.CTkFrame(
            self,
            border_width=0,
            corner_radius=6
        )

        self.error_box.grid(row=5, column=0, padx=20, pady=(10, 10), sticky="ew")

        self.label_error_system = ctk.CTkLabel(
            master=self.error_box,
            text="System status",
            wraplength=250
        )
        self.label_error_system.pack(padx=15, pady=15, fill="both", expand=True)

        if icon_warning:
            self.show_system_error(icon_warning, text_color="#f0a44b")

        # Link creation between the GUI and backend
        self.runner.logger = self.show_system_error

        # ROW 6: spring (see above, no widget needed)

        # ROW 7: PC resources monitor, grouped in a single container at the bottom
        self.metrics_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.metrics_frame.grid(row=7, column=0, padx=20, pady=(0, 20), sticky="sew")
        self.metrics_frame.grid_columnconfigure(0, weight=1)

        # CPU
        self.cpu_label = ctk.CTkLabel(self.metrics_frame, text="CPU: 0.0%", font=("Roboto", 12, "bold"))
        self.cpu_label.grid(row=0, column=0, pady=(0, 2), sticky="ew")

        self.cpu_bar = ctk.CTkProgressBar(self.metrics_frame, height=8)
        self.cpu_bar.set(0)
        self.cpu_bar.grid(row=1, column=0, pady=(0, 8), sticky="ew")

        # RAM
        self.ram_label = ctk.CTkLabel(self.metrics_frame, text="RAM: 0.0 / 0.0 GB (0%)", font=("Roboto", 12, "bold"))
        self.ram_label.grid(row=2, column=0, pady=(0, 2), sticky="ew")

        self.ram_bar = ctk.CTkProgressBar(self.metrics_frame, height=8)
        self.ram_bar.set(0)
        self.ram_bar.grid(row=3, column=0, sticky="ew")

        if psutil is None:
            self.cpu_label.configure(text="CPU: n/a (psutil not installed)", text_color="#1A181B")
            self.ram_label.configure(text="RAM: n/a (psutil not installed)", text_color="#1A181B")
        else:
            # First dummy lecture (the first value of cpu_percent is meaningless)
            psutil.cpu_percent(interval=None)

            # Start the update cycle
            self.update_metrics()

# =====================================================================
# 2.2 Definition of the Fuctions that will be used in the Dashboard
# =====================================================================

    # FUNCTION 1: Manage the opening of the dialog box to choose the folder
    def folder_selection(self):
        path = filedialog.askdirectory()
        if path:
            self.entry_path.delete(0, ctk.END)
            self.entry_path.insert(0, path)

            self.runner.folder_path = path

            # New case: forget the data of the previous one (the plots are cleaned by the runner callbacks)
            self.runner.reset_case_state()

            # Delete the old status message
            self.reset_system_status()

            # Check structure before searching for the solver
            if self.check_folder_structure(path):
                self.update_solver_label(path)
            else:
                self.runner.solver = None
                self.label_stato_sol.configure(text="Solver: Cannot check", text_color="#1A181B")


    # FUNCTION 2: Verify if the selected folder is a valid case
    def check_folder_structure(self, path):
        correct_structure = self.runner.check_folder(path)
        if correct_structure:
            self.label_stato.configure(text="Valid OpenFOAM Case", text_color="#2E9E6B")
            return True
        else:
            self.label_stato.configure(text="Error: folder 0, constant or system missing", text_color="#C8453F")
            return False

    # FUNCTION 3: Check the controlDict file to find the solver name
    def update_solver_label(self, path):
        solver_used = self.runner.check_solver(path)
        if solver_used:
            self.runner.solver = solver_used
            self.label_stato_sol.configure(text=f"Solver: {solver_used}", text_color="#1A181B")
        else:
            self.runner.solver = None
            self.label_stato_sol.configure(text="Solver not found!", text_color="#C8453F")

    # FUNCTION 4: Safely read the file path from entry widget
    def get_folder_path(self):
        return self.entry_path.get()

    # FUNCTION 5: Start button management
    def _on_start_clicked(self):
        path = self.get_folder_path()
        if not path:
            self.show_system_error("Please select a folder first!", text_color="#F97316")
            return

        self.runner.folder_path = path
        solver = self.runner.check_solver(path)
        if not solver:
            self.show_system_error("No valid solver to run!", text_color="#C8453F")
            return

        self.runner.solver = solver

        # New run: clean the data/plots of the previous one BEFORE the solver starts writing
        self.runner.reset_case_state()

        # UI update
        self.reset_system_status()
        self.entry_path.configure(state="disabled")
        self.button_start.configure(state="disabled")
        self.button_stop.configure(state="normal")

        self.update_idletasks()

        # start the simulation
        self.runner.run_command(
            solver=solver,
            path=path,
            on_finish=self._on_simulation_finished
        )

    # FUNCTION 6: Stop button management
    def stop_command(self):

        self.button_stop.configure(state="disabled")
        self.runner.stop_simulation()

    def _on_simulation_finished(self):

        self.after(0, self._restore_ui_state)

    def _restore_ui_state(self):

        self.entry_path.configure(state="normal")
        self.button_start.configure(state="normal")
        self.button_stop.configure(state="disabled")


    # FUNCTION 7: System error message
    def show_system_error(self, message, text_color="#C8453F"):
        self.after(0, lambda: self.label_error_system.configure(text=message, text_color=text_color))


    # FUNCTION 8: Box system status reset
    def reset_system_status(self):
        """ Resets the label to the default neutral status text """
        self.label_error_system.configure(text="System status", text_color="#1a181b")

    # FUNCTION 9: PC resources data
    def update_metrics(self):
        # 1. CPU reading (interval=None does NOT block the GUI)
        cpu_usage = psutil.cpu_percent(interval=None)
        self.cpu_label.configure(text=f"CPU: {cpu_usage:.1f}%")
        self.cpu_bar.set(cpu_usage / 100.0)

        # 2. RAM reading: "used" = total - available, consistent with the percentage
        ram = psutil.virtual_memory()
        used_gb = (ram.total - ram.available) / (1024 ** 3)
        total_gb = ram.total / (1024 ** 3)
        ram_percent = ram.percent

        self.ram_label.configure(text=f"RAM: {used_gb:.1f} / {total_gb:.1f} GB ({ram_percent:.0f}%)")
        self.ram_bar.set(ram_percent / 100.0)

        # Dynamic colour if the RAM exceeds 85% (OOM warning for OpenFOAM)
        if ram_percent > 85:
            self.ram_bar.configure(progress_color="#C8453F") # Red
        elif ram_percent > 70:
            self.ram_bar.configure(progress_color="#F97316") # Orange
        else:
            self.ram_bar.configure(progress_color="#382a33")

        # Update every 1000 ms (1 second)
        self._metrics_after_id = self.after(1000, self.update_metrics)

    def destroy(self):
        # Cancel the pending timer, otherwise Tk may complain when the window is closed
        if self._metrics_after_id is not None:
            try:
                self.after_cancel(self._metrics_after_id)
            except Exception:
                pass
            self._metrics_after_id = None
        super().destroy()

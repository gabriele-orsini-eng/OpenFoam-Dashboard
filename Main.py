#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Sun Jul 26 16:14:55 2026

@author: gabriele
"""

# =====================================================================
# 1.0 Modules Import
# =====================================================================

import customtkinter as ctk
from sidebar import SidebarFrame
from control_frame import ControlFrame
from openfoam_backend import OpenFoamRunner

# Try loading the custom JSON theme with a safe default fallback
try:
    ctk.set_default_color_theme("Theme.json")
except Exception as e:
    print("System Warning: Could not load Theme.json")
    ctk.set_default_color_theme("blue")
    

# =====================================================================
# 1.1 Main Application Initialization
# =====================================================================

app = ctk.CTk()
app.title("OpenFOAM Dashboard")
app.geometry("1900x1080")

runner = OpenFoamRunner()

# =====================================================================
# 1.2 GUI Construction
# =====================================================================

# Main window grid layout weights configurations
app.grid_columnconfigure(0, weight=0) # Sidebar keeps a fixed width
app.grid_columnconfigure(1, weight=1) # Control frame expands to fill remaining space
app.grid_rowconfigure(0, weight=1)

# Sideframe for the button and folder verifications
app.sidebar_frame = SidebarFrame(app, runner=runner, width=400, corner_radius=0, fg_color="#cad6e2")
app.sidebar_frame.grid(row=0, column=0, padx=0, pady=0, sticky="nsew")

# Additional frame for graphs
app.control_frame = ControlFrame(app, runner=runner, fg_color="#EDF1F5")
app.control_frame.grid(row=0, column=1, padx=20, pady=20, sticky="nsew")

# Run tkinter main application loop
app.mainloop()

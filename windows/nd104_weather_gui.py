#!/usr/bin/env python3
import ctypes
import json
import math
import os
import platform
import re
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import nd104_weather_windows as core

APP_NAME = "Arctic Foxcast"
APP_TITLE = f"{APP_NAME} | Chilkey ND104"
THEMES = {
    "light": {
        "bg": "#eaf1f7", "panel": "#ffffff", "ink": "#0d1624",
        "muted": "#41566b", "accent": "#04567e", "accent_dark": "#104063", "accent_fg": "#ffffff",
        "danger": "#b3261e", "line": "#c3d3e2", "header": "#0b1626",
        "field": "#f6f9fc", "soft": "#eef3f8", "secondary": "#dce7f2",
    },
    "dark": {
        "bg": "#0b1626", "panel": "#12233a", "ink": "#eef4fb",
        "muted": "#a9bdd3", "accent": "#6b96c6", "accent_dark": "#8fb2db", "accent_fg": "#0b1626",
        "danger": "#b3261e", "line": "#2a4361", "header": "#0b1626",
        "field": "#0e1c30", "soft": "#16294a", "secondary": "#1e3452",
    },
}
STATUS_COLORS = {"checking": "#9fb3c8", "connected": "#3ddc84", "disconnected": "#ff5a4f"}
CLOCK_FORMAT_NAMES = {"12": "12-hour", "24": "24-hour", "both": "12-hour and 24-hour"}
HEADER_HEIGHT = 92
LICENSE_NAME = "MIT License with the Commons Clause"
APP_VERSION = "1.0.0"
BUILD_DATE = "2026-11-29"
PRIVACY_NOTES = (
    "No accounts, analytics, or tracking. Nothing is sent to the author of this app.",
    "Your WeatherAPI key and location stay on this PC. The key is encrypted for your Windows account.",
    "The only data sent over the internet is your location and API key, sent over HTTPS to WeatherAPI.com to get the weather.",
    "Weather data and icons are provided by WeatherAPI.com for general information only. Do not rely on them for safety decisions.",
)
WHATS_NEW = (
    "New name, a new Arctic tundra logo, and a larger Arctic Foxcast title.",
    "One date and time format everywhere, following your 12-hour or 24-hour setting.",
    "An error log you can view, copy, and clear, with the likely reason when the keyboard cannot be found.",
    "This About tab, a read me, the license, and third-party notices inside the app.",
    "Weather icons, a last update line, and a Last run column for scheduled updates.",
)
EMPTY_LOG_TEXT = "No errors have been logged. Failures from this app and from scheduled updates will appear here."
DISCLAIMER = f"{APP_NAME} is an independent app, not affiliated with Chilkey or WeatherAPI.com. Provided as is, without warranty or liability."
UI_SETTINGS_PATH = core.CONFIG_DIR / "ui-settings.json"


def resource_path(relative_path):
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base_path / relative_path


def bundled_text(name, fallback):
    for path in (resource_path(name), Path(__file__).resolve().parent.parent / name):
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            continue
    return fallback


def license_text():
    return bundled_text("LICENSE", "The license text could not be loaded. See the LICENSE file that came with the app.")


def render_markdown(text, source):
    text.tag_configure("h1", font=("Segoe UI", 15, "bold"), spacing1=10, spacing3=6)
    text.tag_configure("h2", font=("Segoe UI", 12, "bold"), spacing1=12, spacing3=4)
    text.tag_configure("h3", font=("Segoe UI", 10, "bold"), spacing1=8)
    text.tag_configure("code", font=("Consolas", 9))
    in_code = False
    for raw in source.splitlines():
        if raw.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            text.insert("end", raw + "\n", "code")
            continue
        if raw.lstrip().startswith("|"):
            if re.fullmatch(r"\s*\|[\s:|-]+\|?\s*", raw):
                continue
            raw = "    ".join(cell.strip() for cell in raw.strip().strip("|").split("|"))
        raw = re.sub(r"!\[([^\]]*)\]\([^)]*\)", lambda match: f"[Image: {match.group(1)}]" if match.group(1) else "", raw)
        raw = re.sub(r"^\s*>\s?", "", raw)
        heading = re.match(r"^(#{1,3})\s+(.*)", raw)
        line = heading.group(2) if heading else re.sub(r"^(\s*)[-*]\s+", lambda match: match.group(1) + "\u2022 ", raw)
        line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", line).replace("**", "").replace("`", "")
        text.insert("end", line + "\n", f"h{len(heading.group(1))}" if heading else ())


def reflow_license(text):
    paragraphs = text.strip().split("\n\n")
    return "\n\n".join(p if p.startswith("Copyright") else " ".join(p.split()) for p in paragraphs)


def clock_style(setting):
    return "24" if setting == "24" else "12"


def format_when(when, clock="12"):
    date = f"{when:%b} {when.day}, {when.year}"
    if clock == "24":
        return f"{date} {when:%H:%M}"
    return f"{date} {when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


def format_last_run(info, clock="12"):
    if info is None:
        return "Unavailable"
    if info["when"] is None:
        return "Never"
    suffix = " (running)" if info["result"] == 0x41301 else "" if info["result"] in (0, 0x41300, 0x41303) else " (failed)"
    return format_when(info["when"], clock) + suffix


class ND104Manager(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1080x780")
        self.minsize(1040, 660)
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.iconbitmap(default=str(resource_path("assets/app.ico")))
        self.banner = None
        self.busy = False
        self.busy_dialog = None
        self.license_window = None
        self.readme_window = None
        self.notices_window = None
        self.error_log_window = None
        self.fox_icon = None
        self.scroll_canvases = []
        self.connection_state = None
        self.keyboard_connected = False
        self.tasks_loading = False
        self.tasks_stale = False
        self.keyboard_content = None
        self.bind_class("TButton", "<ButtonRelease-1>", self._release_pointer_focus, add="+")
        try:
            prefs = json.loads(UI_SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}
        self.preferences = prefs if isinstance(prefs, dict) else {}
        self.theme_name = self.preference("theme", tuple(THEMES), "light")
        self.colors = THEMES[self.theme_name]
        self.configure(bg=self.colors["bg"])
        self.weather_interval = tk.StringVar(value="1")
        self.time_interval = tk.StringVar(value="1")
        self.time_format = tk.StringVar(value=self.preference("time_format", ("12", "24", "both"), "both"))
        self.unit = tk.StringVar(value=self.preference("temperature_unit", ("F", "C"), "F"))
        self.last_weather = {}
        self.api_key = tk.StringVar()
        self.location = tk.StringVar()
        self.status = tk.StringVar(value="Checking ND104 connection...")
        self.error_text = tk.StringVar(value="")
        self.show_api_key = False
        self.last_update = tk.StringVar(value="Last update: none yet")
        self.last_manual_update = self.saved_update_time()
        self.last_runs = {}
        self.last_runs_loaded = False
        self.last_clock_sync = None
        self.weather_observed = ""
        self.task_items = {}
        self.weather_icons = {}
        self.weather_codes = None
        self.clock_time = tk.StringVar(value="--:--:--")
        self.clock_time_24 = tk.StringVar(value="--:--:--")
        self.clock_date = tk.StringVar(value="Local computer time")
        self.clock_location = tk.StringVar(value="")
        self.clock_timezone = tk.StringVar(value="Computer time zone")
        self.active_timezone = None
        self.last_time_sync = tk.StringVar(value="Keyboard clock not synced this session")
        self.weather_location = tk.StringVar(value="No weather loaded")
        self.weather_condition = tk.StringVar(value="Run a weather update to see current details")
        self.weather_temperature = tk.StringVar(value="--")
        self.weather_feels_like = tk.StringVar(value="--")
        self.weather_humidity = tk.StringVar(value="--")
        self.weather_wind = tk.StringVar(value="--")
        self.weather_high_low = tk.StringVar(value="--")
        self.weather_precipitation = tk.StringVar(value="--")
        self.weather_pressure = tk.StringVar(value="--")
        self.weather_visibility = tk.StringVar(value="--")
        self.weather_cloud_uv = tk.StringVar(value="--")
        self.weather_updated = tk.StringVar(value="")
        self._configure_style()
        self._load_saved_settings()
        self._build_layout()
        self.after(100, self.refresh_all)
        self.after(100, self.update_clock_display)
        self.after(1000, self.monitor_connection)

    def _release_pointer_focus(self, event=None):
        def release():
            try:
                self.tabs.focus_set()
            except (AttributeError, tk.TclError):
                pass
        self.after_idle(release)

    def preference(self, key, choices, default):
        value = self.preferences.get(key)
        return value if value in choices else default

    def saved_update_time(self):
        try:
            return datetime.fromisoformat(self.preferences["last_update"])
        except (KeyError, TypeError, ValueError):
            return None

    def _save_ui_preferences(self):
        UI_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.preferences.update(theme=self.theme_name, time_format=self.time_format.get(), temperature_unit=self.unit.get())
        if self.last_manual_update:
            self.preferences["last_update"] = self.last_manual_update.isoformat(timespec="seconds")
        temporary = UI_SETTINGS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.preferences), encoding="utf-8")
        temporary.replace(UI_SETTINGS_PATH)

    def _save_theme(self):
        self._save_ui_preferences()

    def _configure_style(self):
        c = self.colors
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=c["bg"])
        style.configure("Panel.TFrame", background=c["panel"])
        style.configure("TLabel", background=c["bg"], foreground=c["ink"], font=("Segoe UI", 10))
        style.configure("Panel.TLabel", background=c["panel"], foreground=c["ink"], font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=c["panel"], foreground=c["muted"], font=("Segoe UI", 9))
        style.configure("Status.TLabel", background=c["panel"], foreground=c["muted"], font=("Segoe UI", 9))
        style.configure("Fine.TLabel", background=c["panel"], foreground=c["muted"], font=("Segoe UI", 8))
        style.configure("Error.TLabel", background="#fff1ef", foreground="#8c1d12", font=("Segoe UI", 10, "bold"))
        style.configure("TRadiobutton", background=c["panel"], foreground=c["ink"])
        style.map("TRadiobutton", background=[("active", c["secondary"])])
        self._style_commands(style)
        style.configure("TMenubutton", background=c["secondary"], foreground=c["ink"], relief="flat", borderwidth=0, arrowsize=8, padding=(12, 8))
        style.map("TMenubutton", background=[("active", c["line"])])
        style.configure("Header.TMenubutton", background="#16314f", foreground="#eef4fb", relief="flat", borderwidth=0, arrowsize=8, padding=(12, 8))
        style.map("Header.TMenubutton", background=[("active", "#1f4468")])
        style.configure("TNotebook", background=c["bg"], borderwidth=0, bordercolor=c["line"], lightcolor=c["bg"], darkcolor=c["bg"])
        style.configure("TNotebook.Tab", background=c["secondary"], foreground=c["muted"], padding=(24, 12), font=("Segoe UI", 10, "bold"), bordercolor=c["line"], lightcolor=c["secondary"], darkcolor=c["secondary"])
        style.map("TNotebook.Tab", background=[("selected", c["panel"])], foreground=[("selected", c["accent"])], lightcolor=[("selected", c["panel"])], darkcolor=[("selected", c["panel"])])
        style.configure("Tasks.Treeview", background=c["field"], fieldbackground=c["field"], foreground=c["ink"], rowheight=30, font=("Segoe UI", 10), borderwidth=0)
        style.configure("Tasks.Treeview.Heading", background=c["secondary"], foreground=c["ink"], font=("Segoe UI", 9, "bold"), padding=(12, 10), relief="flat")
        style.map("Tasks.Treeview", background=[("selected", c["accent"])], foreground=[("selected", c["accent_fg"])])
        style.configure("TEntry", fieldbackground=c["field"], foreground=c["ink"], insertcolor=c["ink"], padding=8)
        style.configure("TScrollbar", background=c["secondary"], troughcolor=c["bg"], bordercolor=c["bg"], lightcolor=c["secondary"], darkcolor=c["secondary"], arrowcolor=c["muted"], gripcount=0)
        style.map("TScrollbar", background=[("active", c["line"])])
        style.configure("Link.TButton", background=c["panel"], foreground=c["accent"], bordercolor=c["panel"], lightcolor=c["panel"], darkcolor=c["panel"], relief="flat", borderwidth=0, padding=(6, 2), font=("Segoe UI", 9, "underline"), focuscolor=c["accent"])
        link_states = [("active", c["panel"]), ("pressed", c["panel"])]
        style.map("Link.TButton", background=link_states, bordercolor=link_states, lightcolor=link_states, darkcolor=link_states, foreground=[("active", c["accent_dark"]), ("pressed", c["accent_dark"])])
        style.configure("TSpinbox", fieldbackground=c["field"], foreground=c["ink"], padding=6)
        style.configure("Horizontal.TProgressbar", troughcolor=c["line"], background=c["accent"], thickness=5)

    def _style_commands(self, style):
        colors = self.colors
        for name, normal, hover, pressed, ink in (
            ("TButton", colors["secondary"], colors["line"], colors["line"], colors["ink"]),
            ("Accent.TButton", colors["accent"], colors["accent_dark"], colors["header"], colors["accent_fg"]),
            ("Danger.TButton", colors["danger"], "#8f1e18", "#701611", "#ffffff"),
        ):
            style.configure(name, background=normal, foreground=ink, bordercolor=normal, lightcolor=normal, darkcolor=normal, relief="flat", borderwidth=1, focuscolor=ink, focusthickness=1, padding=(14, 8), font=("Segoe UI Semibold", 10))
            states = [("disabled", colors["soft"]), ("pressed", pressed), ("active", hover)]
            style.map(name, background=states, bordercolor=states, lightcolor=states, darkcolor=states, relief=[("pressed", "flat")], foreground=[("disabled", colors["muted"]), ("pressed", "#ffffff" if name == "Accent.TButton" else ink)])

    def _load_saved_settings(self):
        try:
            settings, location = core.load_settings()
            self.location.set(location or "")
            self.clock_location.set(location or "Computer location")
            self.api_key.set(settings.get("api_key", ""))
            self.saved_key_available = bool(settings.get("api_key"))
        except (OSError, RuntimeError):
            self.saved_key_available = False

    def _build_layout(self):
        header = tk.Canvas(self, height=HEADER_HEIGHT, bg=self.colors["header"], highlightthickness=0)
        header.pack(fill="x")
        if self.banner is None:
            self.banner = tk.PhotoImage(master=self, file=str(resource_path("assets/header-banner.png")))
            self.wordmark = tk.PhotoImage(master=self, file=str(resource_path("assets/tundra-logo-header.png")))
            self.title_art = tk.PhotoImage(master=self, file=str(resource_path("assets/title-wordmark.png")))
        middle = HEADER_HEIGHT // 2
        status_row, label_row = 32, 68
        header.create_image(0, 0, image=self.banner, anchor="nw")
        header.create_image(22, middle, image=self.wordmark, anchor="w")
        title_item = header.create_image(0, middle, image=self.title_art, anchor="center")
        label_item = header.create_text(0, label_row, text="ND104  /  DESKTOP", anchor="center", fill="#9fc4e6", font=("Segoe UI", 9, "bold"))

        pill = tk.Frame(header, bg=self.colors["header"], padx=12, pady=7)
        self.connection_dot = tk.Canvas(pill, width=12, height=12, bg=self.colors["header"], highlightthickness=0)
        self.connection_dot.pack(side="left", padx=(0, 8))
        self.connection_dot.create_oval(1, 1, 11, 11, fill=STATUS_COLORS["checking"], outline="")
        self.connection_text = tk.Label(pill, text="Checking device", bg=self.colors["header"], fg="#eef4fb", font=("Segoe UI", 9, "bold"))
        self.connection_text.pack(side="left")
        labels = {"light": "Light", "dark": "Dark"}
        self.mode_button = ttk.Menubutton(header, text="◐  Theme: " + labels[self.theme_name], style="Header.TMenubutton", takefocus=True)
        self.mode_menu = tk.Menu(self.mode_button, tearoff=False)
        self.mode_choice = tk.StringVar(value=self.theme_name)
        for mode, label in labels.items():
            self.mode_menu.add_radiobutton(label=label, value=mode, variable=self.mode_choice, command=lambda value=mode: self.set_theme(value))
        self.mode_button.configure(menu=self.mode_menu)
        menu_item = header.create_window(0, status_row, window=self.mode_button, anchor="e")
        pill_item = header.create_window(0, status_row, window=pill, anchor="e")

        def place_controls(event):
            right = event.width - 22
            pill_right = right - self.mode_button.winfo_reqwidth() - 12
            header.coords(title_item, event.width // 2, middle)
            header.coords(menu_item, right, status_row)
            header.coords(pill_item, pill_right, status_row)
            header.coords(label_item, pill_right - pill.winfo_reqwidth() // 2, label_row)
        header.bind("<Configure>", place_controls)

        self.error_bar = ttk.Label(self, textvariable=self.error_text, style="Error.TLabel", wraplength=880, padding=(18, 10))
        self.error_bar.pack_forget()

        status_bar = ttk.Frame(self, style="Panel.TFrame", padding=(18, 8))
        status_bar.pack(fill="x", side="bottom")
        status_row_frame = ttk.Frame(status_bar, style="Panel.TFrame")
        status_row_frame.pack(fill="x")
        ttk.Label(status_row_frame, textvariable=self.status, style="Status.TLabel").pack(side="left")
        notice_row = ttk.Frame(status_bar, style="Panel.TFrame")
        notice_row.pack(fill="x", pady=(4, 0))
        ttk.Label(notice_row, text=DISCLAIMER, style="Fine.TLabel").pack(side="left")
        self.license_link = ttk.Button(notice_row, text="License", style="Link.TButton", cursor="hand2", command=self.show_license)
        self.license_link.pack(side="right")
        self.error_log_link = ttk.Button(notice_row, text="Error log", style="Link.TButton", cursor="hand2", command=self.show_error_log)
        self.error_log_link.pack(side="right")

        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)

        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill="both", expand=True)
        self.scroll_canvases = []
        self.overview_canvas, self.overview_tab = self._scrolling_tab()
        self.about_canvas, self.about_tab = self._scrolling_tab()
        self.schedule_canvas, self.schedule_tab = self._scrolling_tab()
        self.settings_tab = ttk.Frame(self.tabs, padding=16)
        self.keyboard_tab = ttk.Frame(self.tabs, padding=16)
        self.tabs.add(self.overview_canvas, text="Dashboard")
        self.tabs.add(self.schedule_canvas, text="Schedules")
        self.tabs.add(self.settings_tab, text="Settings")
        self.tabs.add(self.keyboard_tab, text="Keyboard")
        self.tabs.add(self.about_canvas, text="About")

        self._build_dashboard()
        self._build_schedules()
        self._build_settings()
        self._build_keyboard()
        self._build_about()

    def _scrolling_tab(self):
        canvas = tk.Canvas(self.tabs, highlightthickness=0, bg=self.colors["bg"])
        scrollbar = ttk.Scrollbar(self.tabs, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.place(in_=canvas, relx=1.0, x=-15, y=0, relheight=1.0, width=15)
        inner = ttk.Frame(canvas, padding=16)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        canvas.bind_all("<MouseWheel>", self._dashboard_mousewheel)
        self.scroll_canvases.append(canvas)
        return canvas, inner

    def info_window(self, attribute, title, heading, subtitle, content, extra_buttons=(), formatter=None, rows=14):
        current = getattr(self, attribute)
        if current is not None and current.winfo_exists():
            current.lift()
            current.focus_force()
            return current
        window = tk.Toplevel(self, bg=self.colors["panel"])
        setattr(self, attribute, window)
        window.title(title)
        window.transient(self)
        window.minsize(520, 380)
        window.bind("<Escape>", lambda event: window.destroy())
        body = ttk.Frame(window, style="Panel.TFrame", padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=heading, style="Panel.TLabel", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(body, text=subtitle, style="Muted.TLabel", wraplength=500).pack(anchor="w", pady=(4, 10))
        buttons = ttk.Frame(body, style="Panel.TFrame")
        buttons.pack(side="bottom", fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Close", command=window.destroy).pack(side="right")
        holder = ttk.Frame(body, style="Panel.TFrame")
        holder.pack(fill="both", expand=True)
        text = tk.Text(holder, wrap="word", height=rows, width=70, bg=self.colors["soft"], fg=self.colors["ink"], relief="flat", padx=14, pady=12, font=("Segoe UI", 10))
        scroll = ttk.Scrollbar(holder, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        (formatter or (lambda widget, source: widget.insert("1.0", source)))(text, content)
        text.config(state="disabled")
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        for label, command, *style in extra_buttons:
            ttk.Button(buttons, text=label, style=style[0] if style else "TButton", command=lambda action=command: action(window, text)).pack(side="left", padx=(0, 8))
        window.update_idletasks()
        window.geometry(f"+{self.winfo_rootx() + max(0, (self.winfo_width() - window.winfo_width()) // 2)}+{self.winfo_rooty() + max(0, (self.winfo_height() - window.winfo_height()) // 2)}")
        window.focus_force()
        return window

    def show_license(self):
        self.info_window(
            "license_window", "License", f"{APP_NAME} license",
            f"{LICENSE_NAME}. The software is provided as is, without warranty, and its authors are not liable for damages. It may not be sold without written permission and approval.",
            reflow_license(license_text()),
        )

    def show_readme(self):
        self.info_window(
            "readme_window", "Read me", f"{APP_NAME} read me", "Setup, scheduling, and troubleshooting.",
            bundled_text("README.md", "The read me could not be loaded. See README.md in the project folder."),
            formatter=render_markdown, rows=22,
        )

    def show_notices(self):
        self.info_window(
            "notices_window", "Third-party notices", "Third-party notices",
            "Credits and licenses for the work this app builds on.",
            bundled_text("THIRD_PARTY_NOTICES.txt", "The notices could not be loaded. See THIRD_PARTY_NOTICES.txt in the project folder."),
            rows=20,
        )

    def show_error_log(self):
        def reload(window, text):
            text.config(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", core.read_error_log() or EMPTY_LOG_TEXT)
            text.config(state="disabled")
            text.see("end")

        def copy(window, text):
            self.clipboard_clear()
            self.clipboard_append(text.get("1.0", "end").strip())
            self.status.set("Error log copied to the clipboard.")

        def open_folder(window, text):
            core.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(core.CONFIG_DIR)

        def clear(window, text):
            if not messagebox.askyesno("Clear error log", "Delete all saved error log entries? This cannot be undone.", parent=window):
                return
            core.clear_error_log()
            reload(window, text)
            self.status.set("Error log cleared.")

        window = self.info_window(
            "error_log_window", "Error log", "Error log",
            f"Failures from this app and from scheduled updates. Saved in {core.ERROR_LOG_PATH}. Your API key is never written to the log. Older entries are archived automatically once the file passes 256 KB.",
            core.read_error_log() or EMPTY_LOG_TEXT,
            [("Refresh", reload), ("Copy", copy), ("Open folder", open_folder), ("Clear log", clear, "Danger.TButton")],
        )
        self.find_text(window).see("end")

    def find_text(self, widget):
        if isinstance(widget, tk.Text):
            return widget
        for child in widget.winfo_children():
            found = self.find_text(child)
            if found is not None:
                return found

    def _panel(self, parent, title, subtitle=None):
        frame = ttk.Frame(parent, style="Panel.TFrame", padding=18)
        ttk.Label(frame, text=title, style="Panel.TLabel", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        if subtitle:
            ttk.Label(frame, text=subtitle, style="Muted.TLabel", wraplength=760).pack(anchor="w", pady=(4, 12))
        return frame

    def _dashboard_mousewheel(self, event):
        selected = self.tabs.select()
        for canvas in self.scroll_canvases:
            if selected == str(canvas):
                canvas.yview_scroll(int(-event.delta / 120), "units")

    def update_clock_display(self):
        now = datetime.now(self.active_timezone) if self.active_timezone else datetime.now().astimezone()
        self.clock_time.set(now.strftime("%I:%M:%S %p").lstrip("0"))
        self.clock_time_24.set(now.strftime("%H:%M:%S"))
        self.clock_date.set(now.strftime("%A, %B %d, %Y"))
        if not self.clock_location.get():
            self.clock_location.set(self.location.get() or "Computer location")
        self.after(1000, self.update_clock_display)

    def _build_dashboard(self):
        actions = self._panel(
            self.overview_tab,
            "Send to keyboard",
            "Push the latest weather and time to the ND104 screen.",
        )
        actions.pack(fill="x")
        button_row = ttk.Frame(actions, style="Panel.TFrame")
        button_row.pack(fill="x")
        self.action_buttons = []
        for text, style, operation, label, padx in (
            ("Weather Only", "TButton", self.update_weather, "Updating weather...", (0, 6)),
            ("Time Only", "TButton", self.update_time, "Updating time...", (6, 6)),
            ("Weather + Time", "TButton", self.update_both, "Updating weather and time...", (6, 0)),
        ):
            button = ttk.Button(button_row, text=text, style=style)
            button.configure(command=lambda op=operation, value=label, target=button: self.run_async(op, value, target))
            button.pack(side="left", fill="x", expand=True, padx=padx)
            self.action_buttons.append(button)
        ttk.Label(actions, textvariable=self.last_update, style="Muted.TLabel").pack(anchor="w", pady=(12, 0))

        self.time_panel = self._panel(self.overview_tab, "Current time", "Live local time in 12-hour and 24-hour formats.")
        self.time_panel.pack(fill="x", pady=(14, 0))
        clock_formats = ttk.Frame(self.time_panel, style="Panel.TFrame")
        clock_formats.pack(fill="x")
        self.clock_12_heading = ttk.Label(clock_formats, text="12-hour", style="Muted.TLabel")
        self.clock_12_value = ttk.Label(clock_formats, textvariable=self.clock_time, style="Panel.TLabel", font=("Segoe UI", 28, "bold"))
        self.clock_24_heading = ttk.Label(clock_formats, text="24-hour", style="Muted.TLabel")
        self.clock_24_value = ttk.Label(clock_formats, textvariable=self.clock_time_24, style="Panel.TLabel", font=("Segoe UI", 28, "bold"))
        self.clock_12_heading.grid(row=0, column=0, sticky="w", padx=(0, 40))
        self.clock_12_value.grid(row=1, column=0, sticky="w", padx=(0, 40))
        self.clock_24_heading.grid(row=0, column=1, sticky="w")
        self.clock_24_value.grid(row=1, column=1, sticky="w")
        self.apply_clock_format()
        ttk.Label(self.time_panel, textvariable=self.clock_date, style="Muted.TLabel", font=("Segoe UI", 11)).pack(anchor="w", pady=(8, 2))
        ttk.Label(self.time_panel, textvariable=self.clock_location, style="Muted.TLabel").pack(anchor="w")
        ttk.Label(self.time_panel, textvariable=self.clock_timezone, style="Muted.TLabel").pack(anchor="w")
        ttk.Label(self.time_panel, textvariable=self.last_time_sync, style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

        self.weather_panel = self._panel(self.overview_tab, "Current weather", "Latest successfully fetched WeatherAPI information.")
        self.weather_panel.pack(fill="x", pady=(14, 0))
        summary_row = ttk.Frame(self.weather_panel, style="Panel.TFrame")
        summary_row.pack(fill="x", pady=(0, 10))
        self.weather_icon_label = ttk.Label(summary_row, style="Panel.TLabel")
        self.weather_icon_label.pack(side="left", padx=(0, 14))
        text_column = ttk.Frame(summary_row, style="Panel.TFrame")
        text_column.pack(side="left")
        ttk.Label(text_column, textvariable=self.weather_location, style="Panel.TLabel", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(text_column, textvariable=self.weather_condition, style="Muted.TLabel", wraplength=640).pack(anchor="w", pady=(4, 0))
        metrics = ttk.Frame(self.weather_panel, style="Panel.TFrame")
        metrics.pack(fill="x")
        for index, (heading, value) in enumerate((
            ("Temperature", self.weather_temperature),
            ("Feels like", self.weather_feels_like),
            ("High / low", self.weather_high_low),
            ("Humidity", self.weather_humidity),
            ("Wind", self.weather_wind),
            ("Precipitation", self.weather_precipitation),
            ("Pressure", self.weather_pressure),
            ("Visibility", self.weather_visibility),
            ("Cloud / UV", self.weather_cloud_uv),
        )):
            row, column = divmod(index, 5)
            ttk.Label(metrics, text=heading, style="Muted.TLabel").grid(row=row * 2, column=column, sticky="w", padx=(0, 24), pady=(8 if row else 0, 0))
            ttk.Label(metrics, textvariable=value, style="Panel.TLabel", font=("Segoe UI", 11, "bold")).grid(row=row * 2 + 1, column=column, sticky="w", padx=(0, 24))
        ttk.Label(self.weather_panel, textvariable=self.weather_updated, style="Muted.TLabel").pack(anchor="w", pady=(10, 0))
        ttk.Label(self.weather_panel, text="Weather data and icons by WeatherAPI.com. For general information only; do not rely on it for safety decisions.", style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        if self.last_weather:
            self.show_weather_icon(self.last_weather)

        summary = self._panel(self.overview_tab, "Weather setup", "Your API key remains encrypted and masked; open Settings to reveal or replace it.")
        summary.pack(fill="x", pady=(14, 0))
        grid = ttk.Frame(summary, style="Panel.TFrame")
        grid.pack(fill="x")
        ttk.Label(grid, text="API key", style="Muted.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 20))
        self.key_status = ttk.Label(grid, text="Checking...", style="Panel.TLabel")
        self.key_status.grid(row=0, column=1, sticky="w")
        ttk.Label(grid, text="Location", style="Muted.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 20), pady=(8, 0))
        self.location_status = ttk.Label(grid, text="Checking...", style="Panel.TLabel")
        self.location_status.grid(row=1, column=1, sticky="w", pady=(8, 0))

        spacer = ttk.Frame(self.overview_tab)
        spacer.pack(fill="both", expand=True)

    def _build_schedules(self):
        schedule_panel = self._panel(
            self.schedule_tab,
            "Automatic updates",
            "Choose how often Windows sends weather and time to the keyboard. Missed updates run when Windows is available again.",
        )
        schedule_panel.pack(fill="x")
        controls = ttk.Frame(schedule_panel, style="Panel.TFrame")
        controls.pack(fill="x")

        ttk.Label(controls, text="Update weather every", style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(controls, from_=1, to=23, width=6, textvariable=self.weather_interval).grid(row=0, column=1, padx=10)
        ttk.Label(controls, text="hours", style="Muted.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Button(controls, text="Save schedule", style="Accent.TButton", command=lambda: self.run_async(self.schedule_weather)).grid(row=0, column=3, padx=(24, 8))
        ttk.Button(controls, text="Remove", style="Danger.TButton", command=lambda: self.run_async(lambda: self.delete_schedule("weather"))).grid(row=0, column=4)

        ttk.Label(controls, text="Sync clock every", style="Panel.TLabel").grid(row=1, column=0, sticky="w", pady=(14, 0))
        ttk.Spinbox(controls, from_=1, to=23, width=6, textvariable=self.time_interval).grid(row=1, column=1, padx=10, pady=(14, 0))
        ttk.Label(controls, text="hours", style="Muted.TLabel").grid(row=1, column=2, sticky="w", pady=(14, 0))
        ttk.Button(controls, text="Save schedule", style="Accent.TButton", command=lambda: self.run_async(self.schedule_time)).grid(row=1, column=3, padx=(24, 8), pady=(14, 0))
        ttk.Button(controls, text="Remove", style="Danger.TButton", command=lambda: self.run_async(lambda: self.delete_schedule("time"))).grid(row=1, column=4, pady=(14, 0))

        status_panel = self._panel(self.schedule_tab, "Active schedules", "Read from Windows Task Scheduler.")
        status_panel.pack(fill="x", pady=(14, 0))
        footer = ttk.Frame(status_panel, style="Panel.TFrame")
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        table_frame = ttk.Frame(status_panel, style="Panel.TFrame")
        table_frame.pack(fill="both", expand=True)
        self.task_list = ttk.Treeview(table_frame, columns=("task", "interval", "last_run", "state"), show="headings", height=3, style="Tasks.Treeview")
        self.task_list.heading("task", text="Task")
        self.task_list.heading("interval", text="Interval")
        self.task_list.heading("last_run", text="Last run")
        self.task_list.heading("state", text="State")
        self.task_list.column("task", width=210, anchor="w")
        self.task_list.column("interval", width=110, anchor="center")
        self.task_list.column("last_run", width=230, anchor="center")
        self.task_list.column("state", width=90, anchor="center")
        task_scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.task_list.yview)
        self.task_list.configure(yscrollcommand=task_scroll.set)
        self.task_list.pack(side="left", fill="both", expand=True)
        task_scroll.pack(side="right", fill="y")
        ttk.Button(footer, text="Refresh list", command=self.refresh_tasks).pack(side="left")
        ttk.Button(footer, text="Remove all schedules", style="Danger.TButton", command=lambda: self.run_async(lambda: self.delete_schedule("all"))).pack(side="right")

    def _build_settings(self):
        panel = self._panel(
            self.settings_tab,
            "Weather and display",
            "Your WeatherAPI key is encrypted for your Windows account and masked by default.",
        )
        panel.pack(fill="x")
        form = ttk.Frame(panel, style="Panel.TFrame")
        form.pack(fill="x")
        ttk.Label(form, text="WeatherAPI key", style="Panel.TLabel").grid(row=0, column=0, sticky="w", pady=6)
        self.key_entry = ttk.Entry(form, textvariable=self.api_key, show="*")
        self.key_entry.grid(row=0, column=1, sticky="ew", padx=(14, 8), pady=6)
        self.eye_button = ttk.Button(form, text="Show key", command=self.toggle_api_key, width=9)
        self.eye_button.grid(row=0, column=2, padx=(0, 0), pady=6)
        ttk.Label(form, text="Location or ZIP code", style="Panel.TLabel").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Entry(form, textvariable=self.location).grid(row=1, column=1, columnspan=2, sticky="ew", padx=(14, 0), pady=6)
        ttk.Label(form, text="Clock format", style="Panel.TLabel").grid(row=2, column=0, sticky="nw", pady=(12, 6))
        formats = ttk.Frame(form, style="Panel.TFrame")
        formats.grid(row=2, column=1, columnspan=2, sticky="w", padx=(14, 0), pady=(8, 6))
        for value, label in (("12", "12-hour"), ("24", "24-hour"), ("both", "Both")):
            ttk.Radiobutton(formats, text=label, value=value, variable=self.time_format, command=self.save_time_format).pack(side="left", padx=(0, 16))
        ttk.Label(form, text="Temperature unit", style="Panel.TLabel").grid(row=3, column=0, sticky="w")
        units = ttk.Frame(form, style="Panel.TFrame")
        units.grid(row=3, column=1, columnspan=2, sticky="w", padx=(14, 0))
        for value, label in (("F", "Fahrenheit (°F)"), ("C", "Celsius (°C)")):
            ttk.Radiobutton(units, text=label, value=value, variable=self.unit, command=self.save_unit).pack(side="left", padx=(0, 16))
        form.columnconfigure(1, weight=1)

        buttons = ttk.Frame(panel, style="Panel.TFrame")
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Verify and save", style="Accent.TButton", command=lambda: self.run_async(self.save_weather_settings)).pack(side="left")
        ttk.Button(buttons, text="Clear key and location", style="Danger.TButton", command=self.clear_weather_settings).pack(side="left", padx=10)
        ttk.Label(panel, text=f"Settings are stored in: {core.CONFIG_PATH}", style="Muted.TLabel", wraplength=760).pack(anchor="w", pady=(16, 0))

    def about_details(self):
        return [
            ("Version", f"{APP_VERSION} (released {BUILD_DATE})"),
            ("License", LICENSE_NAME),
            ("Windows", platform.platform()),
            ("Python and Tk", f"{platform.python_version()} and {tk.TkVersion:g}"),
            ("Settings and logs", str(core.CONFIG_DIR)),
            ("Program file", sys.executable),
        ]

    def _build_about(self):
        if self.fox_icon is None:
            self.fox_icon = tk.PhotoImage(master=self, file=str(resource_path("assets/tundra-logo.png")))
        identity = ttk.Frame(self.about_tab, style="Panel.TFrame", padding=18)
        identity.pack(fill="x")
        ttk.Label(identity, image=self.fox_icon, style="Panel.TLabel").grid(row=0, column=0, rowspan=4, sticky="n", padx=(0, 18))
        ttk.Label(identity, text=APP_NAME, style="Panel.TLabel", font=("Segoe UI", 20, "bold")).grid(row=0, column=1, sticky="w")
        self.version_label = ttk.Label(identity, text=f"Version {APP_VERSION}  -  released {BUILD_DATE}", style="Panel.TLabel", foreground=self.colors["accent"], font=("Segoe UI", 11, "bold"))
        self.version_label.grid(row=1, column=1, sticky="w", pady=(2, 6))
        ttk.Label(identity, text="Sends the current weather and time to the screen of your Chilkey ND104 keyboard, now or on a schedule.", style="Muted.TLabel", wraplength=700).grid(row=2, column=1, sticky="w")
        ttk.Label(identity, text="Copyright (c) 2026 Alexander Preskovsky. Not affiliated with Chilkey or WeatherAPI.com.", style="Muted.TLabel").grid(row=3, column=1, sticky="w", pady=(6, 0))
        links = ttk.Frame(identity, style="Panel.TFrame")
        links.grid(row=4, column=0, columnspan=2, sticky="w", pady=(14, 0))
        self.readme_button = ttk.Button(links, text="Read me", command=self.show_readme)
        self.about_license_button = ttk.Button(links, text="License (MIT + Commons Clause)", command=self.show_license)
        self.notices_button = ttk.Button(links, text="Third-party notices", command=self.show_notices)
        self.about_error_button = ttk.Button(links, text="Error log", command=self.show_error_log)
        for button in (self.readme_button, self.about_license_button, self.notices_button, self.about_error_button):
            button.pack(side="left", padx=(0, 8))

        news = self._panel(self.about_tab, f"What's new in version {APP_VERSION}")
        news.pack(fill="x", pady=(14, 0))
        for item in WHATS_NEW:
            ttk.Label(news, text="\u2022  " + item, style="Panel.TLabel", wraplength=820).pack(anchor="w", pady=(6, 0))

        privacy = self._panel(self.about_tab, "Privacy and data")
        privacy.pack(fill="x", pady=(14, 0))
        for item in PRIVACY_NOTES:
            ttk.Label(privacy, text="\u2022  " + item, style="Panel.TLabel", wraplength=820).pack(anchor="w", pady=(6, 0))

        support = self._panel(self.about_tab, "Support details", "Include these when you report a problem.")
        support.pack(fill="x", pady=(14, 0))
        grid = ttk.Frame(support, style="Panel.TFrame")
        grid.pack(fill="x")
        for row, (label, value) in enumerate(self.about_details()):
            ttk.Label(grid, text=label, style="Muted.TLabel").grid(row=row, column=0, sticky="nw", padx=(0, 20), pady=2)
            ttk.Label(grid, text=value, style="Panel.TLabel", wraplength=700).grid(row=row, column=1, sticky="w", pady=2)
        actions = ttk.Frame(support, style="Panel.TFrame")
        actions.pack(fill="x", pady=(12, 0))
        ttk.Button(actions, text="Copy details", command=self.copy_about_details).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Open data folder", command=self.open_data_folder).pack(side="left")

    def copy_about_details(self):
        lines = [f"{APP_NAME} {APP_VERSION}"] + [f"{label}: {value}" for label, value in self.about_details()]
        self.clipboard_clear()
        self.clipboard_append("\n".join(lines))
        self.status.set("Support details copied to the clipboard.")

    def open_data_folder(self):
        core.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(core.CONFIG_DIR)

    def _build_keyboard(self):
        panel = self._panel(
            self.keyboard_tab,
            "Keyboard details",
            "Read-only information about the ND104 screen connection.",
        )
        panel.pack(fill="both", expand=True)
        self.keyboard_info = tk.Text(panel, height=15, bg=self.colors["soft"], fg=self.colors["ink"], relief="flat", padx=14, pady=12, font=("Consolas", 10))
        self.keyboard_info.pack(fill="both", expand=True)
        self.keyboard_info.config(state="disabled")
        ttk.Button(panel, text="Refresh details", command=self.refresh_keyboard).pack(anchor="w", pady=(14, 0))

    def set_theme(self, theme_name):
        if theme_name not in THEMES or theme_name == self.theme_name:
            return
        self.theme_name = theme_name
        self.colors = THEMES[self.theme_name]
        self.configure(bg=self.colors["bg"])
        self._save_theme()
        selected = self.tabs.index("current")
        self.show_api_key = False
        self.keyboard_content = None
        self.task_items = {}
        for widget in list(self.winfo_children()):
            widget.destroy()
        self._configure_style()
        self._build_layout()
        self.tabs.select(selected)
        self.mode_button.focus_set()
        self.refresh_all()

    def toggle_theme(self):
        self.set_theme("dark" if self.theme_name == "light" else "light")

    def apply_clock_format(self):
        if not hasattr(self, "clock_12_heading"):
            return
        show_12 = self.time_format.get() in ("12", "both")
        show_24 = self.time_format.get() in ("24", "both")
        self.clock_12_heading.grid_remove()
        self.clock_12_value.grid_remove()
        self.clock_24_heading.grid_remove()
        self.clock_24_value.grid_remove()
        column = 0
        if show_12:
            self.clock_12_heading.grid(row=0, column=column, sticky="w", padx=(0, 40))
            self.clock_12_value.grid(row=1, column=column, sticky="w", padx=(0, 40))
            column += 1
        if show_24:
            self.clock_24_heading.grid(row=0, column=column, sticky="w")
            self.clock_24_value.grid(row=1, column=column, sticky="w")

    def save_time_format(self):
        self._save_ui_preferences()
        self.apply_clock_format()
        self.render_times()
        self.status.set(f"Clock format saved: {CLOCK_FORMAT_NAMES[self.time_format.get()]}")

    def toggle_api_key(self):
        self.show_api_key = not self.show_api_key
        self.key_entry.configure(show="" if self.show_api_key else "*")
        self.eye_button.configure(text="Hide key" if self.show_api_key else "Show key")
        self.key_entry.focus_set()

    def set_status(self, message):
        self.after(0, self.status.set, message)

    def show_error(self, error):
        def display():
            self.error_text.set(f"Error: {error}")
            if not self.error_bar.winfo_ismapped():
                self.error_bar.pack(fill="x", after=self.winfo_children()[0])
        self.after(0, display)

    def clear_error(self):
        self.after(0, self.error_text.set, "")
        self.after(0, self.error_bar.pack_forget)

    def log(self, message):
        self.after(0, self.status.set, message)

    def _show_busy_dialog(self, label):
        if self.busy_dialog is not None:
            return
        self.busy_dialog = tk.Toplevel(self)
        self.busy_dialog.title("Working")
        self.busy_dialog.transient(self)
        self.busy_dialog.resizable(False, False)
        self.busy_dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        self.busy_dialog.configure(bg=self.colors["panel"])
        container = ttk.Frame(self.busy_dialog, style="Panel.TFrame", padding=26)
        container.pack(fill="both", expand=True)
        ttk.Label(container, text=label, style="Panel.TLabel", font=("Segoe UI", 13, "bold")).pack(pady=(0, 14))
        spinner = ttk.Progressbar(container, mode="indeterminate", length=300)
        spinner.pack()
        spinner.start(40)
        self.busy_dialog.update_idletasks()
        self.busy_dialog.geometry(f"+{self.winfo_rootx() + max(0, (self.winfo_width() - self.busy_dialog.winfo_width()) // 2)}+{self.winfo_rooty() + max(0, (self.winfo_height() - self.busy_dialog.winfo_height()) // 2)}")
        self.busy_dialog.grab_set()
        self.busy_dialog.focus_force()

    def _hide_busy_dialog(self):
        if self.busy_dialog is not None:
            try:
                self.busy_dialog.grab_release()
                self.busy_dialog.destroy()
            except tk.TclError:
                pass
            self.busy_dialog = None

    def set_busy(self, busy, label="Processing...", active_button=None):
        def update():
            self.busy = busy
            self.action_buttons_text = getattr(self, "action_buttons_text", [
                button.cget("text") for button in self.action_buttons
            ])
            for button in self.action_buttons:
                button.configure(state="disabled" if busy or not self.keyboard_connected else "normal")
                if busy and button is active_button:
                    button.configure(text=label)
                elif not busy:
                    button.configure(text=self.action_buttons_text[self.action_buttons.index(button)])
            if busy:
                self._show_busy_dialog(label)
                self.status.set(label)
            else:
                self._hide_busy_dialog()
        self.after(0, update)

    def run_async(self, operation, label="Processing...", active_button=None):
        if self.busy:
            return
        self.clear_error()
        self.set_busy(True, label, active_button)

        def worker():
            try:
                message = operation()
                if message:
                    self.log(message)
                    self.set_status(message)
                self.refresh_all()
            except Exception as error:
                core.log_error("app", error, details=f"Operation: {label}", with_traceback=not isinstance(error, (RuntimeError, OSError)))
                self.log(f"Error: {error}")
                self.show_error(error)
                self.set_status("Operation failed. Review the error message above.")
            finally:
                self.set_busy(False)

        threading.Thread(target=worker, daemon=True).start()

    def credentials(self):
        entered_key = self.api_key.get().strip()
        entered_location = self.location.get().strip()
        saved, saved_location = core.load_settings()
        key = entered_key or saved.get("api_key")
        location = entered_location or saved_location
        if not key:
            raise RuntimeError("Enter a WeatherAPI key in Settings.")
        if not location:
            raise RuntimeError("Enter a location or ZIP code in Settings.")
        return key, location

    def update_weather(self):
        key, location = self.credentials()
        _, _, weather = core.perform_weather_update(key, location, silent=True)
        self.after(0, self.show_weather, weather)
        self.after(0, self.record_update)
        return f"Weather updated: {weather['location']} - {weather['condition']}"

    def save_unit(self):
        self._save_ui_preferences()
        self.render_temperatures()

    def render_temperatures(self):
        unit = self.unit.get()
        def display(key):
            value = self.last_weather.get(key)
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                return "--"
            value = value * 9 / 5 + 32 if unit == "F" else value
            return f"{value:.1f} °{unit}"
        self.weather_temperature.set(display("temp_c"))
        self.weather_feels_like.set(display("feelslike_c"))
        self.weather_high_low.set(f"{display('max_temp_c')} / {display('min_temp_c')}")

    def show_weather(self, weather):
        self.weather_location.set(weather["location"])
        self.clock_location.set(weather["location"])
        timezone_name = weather.get("timezone") or ""
        try:
            self.active_timezone = ZoneInfo(timezone_name) if timezone_name else None
        except ZoneInfoNotFoundError:
            self.active_timezone = None
        self.clock_timezone.set(f"Time zone: {timezone_name or 'Local computer time zone'}")
        self.weather_condition.set(weather["condition"])
        self.last_weather = weather
        self.render_temperatures()
        self.weather_humidity.set(f"{weather['humidity']}%")
        self.weather_wind.set(f"{weather['wind_mph']:.1f} mph {weather['wind_dir']}  gust {weather['gust_mph']:.1f}")
        self.weather_precipitation.set(f"{weather['precip_in']:.2f} in  /  rain {weather['chance_of_rain']}%")
        self.weather_pressure.set(f"{weather['pressure_in']:.2f} inHg")
        self.weather_visibility.set(f"{weather['vis_miles']:.1f} mi")
        self.weather_cloud_uv.set(f"{weather['cloud']}%  /  UV {weather['uv']:.1f}")
        self.weather_observed = weather["last_updated"]
        self.render_times()
        self.show_weather_icon(weather)

    def show_weather_icon(self, weather):
        if self.weather_codes is None:
            try:
                self.weather_codes = json.loads(resource_path("assets/weather/codes.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.weather_codes = {}
        period = "night" if weather.get("is_day") is False else "day"
        number = self.weather_codes.get(str(weather.get("condition_code")))
        key = (period, number)
        if key not in self.weather_icons:
            try:
                self.weather_icons[key] = tk.PhotoImage(master=self, file=str(resource_path(f"assets/weather/{period}/{number}.png")))
            except tk.TclError:
                self.weather_icons[key] = None
        icon = self.weather_icons[key]
        self.weather_icon_label.configure(image=icon or "")

    def record_update(self):
        self.last_manual_update = datetime.now()
        self._save_ui_preferences()
        self.refresh_last_update()

    def refresh_last_update(self):
        times = [value for value in (self.last_manual_update, core.last_logged_update()) if value]
        if times:
            latest = max(times)
            self.last_update.set(f"Last update: {format_when(latest, clock_style(self.time_format.get()))}")

    def update_time(self):
        core.perform_time_update(silent=True)
        self.after(0, self.mark_clock_synced)
        self.after(0, self.record_update)
        return "ND104 clock synchronized with this computer."

    def update_both(self):
        _, _, weather = core.perform_weather_update(*self.credentials(), silent=True)
        core.perform_time_update(silent=True)
        self.after(0, self.mark_clock_synced)
        self.after(0, self.show_weather, weather)
        self.after(0, self.record_update)
        return "ND104 weather and time updated."

    def save_weather_settings(self):
        key, location = self.credentials()
        core.get_weather(key, location)
        core.save_settings(key, location)
        self.api_key.set(key)
        self.show_api_key = False
        self.key_entry.configure(show="*")
        self.eye_button.configure(text="Show key")
        self.saved_key_available = True
        return "WeatherAPI key and location verified and saved."

    def clear_weather_settings(self):
        if not messagebox.askyesno("Clear settings", "Remove the saved WeatherAPI key and location?", parent=self):
            return
        core.clear_settings()
        self.api_key.set("")
        self.location.set("")
        self.saved_key_available = False
        self.refresh_setup_summary()
        self.log("Saved weather settings cleared.")
        self.set_status("Saved weather settings cleared.")

    def schedule_weather(self):
        interval = int(self.weather_interval.get())
        if not 1 <= interval <= 23:
            raise RuntimeError("Weather interval must be from 1 to 23 hours.")
        key, location = self.credentials()
        core.save_settings(key, location)
        core.register_hourly_task("weather", interval)
        return f"ND104 Weather Sync created for every {interval} hour(s)."

    def schedule_time(self):
        interval = int(self.time_interval.get())
        if not 1 <= interval <= 23:
            raise RuntimeError("Time interval must be from 1 to 23 hours.")
        core.register_hourly_task("time", interval)
        return f"ND104 Time Sync created for every {interval} hour(s)."

    def delete_schedule(self, kind):
        removed = core.remove_scheduled_task(kind)
        return "Deleted: " + (", ".join(removed) if removed else "no matching task")

    def refresh_setup_summary(self):
        try:
            saved = core.settings_summary()
            self.key_status.config(text="Saved and protected" if saved["has_api_key"] else "Not saved")
            self.location_status.config(text=saved["location"] or "Not saved")
            if saved["location"] and not self.location.get():
                self.location.set(saved["location"])
        except RuntimeError as error:
            self.key_status.config(text="Saved settings need attention")
            self.location_status.config(text=str(error))

    def refresh_tasks(self):
        if self.tasks_loading:
            self.tasks_stale = True
            return
        self.tasks_loading = True

        def worker():
            try:
                result = (core.get_scheduled_tasks(), None)
            except Exception as error:
                result = (None, error)
            self.post(self.show_tasks, *result)
            if result[1] is None and result[0]:
                self.post(self.show_last_runs, core.get_last_runs())

        threading.Thread(target=worker, daemon=True).start()

    def post(self, callback, *args):
        try:
            self.after(0, callback, *args)
        except (tk.TclError, RuntimeError):
            pass

    def show_tasks(self, tasks, error):
        self.tasks_loading = False
        self.task_items = {}
        for item in self.task_list.get_children():
            self.task_list.delete(item)
        if error is not None:
            self.task_list.insert("", "end", values=("Could not read tasks", str(error), "", "Error"))
        elif not tasks:
            self.task_list.insert("", "end", values=("No ND104 tasks are currently scheduled", "—", "—", "—"))
        for task in tasks or []:
            state = "Enabled" if task["enabled"] else "Disabled"
            last_run = format_last_run(self.last_runs.get(task["name"]), clock_style(self.time_format.get())) if self.last_runs_loaded else "Checking..."
            self.task_items[task["name"]] = self.task_list.insert("", "end", values=(task["name"], task["interval"], last_run, state))
        if self.tasks_stale:
            self.tasks_stale = False
            self.refresh_tasks()

    def show_last_runs(self, runs):
        self.last_runs = runs
        self.last_runs_loaded = True
        self.render_last_runs()

    def render_last_runs(self):
        clock = clock_style(self.time_format.get())
        for name, item in self.task_items.items():
            if self.task_list.exists(item):
                text = format_last_run(self.last_runs.get(name), clock) if self.last_runs_loaded else "Checking..."
                self.task_list.set(item, "last_run", text)

    def mark_clock_synced(self):
        self.last_clock_sync = datetime.now()
        self.render_times()

    def render_times(self):
        clock = clock_style(self.time_format.get())
        if self.last_clock_sync:
            self.last_time_sync.set(f"Keyboard clock synced {format_when(self.last_clock_sync, clock)}")
        if self.weather_observed:
            try:
                observed = format_when(datetime.strptime(self.weather_observed, "%Y-%m-%d %H:%M"), clock)
            except ValueError:
                observed = self.weather_observed
            self.weather_updated.set(f"Weather observed {observed}")
        self.refresh_last_update()
        self.render_last_runs()

    def show_connection(self, state, text):
        self.connection_dot.itemconfigure(1, fill=STATUS_COLORS[state])
        self.connection_text.configure(text=text)

    def report_callback_exception(self, exc_type, value, trace):
        core.log_error("app-ui", value, with_traceback=True)
        self.show_error(f"Unexpected {exc_type.__name__}: {value}. Details are in the error log.")

    def log_connection_change(self, connected, detail=""):
        if connected == self.connection_state:
            return
        previous, self.connection_state = self.connection_state, connected
        if connected and previous is None:
            return
        core.log_error("app", "ND104 reconnected" if connected else "ND104 not connected", level="INFO" if connected else "WARN", details=detail)

    def refresh_keyboard(self):
        try:
            device = core.select_screen_interface()
            content = (
                "Product: Chilkey ND104\n"
                "Screen interface: detected\n"
                f"Vendor ID: 0x{core.VENDOR_ID:04x} ({core.VENDOR_ID})\n"
                f"Product ID: 0x{core.PRODUCT_ID:04x} ({core.PRODUCT_ID})\n"
                f"HID version: 0x{device['version']:04x}\n"
                f"Usage page: 0x{device['usage_page']:04x}\n"
                f"Usage: 0x{device['usage']:04x}\n"
                f"Input report: {device['input_report_bytes']} bytes\n"
                f"Output report: {device['output_report_bytes']} bytes\n"
                f"Feature report: {device['feature_report_bytes']} bytes\n"
                f"Device path: {device['path']}\n"
            )
            self.keyboard_connected = True
            self.log_connection_change(True)
            self.show_connection("connected", "ND104 connected")
            for button in self.action_buttons:
                if not self.busy:
                    button.configure(state="normal")
            if not self.busy:
                self.set_status("ND104 connected and ready.")
        except (OSError, RuntimeError) as error:
            reason = getattr(error, "details", "")
            content = f"ND104 not available\n\n{error}\n\n{reason + chr(10) + chr(10) if reason else ''}Check USB, wireless receiver, or device power."
            self.keyboard_connected = False
            self.log_connection_change(False, " | ".join(part for part in (str(error), reason) if part))
            self.show_connection("disconnected", "ND104 not connected")
            for button in self.action_buttons:
                button.configure(state="disabled")
            if not self.busy:
                self.set_status("ND104 not connected. Connect the keyboard to enable updates.")
        if content != self.keyboard_content:
            self.keyboard_content = content
            self.keyboard_info.config(state="normal")
            self.keyboard_info.delete("1.0", "end")
            self.keyboard_info.insert("1.0", content)
            self.keyboard_info.config(state="disabled")

    def monitor_connection(self):
        if not self.busy:
            self.refresh_keyboard()
        self.after(2500, self.monitor_connection)

    def refresh_all(self):
        def update():
            self.refresh_setup_summary()
            self.refresh_last_update()
            self.refresh_tasks()
            self.refresh_keyboard()
        self.after(0, update)

    def close_app(self):
        if self.busy and not messagebox.askyesno("Operation running", "An operation is still running. Close anyway?", parent=self):
            return
        self.destroy()


@contextmanager
def desktop_instance(name=r"Local\Chilkey.ND104.Desktop"):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        yield error != 183
    finally:
        kernel.CloseHandle(handle)


def notify_already_open():
    # MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND
    ctypes.windll.user32.MessageBoxW(
        None,
        f"{APP_NAME} is already open. Please close the open instance before opening another.",
        f"{APP_NAME} is already open",
        0x10040,
    )


def main():
    if len(sys.argv) > 1:
        return core.main()
    with desktop_instance() as first:
        if first:
            ND104Manager().mainloop()
        else:
            notify_already_open()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

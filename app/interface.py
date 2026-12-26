"""Main window: file selection, navigation, background tasks and status messages."""

import ctypes
import os
import queue
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from app import APP_NAME
from app.errors import AppError
from app.extractor import KINDS
from app.home import HomeScreen
from app.logger import Result, log_action
from app.metadata_cleaner import SPLITTERS
from app.screens import (
    ACCENT, AMBER, DESK, INK, LINE, MUTED, PANEL, RED, TILE,
    EncryptScreen, LogScreen, MetadataScreen, ScanScreen, body_font, button, display_font, enable, setup_style,
)

SCREENS = {
    "Home": HomeScreen,
    "Scan and redact": ScanScreen,
    "Metadata": MetadataScreen,
    "Encrypt and decrypt": EncryptScreen,
    "Activity log": LogScreen,
}


ICON = Path(__file__).parent / "icon.ico"


class MainWindow(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("dark")
        super().__init__(fg_color=DESK)
        self.title(APP_NAME)
        self.minsize(940, 560)
        self._place_on_screen(1080, 640)
        self._set_icon()
        self.protocol("WM_DELETE_WINDOW", self.close)
        setup_style(self)

        self.path = None  # the chosen file
        self.new_path = None  # the file saved last
        self.busy = False
        self.saving = False
        self.results = queue.Queue()

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_top_bar()
        self._build_status_bar()
        self.screens = {}
        for name, screen in SCREENS.items():
            self.screens[name] = screen(self)
            self.screens[name].grid(row=1, column=0, sticky="nsew")
        self.current = None
        self.show_screen("Home")

    # --- Layout ---------------------------------------------------------------

    def _place_on_screen(self, width, height):
        """Open in the middle and never behind the taskbar."""
        scale = ctk.ScalingTracker.get_window_scaling(self)
        left, top, right, bottom = self._free_area()
        title_bar = 34 * scale
        height = round(max(560, min(height, (bottom - top - title_bar) / scale)))
        x = left + (right - left - width * scale) / 2
        y = top + (bottom - top - title_bar - height * scale) / 2
        self.geometry(f"{width}x{height}+{max(left, round(x))}+{max(top, round(y))}")

    def _free_area(self):
        """The screen without the taskbar, as (left, top, right, bottom)."""
        if sys.platform == "win32":
            area = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):  # SPI_GETWORKAREA
                return area.left, area.top, area.right, area.bottom
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight() - 60

    def _set_icon(self):
        if sys.platform == "win32":
            # Without its own id, the taskbar would show the Python icon.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PrivacyProtection.App")
            self.iconbitmap(str(ICON))
        else:
            self.icon = ImageTk.PhotoImage(Image.open(ICON))
            self.iconphoto(True, self.icon)

    def _build_top_bar(self):
        bar = ctk.CTkFrame(self, corner_radius=0, fg_color=DESK)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_columnconfigure(1, weight=1)
        logo = ctk.CTkLabel(
            bar, text="  PRIVACY & DATA\n  PROTECTION", image=_logo(), compound="left", justify="left",
            text_color=INK, font=display_font(14), cursor="hand2",
        )
        logo.grid(row=0, column=0, padx=(24, 0), pady=12)
        logo.bind("<Button-1>", lambda event: self.show_screen("Home"))
        menu = ctk.CTkFrame(bar, fg_color="transparent")
        menu.grid(row=0, column=1)
        self.tabs = {}
        for name in SCREENS:
            self.tabs[name] = ctk.CTkButton(
                menu, text=name.upper(), width=0, height=34, corner_radius=2, font=display_font(13), hover_color=TILE,
                border_spacing=8, command=lambda n=name: self.show_screen(n),
            )
            self.tabs[name].pack(side="left", padx=3)
        self.choose_button = button(bar, "Choose file", self.choose_file, main=True)
        self.choose_button.grid(row=0, column=2, padx=24)

    def _build_status_bar(self):
        bar = ctk.CTkFrame(self, corner_radius=0, fg_color=PANEL, height=52)
        bar.grid(row=2, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(bar, text="", anchor="w", justify="left", font=body_font(13), text_color=INK)
        self.status.grid(row=0, column=0, sticky="ew", padx=24, pady=12)
        self.status.bind("<Configure>", lambda e: self._wrap_status())
        self.progress = ctk.CTkProgressBar(bar, mode="indeterminate", width=120, progress_color=ACCENT, fg_color=LINE)
        self.folder_button = button(bar, "Open folder", self.open_folder)
        self.continue_button = button(bar, "Use new file", lambda: self.set_file(self.new_path))

    def _wrap_status(self):
        width = self.status.winfo_width() / self.status._get_widget_scaling()
        self.status.configure(wraplength=max(width - 10, 200))

    # --- Navigation and file ----------------------------------------------------

    def show_screen(self, name):
        if self.busy:
            return
        if self.current:
            self.screens[self.current].closed()
        self.current = name
        for tab_name, tab in self.tabs.items():
            chosen = tab_name == name
            tab.configure(fg_color=TILE if chosen else "transparent", text_color=INK if chosen else MUTED)
        self.show_status(self.screens[name].note)
        self.screens[name].show_label()
        self.screens[name].tkraise()
        self.screens[name].opened()

    def choose_file(self):
        if self.busy:
            return
        chosen = filedialog.askopenfilename(parent=self, title="Choose a file")
        if chosen:
            if self.current in ("Home", "Activity log"):  # these do nothing with a file
                self.show_screen(_best_screen(Path(chosen)))
            self.set_file(chosen)

    def set_file(self, path):
        if self.busy:
            return
        self.path = Path(path)
        self.show_status("")
        for screen in self.screens.values():
            screen.file_changed()
        self.screens[self.current].opened()

    # --- Status -------------------------------------------------------------------

    def show_status(self, text, kind="info", new_path=None):
        self.new_path = new_path
        self.status.configure(text=text, text_color={"info": INK, "error": RED, "warning": AMBER}[kind])
        if new_path:
            self.folder_button.grid(row=0, column=1, padx=(0, 8))
            if new_path.suffix != ".html":
                self.continue_button.grid(row=0, column=2, padx=(0, 24))
            else:
                self.continue_button.grid_remove()
        else:
            self.folder_button.grid_remove()
            self.continue_button.grid_remove()

    def open_folder(self):
        folder = str(self.new_path.parent)
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            subprocess.Popen(["xdg-open", folder])

    # --- Background tasks -----------------------------------------------------------

    def run_task(self, message, action, work, done, failed=None, saving=False, count=None):
        """Run work() without freezing the window, then done(result) or failed().

        The action is recorded in the activity log. count turns the result into
        the number that is logged with it.
        """
        if self.busy:
            return
        path = self.path
        self.busy, self.saving = True, saving
        self.show_status(message)
        self.progress.grid(row=0, column=3, padx=20)
        self.progress.start()
        self._update_controls()

        def run():
            try:
                self.results.put((work(), None))
            except AppError as error:
                self.results.put((None, str(error)))
            except Exception as error:
                # Only the kind of error: its message could contain private data.
                self.results.put((None, f"The task could not be finished: unexpected problem ({type(error).__name__})."))

        threading.Thread(target=run, daemon=True).start()
        self.after(50, self._wait_for_task, action, path, done, failed, count)

    def _wait_for_task(self, action, path, done, failed, count):
        try:
            result, error = self.results.get_nowait()
        except queue.Empty:
            self.after(50, self._wait_for_task, action, path, done, failed, count)
            return
        self.busy = self.saving = False
        self.progress.stop()
        self.progress.grid_remove()
        if error is None:
            log_action(action, Result.SUCCESS, path, count(result) if count else None)
            self.show_status("")
            done(result)
        else:
            log_action(action, Result.FAILED, path)
            self.show_status(error, "error")
            if failed:
                failed()
        self._update_controls()

    def _update_controls(self):
        enable(self.choose_button, not self.busy)
        for screen in self.screens.values():
            screen.update_controls()

    def close(self):
        if self.saving:  # closing now could leave an unfinished file behind
            self.show_status("A file is being saved. Please wait a moment before closing.", "warning")
            return
        self.destroy()


def _best_screen(path):
    ending = path.suffix.lower()
    if ending in KINDS:
        return "Scan and redact"
    return "Metadata" if ending in SPLITTERS else "Encrypt and decrypt"


def _logo():
    """A page with one line barred out."""
    picture = Image.new("RGBA", (112, 128))
    draw = ImageDraw.Draw(picture)
    draw.rounded_rectangle([4, 4, 108, 124], 10, outline=INK, width=8)
    draw.rectangle([24, 32, 72, 42], fill=INK)
    draw.rectangle([24, 56, 88, 78], fill=ACCENT)
    draw.rectangle([24, 92, 60, 102], fill=INK)
    return ctk.CTkImage(picture, size=(28, 32))


def run():
    MainWindow().mainloop()

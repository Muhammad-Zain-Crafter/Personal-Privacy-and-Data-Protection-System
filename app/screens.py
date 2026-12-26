"""The four tools of the main window and the style that all screens share."""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import customtkinter as ctk
from PIL import Image, ImageChops, ImageDraw, ImageTk

from app.detector import RISK, DataType, Risk
from app.encryption import ENDING, MIN_PASSWORD_LENGTH, decrypt_file, encrypt_file
from app.extractor import KINDS
from app.logger import Action, read_log
from app.metadata_cleaner import SPLITTERS, clean_metadata, read_metadata
from app.redactor import redact_file, value_key
from app.report import export_report
from app.scanner import scan_file

# Near-black with a slate-blue glow; orange-red marks actions and removed values.
DESK, PANEL, TILE, LINE = "#0a0d11", "#11161c", "#18212a", "#2b3843"
GLOW = (38, 58, 74)
INK, MUTED = "#f3f5f7", "#98a5b1"
ACCENT, ACCENT_DARK = "#d63c12", "#b23010"
RED, AMBER, AMBER_DARK = "#ff7a5c", "#f2b45a", "#2a2113"
RISK_COLOURS = {Risk.HIGH: "#ff5533", Risk.MEDIUM: "#f2b45a", Risk.LOW: "#8fb0c8"}
NAMES = {
    DataType.PASSWORD: "Labelled passwords", DataType.CARD: "Card numbers", DataType.CNIC: "CNIC numbers",
    DataType.IBAN: "IBANs", DataType.PHONE: "Phone numbers", DataType.EMAIL: "Email addresses",
}
DISPLAY = "Bahnschrift"  # headlines, menu and buttons
BODY = "Segoe UI"


def body_font(size=14, weight="normal"):
    return ctk.CTkFont(BODY, size, weight)


def display_font(size=13, weight="normal"):
    return ctk.CTkFont(DISPLAY, size, weight)


def button(parent, text, command, main=False):
    colours = (
        {"fg_color": ACCENT, "hover_color": ACCENT_DARK, "text_color": "white", "text_color_disabled": "#8b6a60"}
        if main else
        {"fg_color": PANEL, "hover_color": TILE, "text_color": INK, "text_color_disabled": "#56626d",
         "border_width": 1, "border_color": LINE}
    )
    made = ctk.CTkButton(parent, text=text.upper(), command=command, height=36, corner_radius=2,
                         width=176 if len(text) > 14 else 140,
                         font=display_font(13), **colours)
    made.colours = (colours["fg_color"], "#2c1a15" if main else PANEL)  # when on and when off
    return made


def enable(button, wanted):
    on, off = button.colours
    button.configure(state="normal" if wanted else "disabled", fg_color=on if wanted else off)


def setup_style(window):
    """Tables use ttk, which is fast with thousands of rows but needs manual scaling."""
    scale = ctk.ScalingTracker.get_window_scaling(window)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure(
        "Table.Treeview", font=(BODY, -round(14 * scale)), rowheight=round(32 * scale), background=PANEL,
        fieldbackground=PANEL, foreground=INK, borderwidth=0, relief="flat",
    )
    style.configure(
        "Table.Treeview.Heading", font=(BODY, -round(13 * scale)), background=PANEL, foreground=MUTED,
        borderwidth=0, relief="flat", padding=(round(4 * scale), round(8 * scale)),
    )
    style.map("Table.Treeview", background=[("selected", "#1f2b36")], foreground=[("selected", INK)])
    style.map("Table.Treeview.Heading", background=[("active", PANEL)])
    style.layout("Table.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    # Without the arrow that normally opens and closes branches.
    style.layout("Table.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
        ("Treeitem.image", {"side": "left", "sticky": ""}), ("Treeitem.text", {"side": "left", "sticky": ""}),
    ]})])
    style.configure("Table.Treeview.Item", padding=(round(4 * scale), 0))


class Hero(tk.Canvas):
    """The top of each screen: file name, two-tone headline, hint and small tiles.

    It is drawn on a canvas, because only there can text sit on the soft glow.
    """

    HEIGHT = 158
    TILE_SIZE = 96

    def __init__(self, parent):
        self.scale_factor = ctk.ScalingTracker.get_window_scaling(parent.winfo_toplevel())
        super().__init__(parent, height=self.px(self.HEIGHT), bg=DESK, highlightthickness=0)
        self.label, self.first, self.second, self.hint, self.tiles = "", "", "", "", []
        self.glow = None
        self.bind("<Configure>", lambda event: self.draw())

    def px(self, size):
        return round(size * self.scale_factor)

    def draw(self):
        width, height, px = self.winfo_width(), self.winfo_height(), self.px
        if width < 50:
            return  # not on the screen yet
        self.delete("all")
        if self.glow is None or (self.glow.width(), self.glow.height()) != (width, height):
            self.glow = glow_picture(width, height)
        self.create_image(0, 0, image=self.glow, anchor="nw")

        left = px(24)
        room = width - 2 * left - len(self.tiles) * px(self.TILE_SIZE + 10)
        text = self.create_text(left + px(10), px(27), text=self.label, anchor="w", fill="#c3d0db",
                                font=("Consolas", -px(13)))
        x0, y0, x1, y1 = self.bbox(text)
        box = self.create_rectangle(x0 - px(10), y0 - px(4), x1 + px(10), y1 + px(4), fill=TILE, outline="#41566a")
        self.tag_lower(box, text)
        self._headline(self.first, px(63), room, MUTED)
        self._headline(self.second, px(95), room, INK)
        self.create_text(left, px(118), text=self.hint, anchor="nw", fill=MUTED, width=room,
                         font=(BODY, -px(13)))
        for number, (top, caption, colour) in enumerate(reversed(self.tiles)):
            self._tile(width - left - number * px(self.TILE_SIZE + 10), top, caption, colour)

    def _headline(self, text, y, room, colour):
        size = 30  # made smaller only if the words would not fit
        while size > 16 and tkfont.Font(self, (DISPLAY, -self.px(size))).measure(text.upper()) > room:
            size -= 1
        self.create_text(self.px(24), y, text=text.upper(), anchor="w", fill=colour, font=(DISPLAY, -self.px(size)))

    def _tile(self, right, top, caption, colour):
        px, size = self.px, self.px(self.TILE_SIZE)
        y = px(32)
        middle = right - size // 2
        self.create_rectangle(right - size, y, right, y + size, fill=TILE, outline="#354757")
        self.create_rectangle(middle - px(22), y + px(14), middle + px(22), y + px(56), fill=DESK, outline=colour)
        self.create_text(middle, y + px(36), text=top, fill=colour, font=(DISPLAY, -px(22 if len(top) < 3 else 16)))
        self.create_text(middle, y + px(76), text=caption, fill=INK, font=(BODY, -px(12)))


def glow_picture(width, height):
    """A soft light behind the headline that fades into the window colour."""
    light = Image.new("L", (160, 40))
    for x in range(160):
        for y in range(40):
            distance = ((x - 90) / 85) ** 2 + ((y - 17) / 20) ** 2
            light.putpixel((x, y), round(255 * max(0.0, 1 - distance) ** 1.4))
    light = light.resize((width, height), Image.BICUBIC)
    picture = Image.composite(Image.new("RGB", light.size, GLOW), Image.new("RGB", light.size, DESK), light)
    # Very fine grain hides the steps between such similar dark colours.
    grain = Image.effect_noise(light.size, 4).convert("RGB")
    grainy = ImageChops.add(picture, grain, offset=-128)
    return ImageTk.PhotoImage(Image.composite(grainy, picture, light))


class Table(ctk.CTkFrame):
    """A list with columns. columns is [(title, width), ...]; the first may hold a picture."""

    def __init__(self, parent, columns):
        super().__init__(parent, fg_color=PANEL, corner_radius=2, border_width=1, border_color=LINE)
        self.scale = ctk.ScalingTracker.get_window_scaling(self.winfo_toplevel())
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        names = [f"#{n}" for n in range(len(columns))]
        self.view = ttk.Treeview(self, style="Table.Treeview", columns=names[1:], selectmode="browse")
        for name, (title, width) in zip(names, columns):
            self.view.heading(name, text=title, anchor="w")
            self.view.column(name, width=round(width * self.scale), minwidth=round(90 * self.scale),
                             stretch=True, anchor="w")
        self.bar = ctk.CTkScrollbar(self, command=self.view.yview, fg_color=PANEL, button_color="#3a4a58",
                                     button_hover_color="#50647a")
        self.view.configure(yscrollcommand=self._scrolled)
        self.view.tag_configure("marked", foreground=RED)
        self.view.grid(row=0, column=0, sticky="nsew", padx=8, pady=6)
        self.guide = None

    def _scrolled(self, first, last):
        self.bar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:  # everything fits
            self.bar.grid_remove()
        else:
            self.bar.grid(row=0, column=1, sticky="ns", padx=2, pady=6)

    def show_guide(self, title, columns=()):
        """Fill an empty table with an explanation until it gets rows.

        columns is [(heading, colour, [line, ...]), ...].
        """
        self.hide_guide()
        self.guide = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=2, border_width=1, border_color=LINE)
        self.guide.place(relx=0, rely=0, relwidth=1, relheight=1)
        middle = ctk.CTkFrame(self.guide, fg_color="transparent")
        middle.place(relx=0.5, rely=0.48, anchor="center")
        ctk.CTkLabel(middle, text=title, font=body_font(14), text_color=MUTED).grid(
            row=0, column=0, columnspan=max(len(columns), 1), pady=(0, 14))
        for number, (heading, colour, lines) in enumerate(columns):
            card = ctk.CTkFrame(middle, fg_color=TILE, corner_radius=2, border_width=1, border_color="#354757")
            card.grid(row=1, column=number, sticky="nsew", padx=6)
            ctk.CTkFrame(card, fg_color=colour, height=3, width=220, corner_radius=0).pack(fill="x", padx=1, pady=(1, 0))
            ctk.CTkLabel(card, text=heading.upper(), font=display_font(14), text_color=colour).pack(
                anchor="w", padx=16, pady=(10, 2))
            ctk.CTkLabel(card, text="\n".join(lines), font=body_font(14), text_color=INK, justify="left", height=0).pack(
                anchor="w", padx=16, pady=(0, 14))

    def hide_guide(self):
        if self.guide:
            self.guide.destroy()
            self.guide = None

    def fill(self, rows):
        """rows is [(first column, other columns), ...]. Row n gets the id "n"."""
        self.hide_guide()
        self.view.delete(*self.view.get_children())
        for number, (first, others) in enumerate(rows):
            self.view.insert("", "end", iid=str(number), text=first, values=others)


class BaseScreen(ctk.CTkFrame):
    """What the main window expects of every screen."""

    note = ""  # shown in the status bar when the screen opens

    def __init__(self, window):
        super().__init__(window, fg_color=DESK, corner_radius=0)
        self.window = window

    def show_label(self):
        """Show the name of the chosen file."""

    def opened(self):
        """Called when the screen is shown or gets another file."""

    def closed(self):
        """Called when another screen is shown."""

    def file_changed(self):
        """Forget everything about the previous file."""

    def update_controls(self):
        """Switch buttons on or off."""


class Screen(BaseScreen):
    """A headline, warnings, one main area and a row of buttons."""

    def __init__(self, window):
        super().__init__(window)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.hero = Hero(self)
        self.hero.grid(row=0, column=0, sticky="ew")
        self.warning = ctk.CTkLabel(
            self, text="", anchor="w", justify="left", font=body_font(13), text_color=AMBER,
            fg_color=AMBER_DARK, corner_radius=2, padx=12,
        )
        self.buttons = ctk.CTkFrame(self, fg_color="transparent", height=0)
        self.buttons.grid(row=3, column=0, sticky="ew", padx=24, pady=(12, 14))
        self.bind("<Configure>", self._wrap_text)

    def _wrap_text(self, event):
        self.warning.configure(wraplength=event.width / self._get_widget_scaling() - 80)

    def show_text(self, first, second, hint="", warnings=(), tiles=()):
        """first and second are the two lines of the headline."""
        self.hero.first, self.hero.second, self.hero.hint = first, second, hint
        self.hero.tiles = list(tiles)
        self.warning.configure(text="\n".join(warnings))
        if warnings:
            self.warning.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 10), ipady=6)
        else:
            self.warning.grid_remove()
        self.show_label()

    def show_label(self):
        """The small label above the headline names the chosen file."""
        path = self.window.path
        self.hero.label = _shorten(path.name, 50) if path else "No file chosen"
        self.hero.draw()

    @property
    def headline(self):
        return f"{self.hero.first} {self.hero.second}"

    def enable(self, button, wanted):
        enable(button, wanted and not self.window.busy)


SEARCHED = [
    (f"{risk.value} risk", RISK_COLOURS[risk], [NAMES[t] for t, r in RISK.items() if r is risk]) for risk in Risk
]


class ScanScreen(Screen):
    def __init__(self, window):
        super().__init__(window)
        self.table = Table(self, [("Risk", 130), ("Type", 130), ("Where", 230), ("Value", 250)])
        self.table.grid(row=2, column=0, sticky="nsew", padx=24)
        self.table.view.bind("<ButtonRelease-1>", self._clicked)
        self.table.view.bind("<space>", lambda event: self.toggle(self.table.view.focus()))
        self.icons = {
            (risk, ticked): _tick_icon(risk, ticked, self.table.scale) for risk in Risk for ticked in (False, True)
        }
        self.all_button = button(self.buttons, "Select all", self.toggle_all)
        self.all_button.pack(side="left")
        self.redact_button = button(self.buttons, "Save redacted copy", self.redact, main=True)
        self.redact_button.pack(side="right")
        self.report_button = button(self.buttons, "Export report", self.export)
        self.report_button.pack(side="right", padx=8)
        self.file_changed()

    def file_changed(self):
        self.result, self.ticked, self.tried = None, set(), False
        self.table.fill([])
        if self.window.path is None:
            self.table.show_guide("A scan looks for these", SEARCHED)
        self.show_text("Check a file", "before you share it", "Choose a TXT, DOCX or PDF file to scan it for private information.")
        self.update_controls()

    def opened(self):
        path = self.window.path
        if path is None or self.tried:
            return
        self.tried = True
        if path.suffix.lower() not in KINDS:
            self.show_text(
                "This type of file", "cannot be scanned",
                "Only TXT, DOCX and PDF files can be scanned for text. "
                "You can still encrypt this file, and clean its metadata if it is a JPG or PNG picture.",
            )
            return
        self.show_text("Please wait", "Scanning the file")
        self.window.run_task(
            f"Scanning {path.name}", Action.SCAN, lambda: scan_file(path), self._show_result,
            failed=lambda: self.show_text("This file", "could not be scanned", "The reason is shown below."),
            count=lambda result: len(result.findings),
        )

    def _show_result(self, result):
        self.result = result
        if result.findings:
            hint = "Tick what you want to remove. Other copies of the same value are ticked with it."
        elif result.warnings:
            hint = "Nothing was found in the parts that could be read. Look through the rest of the file yourself."
        else:
            hint = "Automatic checks can miss things, so look through the file yourself before sharing it."
        counts = [(sum(f.risk is risk for f in result.findings), risk) for risk in Risk]
        number = len(result.findings)
        if number:
            words = ("Scan complete", "1 finding" if number == 1 else f"{number} findings")
        elif result.warnings:  # must not sound as if the file is safe
            words = ("Not everything", "could be checked")
        else:
            words = ("Scan complete", "No private information found")
        self.show_text(*words, hint, result.warnings, [
            (str(count), f"{risk.value} risk", RISK_COLOURS[risk]) for count, risk in counts
        ] if number else [])
        self.table.fill([(f"  {f.risk.value}", (f.type.value, f.location, f.masked)) for f in result.findings])
        if not result.findings and not result.warnings:
            self.table.show_guide("The file was checked for these", SEARCHED)
        self.value_keys = [value_key(f) for f in result.findings]
        self._refresh_rows(range(len(result.findings)))
        if result.findings:
            self.table.view.focus("0")

    def _refresh_rows(self, numbers):
        for n in numbers:
            finding, ticked = self.result.findings[n], n in self.ticked
            # A ticked value is barred out, as it will be in the redacted copy.
            value = "\u2588" * min(len(finding.masked), 24) if ticked else finding.masked
            self.table.view.item(str(n), image=self.icons[finding.risk, ticked], tags=("marked",) if ticked else (),
                                 values=(finding.type.value, finding.location, value))

    def _clicked(self, event):
        if self.table.view.identify_region(event.x, event.y) in ("cell", "tree"):
            self.toggle(self.table.view.identify_row(event.y))

    def toggle(self, row):
        if not row or self.window.busy:
            return
        n = int(row)
        same = {i for i, key in enumerate(self.value_keys) if key == self.value_keys[n]}
        self.ticked = self.ticked - same if n in self.ticked else self.ticked | same
        self._refresh_rows(same)
        self.update_controls()

    def toggle_all(self):
        everything = set(range(len(self.result.findings)))
        self.ticked = set() if self.ticked == everything else everything
        self._refresh_rows(everything)
        self.update_controls()

    def update_controls(self):
        findings = self.result.findings if self.result else []
        all_ticked = bool(findings) and len(self.ticked) == len(findings)
        self.all_button.configure(text="CLEAR SELECTION" if all_ticked else "SELECT ALL")
        self.enable(self.all_button, findings)
        self.enable(self.report_button, self.result)
        self.enable(self.redact_button, self.ticked)

    def redact(self):
        path, selected = self.window.path, [self.result.findings[n] for n in sorted(self.ticked)]

        def done(result):
            places = "1 place" if result.removed == 1 else f"{result.removed} places"
            self.window.show_status(
                f"Saved {result.path.name} with {places} removed. The original still contains everything.",
                new_path=result.path,
            )

        self.window.run_task("Saving the redacted copy", Action.REDACT, lambda: redact_file(path, selected), done,
                             saving=True, count=lambda result: result.removed)

    def export(self):
        path, result = self.window.path, self.result
        self.window.run_task(
            "Exporting the report", Action.EXPORT_REPORT, lambda: export_report(path, result),
            lambda new: self.window.show_status(f"Saved {new.name}. It shows masked values only.", new_path=new),
            saving=True, count=lambda new: len(result.findings),
        )


HIDDEN_DETAILS = [
    ("Documents", "#8fb0c8", ["Author and company", "Dates", "Program used"]),
    ("Photos", "#ff5533", ["GPS location", "Camera", "Date taken"]),
]


class MetadataScreen(Screen):
    def __init__(self, window):
        super().__init__(window)
        self.table = Table(self, [("Detail", 320), ("Value", 440)])
        self.table.grid(row=2, column=0, sticky="nsew", padx=24)
        self.clean_button = button(self.buttons, "Save cleaned copy", self.clean, main=True)
        self.clean_button.pack(side="right")
        self.file_changed()

    def file_changed(self):
        self.metadata, self.tried = None, False
        self.table.fill([])
        if self.window.path is None:
            self.table.show_guide("Hidden details that files often carry", HIDDEN_DETAILS)
        self.show_text("See what a file", "says about you", "Choose a DOCX, PDF, JPG or PNG file to see its hidden details.")
        self.update_controls()

    def opened(self):
        path = self.window.path
        if path is None or self.tried:
            return
        self.tried = True
        if path.suffix.lower() not in SPLITTERS:
            self.show_text(
                "This type of file", "has no metadata to show",
                "Metadata can be shown for DOCX, PDF, JPG and PNG files only. You can still encrypt this file.",
            )
            return
        self.show_text("Please wait", "Reading hidden details")
        self.window.run_task(
            f"Reading {path.name}", Action.VIEW_METADATA, lambda: read_metadata(path), self._show_result,
            failed=lambda: self.show_text("This file", "could not be read", "The reason is shown below."),
            count=lambda metadata: len(metadata.items),
        )

    def _show_result(self, metadata):
        self.metadata = metadata
        number = len(metadata.items)
        if number:
            self.show_text(
                "Metadata checked", "1 hidden detail found" if number == 1 else f"{number} hidden details found",
                "These travel with the file when you share it. A cleaned copy looks the same without them.",
                metadata.warnings,
            )
        else:
            self.show_text("Metadata checked", "No hidden details found", "This file has no metadata to remove.", metadata.warnings)
        self.table.fill([(item.name, (item.value,)) for item in metadata.items])

    def update_controls(self):
        self.enable(self.clean_button, self.metadata and self.metadata.items)

    def clean(self):
        path = self.window.path

        def done(result):
            details = "1 hidden detail" if result.removed == 1 else f"{result.removed} hidden details"
            self.window.show_status(
                f"Saved {result.path.name} without {details}. The original still contains them.", new_path=result.path,
            )

        self.window.run_task("Saving the cleaned copy", Action.CLEAN_METADATA, lambda: clean_metadata(path), done,
                             saving=True, count=lambda result: result.removed)


ENCRYPTION_TILES = [("AES", "256-bit GCM", "#ff5533"), ("KDF", "Scrypt key", "#8fb0c8")]


class EncryptScreen(Screen):
    def __init__(self, window):
        super().__init__(window)
        self.grid_rowconfigure(2, weight=0)
        self.grid_rowconfigure(4, weight=1)
        form = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=2, border_width=1, border_color=LINE)
        form.grid(row=2, column=0, sticky="ew", padx=24)
        self.mode = ctk.CTkSegmentedButton(
            form, values=["Encrypt", "Decrypt"], command=lambda mode: self.set_mode(mode), font=display_font(13), height=34,
            width=200, dynamic_resizing=False, fg_color=DESK, selected_color=ACCENT, selected_hover_color=ACCENT, unselected_color=DESK,
            unselected_hover_color=TILE, text_color=INK, corner_radius=2,
        )
        self.mode.grid(row=0, column=0, sticky="w", padx=20, pady=(20, 12))
        self.password_label = self._label(form, "Password", 1)
        self.password = self._entry(form, 2)
        self.repeated_label = self._label(form, "Repeat the password", 3)
        self.repeated = self._entry(form, 4)
        self.show_password = ctk.CTkCheckBox(
            form, text="Show password", command=self._show_or_hide, font=body_font(13), text_color=INK,
            fg_color=ACCENT, hover_color=ACCENT_DARK, checkbox_width=20, checkbox_height=20, corner_radius=2,
            border_width=1, border_color="#5d7080",
        )
        self.show_password.grid(row=5, column=0, sticky="w", padx=20, pady=(6, 20))
        self.run_button = button(self.buttons, "Save encrypted copy", self.run, main=True)
        self.run_button.pack(side="left")
        self.set_mode("Encrypt")

    def _label(self, form, text, row):
        label = ctk.CTkLabel(form, text=text, anchor="w", text_color=INK, font=body_font(13))
        label.grid(row=row, column=0, sticky="w", padx=20)
        return label

    def _entry(self, form, row):
        entry = ctk.CTkEntry(form, width=360, height=34, show="\u2022", font=body_font(14), corner_radius=2,
                             fg_color=DESK, border_color="#5d7080", border_width=1, text_color=INK)
        entry.grid(row=row, column=0, sticky="w", padx=20, pady=(0, 10))
        entry.bind("<Return>", lambda event: self.run())
        entry.bind("<KeyRelease>", lambda event: self.update_controls())
        return entry

    def _show_or_hide(self):
        for entry in (self.password, self.repeated):
            entry.configure(show="" if self.show_password.get() else "\u2022")

    def clear_passwords(self):
        """Passwords must not stay on the screen or in the window's memory."""
        self.password.delete(0, "end")
        self.repeated.delete(0, "end")
        self.show_password.deselect()
        self._show_or_hide()
        self.update_controls()

    def set_mode(self, mode):
        self.mode.set(mode)
        if mode == "Encrypt":
            self.repeated_label.grid()
            self.repeated.grid()
            self.run_button.configure(text="SAVE ENCRYPTED COPY")
            self.show_text("Lock a file", "with a password",
                           f"Use at least {MIN_PASSWORD_LENGTH} characters. A forgotten password cannot be recovered, "
                           "and neither can the encrypted file.", tiles=ENCRYPTION_TILES)
        else:
            self.repeated_label.grid_remove()
            self.repeated.grid_remove()
            self.run_button.configure(text="SAVE DECRYPTED COPY")
            self.show_text("Unlock a file", "with its password", "Choose a file that was encrypted with this application.",
                           tiles=ENCRYPTION_TILES)
        self.clear_passwords()

    def file_changed(self):
        encrypted = self.window.path.suffix.lower() == ENDING
        self.set_mode("Decrypt" if encrypted else "Encrypt")

    def closed(self):
        self.clear_passwords()

    def update_controls(self):
        self.mode.configure(state="disabled" if self.window.busy else "normal")
        filled = self.password.get() and (self.mode.get() == "Decrypt" or self.repeated.get())
        self.enable(self.run_button, self.window.path and filled)

    def run(self):
        if self.run_button.cget("state") == "disabled":
            return
        path, password, repeated = self.window.path, self.password.get(), self.repeated.get()

        def done(new):
            self.clear_passwords()
            if new.name.endswith(ENDING):
                self.window.show_status(
                    f"Saved {new.name}. The original can still be opened by anyone, so delete it if it must stay secret.",
                    "warning", new_path=new,
                )
            else:
                self.window.show_status(f"Saved {new.name}.", new_path=new)

        if self.mode.get() == "Encrypt":
            self.window.run_task("Encrypting", Action.ENCRYPT, lambda: encrypt_file(path, password, repeated), done,
                                 saving=True)
        else:
            self.window.run_task("Decrypting", Action.DECRYPT, lambda: decrypt_file(path, password), done, saving=True)


class LogScreen(Screen):
    def __init__(self, window):
        super().__init__(window)
        self.table = Table(self, [("Time", 200), ("Action", 180), ("Result", 120), ("File type", 120), ("Items", 100)])
        self.table.grid(row=2, column=0, sticky="nsew", padx=24)
        self.show_text("Activity log", "What has been done", "File names, passwords and private values are never recorded.")

    def show_label(self):
        self.hero.label = "Stored on this computer only"
        self.hero.draw()

    def opened(self):
        entries = read_log()
        self.table.fill([
            (e.get("time", ""), (e.get("action", ""), e.get("result", ""), e.get("file_type", ""), e.get("count", "")))
            for e in reversed(entries)
        ])
        if not entries:
            self.table.show_guide("Nothing has been recorded yet. Your actions will be listed here.")


def _shorten(text, length):
    if len(text) <= length:
        return text
    half = length // 2 - 1
    return f"{text[:half]}...{text[-half:]}"


def _tick_icon(risk, ticked, scale):
    """A tick box followed by a dot in the colour of the risk."""
    big = 4  # drawn larger and then reduced, for smooth edges
    unit = scale * big
    picture = Image.new("RGBA", (round(44 * unit), round(20 * unit)))
    draw = ImageDraw.Draw(picture)
    box = [2 * unit, 2 * unit, 18 * unit, 18 * unit]
    draw.rounded_rectangle(box, 3 * unit, fill=ACCENT if ticked else PANEL, outline=ACCENT if ticked else "#5d7080",
                           width=round(1.5 * unit))
    if ticked:
        draw.line([(6 * unit, 10 * unit), (9 * unit, 13.5 * unit), (14.5 * unit, 6.5 * unit)], fill="white",
                  width=round(2 * unit), joint="curve")
    draw.ellipse([30 * unit, 5 * unit, 40 * unit, 15 * unit], fill=RISK_COLOURS[risk])
    return ImageTk.PhotoImage(picture.resize((picture.width // big, picture.height // big), Image.LANCZOS))

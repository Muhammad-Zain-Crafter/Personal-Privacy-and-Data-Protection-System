"""The home page: what the application does, and a card for each of its tools."""

import tkinter as tk
from tkinter import font as tkfont

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from app.screens import (
    ACCENT, BODY, DESK, DISPLAY, INK, LINE, MUTED, PANEL, TILE, BaseScreen, button, enable, glow_picture,
)

CARDS = [
    ("Scan and redact", "Find ID numbers, cards and passwords, then remove them from a copy."),
    ("Metadata", "See and remove the hidden details in photos and documents."),
    ("Encrypt and decrypt", "Lock any file with a password, and unlock it again when you need it."),
]


class HomeScreen(BaseScreen):
    note = "Your original files are never changed. Every result is saved as a new file."

    def __init__(self, window):
        super().__init__(window)
        self.scale_factor = ctk.ScalingTracker.get_window_scaling(window)
        self.canvas = tk.Canvas(self, bg=DESK, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda event: self.draw())
        self.start_button = button(self.canvas, "Choose a file to check", window.choose_file, main=True)
        self.pictures = []  # tkinter does not keep pictures by itself

    def px(self, size):
        return round(size * self.scale_factor)

    def update_controls(self):
        enable(self.start_button, not self.window.busy)

    # --- Drawing ----------------------------------------------------------------

    def draw(self):
        canvas, px = self.canvas, self.px
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 50:
            return  # not on the screen yet
        canvas.delete("all")
        self.pictures = [glow_picture(width, height)]
        canvas.create_image(0, 0, image=self.pictures[0], anchor="nw")

        gap = px(16)
        card_width = min(px(350), (width - px(48) - 2 * gap) // 3)
        card_height = min(px(270), height - px(236) - px(20))
        top = max(0, (height - px(236) - card_height - px(20)) // 2)  # centred in a large window
        middle = width // 2

        text = canvas.create_text(middle, top + px(30), text="Works without the internet", fill="#c3d0db",
                                  font=("Consolas", -px(13)))
        x0, y0, x1, y1 = canvas.bbox(text)
        box = canvas.create_rectangle(x0 - px(10), y0 - px(4), x1 + px(10), y1 + px(4), fill=TILE, outline="#41566a")
        canvas.tag_lower(box, text)
        for line, y, colour in (("Check, clean and lock", 78, MUTED), ("your personal files", 118, INK)):
            canvas.create_text(middle, top + px(y), text=line.upper(), fill=colour, font=(DISPLAY, -px(40)))
        canvas.create_text(middle, top + px(156), fill=MUTED, font=(BODY, -px(14)),
                           text="Find out what a file reveals about you before you share it.")
        canvas.create_window(middle, top + px(196), window=self.start_button)

        left = middle - (3 * card_width + 2 * gap) // 2
        for number, (name, description) in enumerate(CARDS):
            self._card(left + number * (card_width + gap), top + px(236), card_width, card_height, name, description)

    def _card(self, x, y, width, height, name, description):
        canvas, px = self.canvas, self.px
        tag = "card_" + name.replace(" ", "_")  # tkinter would split a tag at its spaces
        frame = canvas.create_rectangle(x, y, x + width, y + height, fill=PANEL, outline="#354757", tags=tag)
        art_height = height - px(100)
        canvas.create_rectangle(x + px(12), y + px(12), x + width - px(12), y + art_height, fill=DESK, outline=LINE,
                                tags=tag)
        art = {"Scan and redact": self._scan_art, "Metadata": self._metadata_art}.get(name, self._lock_art)
        art_width = min(px(250), width - px(48))
        art(x + (width - art_width) // 2, y + px(12), art_width, art_height - px(12), tag)
        canvas.create_text(x + px(14), y + art_height + px(24), text=name.upper(), anchor="w", fill=INK,
                           font=(DISPLAY, -px(16)), tags=tag)
        canvas.create_text(x + px(14), y + art_height + px(42), text=description, anchor="nw", fill=MUTED,
                           width=width - px(28), font=(BODY, -px(13)), tags=tag)

        def highlight(on):
            canvas.itemconfigure(frame, outline=ACCENT if on else "#354757", fill=TILE if on else PANEL)
            canvas.configure(cursor="hand2" if on else "")

        canvas.tag_bind(tag, "<Enter>", lambda event: highlight(True))
        canvas.tag_bind(tag, "<Leave>", lambda event: highlight(False))
        canvas.tag_bind(tag, "<ButtonRelease-1>", lambda event: self.window.show_screen(name))

    def _rows(self, y, height, count):
        """The middle of evenly spaced rows. If there is little room, there are fewer rows."""
        while count * self.px(22) > height:
            count -= 1
        step = min(self.px(30), height / count)
        return [round(y + height / 2 + (n - (count - 1) / 2) * step) for n in range(count)]

    def _text(self, x, y, text, colour, tag, size=13, **options):
        return self.canvas.create_text(x, y, text=text, anchor="w", fill=colour, font=(BODY, -self.px(size)), tags=tag,
                                       **options)

    def _scan_art(self, x, y, width, height, tag):
        """A form with its private values removed."""
        bar = self.px(7)
        for row, (label, length) in zip(self._rows(y, height, 4), (("City", 0), ("CNIC", 1), ("Password", 0.6), ("Card", 0.86))):
            self._text(x, row, label, MUTED, tag)
            start = x + self.px(84)
            if length:
                end = start + (width - self.px(84)) * length
                self.canvas.create_rectangle(start, row - bar, round(end), row + bar, fill=ACCENT, outline="", tags=tag)
            else:
                self._text(start, row, "Lahore", INK, tag)

    def _metadata_art(self, x, y, width, height, tag):
        """A photo and the hidden details that were removed from it."""
        size = round(min(self.px(104), height - self.px(24)))
        self._picture(x + size // 2, y + height // 2, _photo(size), tag)
        for row, label in zip(self._rows(y, height, 4), ("GPS location", "Camera", "Date taken", "Author")):
            text = self._text(x + size + self.px(22), row, label, MUTED, tag)
            x0, _, x1, _ = self.canvas.bbox(text)
            self.canvas.create_line(x0 - self.px(3), row + 1, x1 + self.px(3), row + 1, fill="#ff5533",
                                    width=self.px(2), tags=tag)

    def _lock_art(self, x, y, width, height, tag):
        """A lock and a filled-in password."""
        size = round(min(self.px(96), height - self.px(24)))
        self._picture(x + size // 2, y + height // 2, _lock(size), tag)
        left, middle, half = x + size + self.px(18), y + height // 2, self.px(16)
        self.canvas.create_rectangle(left, middle - half, x + width, middle + half, fill=PANEL, outline="#5d7080", tags=tag)
        dots = "\u2022" * 10
        font = (BODY, -self.px(16))
        while tkfont.Font(self.canvas, font).measure(dots) > x + width - left - self.px(20):
            dots = dots[1:]
        self.canvas.create_text(left + self.px(10), middle, text=dots, anchor="w", fill=INK, font=font, tags=tag)

    def _picture(self, x, y, picture, tag):
        self.pictures.append(ImageTk.PhotoImage(picture))
        self.canvas.create_image(x, y, image=self.pictures[-1], tags=tag)


def _photo(size):
    """A small landscape photo, drawn larger and then reduced for smooth edges."""
    n = 400
    picture = Image.new("RGB", (n, n), "#26404f")
    draw = ImageDraw.Draw(picture)
    draw.ellipse([250, 70, 330, 150], fill="#f2b45a")
    draw.polygon([(0, 330), (130, 160), (260, 330)], fill="#7f97a8")
    draw.polygon([(120, 340), (270, 210), (420, 340)], fill="#5b7487")
    draw.rectangle([0, 325, n, n], fill="#3b5364")
    draw.rectangle([0, 0, n - 1, n - 1], outline=INK, width=14)
    return picture.resize((size, size), Image.LANCZOS)


def _lock(size):
    n = 400
    picture = Image.new("RGBA", (n, n))
    draw = ImageDraw.Draw(picture)
    draw.arc([110, 30, 290, 210], 180, 360, fill=INK, width=34)
    draw.rectangle([110, 118, 143, 190], fill=INK)
    draw.rectangle([257, 118, 290, 190], fill=INK)
    draw.rounded_rectangle([60, 180, 340, 375], 20, fill=ACCENT)
    draw.ellipse([176, 230, 224, 278], fill="white")
    draw.rectangle([190, 262, 210, 325], fill="white")
    return picture.resize((size, size), Image.LANCZOS)

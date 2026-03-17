"""
Flasher GUI — ISO to USB using dd
"""

import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading

from flasher.core import FlashOperation, DriveInfo, list_drives, _bytes_to_human


# ── Colour palette ────────────────────────────────────────────────────────────
BG         = "#1e1e2e"
BG2        = "#2a2a3e"
ACCENT     = "#7c3aed"
ACCENT_HOV = "#6d28d9"
SUCCESS    = "#22c55e"
DANGER     = "#ef4444"
WARNING    = "#f59e0b"
FG         = "#e2e8f0"
FG_DIM     = "#94a3b8"
BORDER     = "#3f3f5e"
BAR_BG     = "#3f3f5e"
BAR_FG     = "#7c3aed"


def _hex(color: str) -> str:
    return color


class RoundedButton(tk.Canvas):
    """A simple rounded-rectangle button widget."""

    def __init__(
        self, parent, text, command=None,
        bg=ACCENT, fg=FG, hover_bg=ACCENT_HOV,
        width=160, height=38, radius=8, font=None,
        state="normal", **kwargs
    ):
        super().__init__(
            parent, width=width, height=height,
            bg=parent["bg"], highlightthickness=0, **kwargs
        )
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg
        self._radius = radius
        self._text = text
        self._command = command
        self._font = font or ("Segoe UI", 10, "bold")
        self._state = state
        self._draw(bg)

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)

    def _rounded_rect(self, x1, y1, x2, y2, r, **kwargs):
        points = [
            x1+r, y1,
            x2-r, y1,
            x2, y1, x2, y1+r,
            x2, y2-r,
            x2, y2, x2-r, y2,
            x1+r, y2,
            x1, y2, x1, y2-r,
            x1, y1+r,
            x1, y1, x1+r, y1,
        ]
        return self.create_polygon(points, smooth=True, **kwargs)

    def _draw(self, fill):
        self.delete("all")
        w = int(self["width"])
        h = int(self["height"])
        self._rounded_rect(2, 2, w-2, h-2, self._radius, fill=fill, outline="")
        text_color = FG_DIM if self._state == "disabled" else self._fg
        self.create_text(w//2, h//2, text=self._text, fill=text_color,
                         font=self._font)

    def configure(self, **kwargs):
        if "state" in kwargs:
            self._state = kwargs.pop("state")
            fill = BG2 if self._state == "disabled" else self._bg
            self._draw(fill)
        super().configure(**kwargs)

    def _on_enter(self, _):
        if self._state != "disabled":
            self._draw(self._hover_bg)

    def _on_leave(self, _):
        fill = BG2 if self._state == "disabled" else self._bg
        self._draw(fill)

    def _on_click(self, _):
        if self._state != "disabled" and self._command:
            self._command()


class FlasherApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Flasher — ISO to USB")
        self.resizable(False, False)
        self.configure(bg=BG)
        self._flash_op: FlashOperation | None = None
        self._iso_path = tk.StringVar()
        self._drive_var = tk.StringVar()
        self._status_text = tk.StringVar(value="Ready.")
        self._progress_var = tk.DoubleVar(value=0.0)
        self._speed_var = tk.StringVar(value="")
        self._drives: list[DriveInfo] = []

        self._build_ui()
        self._refresh_drives()
        self._center()

    # ── UI Construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        pad = dict(padx=20, pady=10)

        # ── Header ──────────────────────────────────────────────────────────
        header = tk.Frame(self, bg=BG2)
        header.pack(fill="x")
        tk.Label(
            header, text="⚡  Flasher", font=("Segoe UI", 18, "bold"),
            bg=BG2, fg=FG, pady=14
        ).pack(side="left", padx=24)
        tk.Label(
            header, text="Write ISO images to USB drives",
            font=("Segoe UI", 10), bg=BG2, fg=FG_DIM
        ).pack(side="left")

        # ── Body ─────────────────────────────────────────────────────────────
        body = tk.Frame(self, bg=BG, padx=24, pady=18)
        body.pack(fill="both")

        # ISO selection
        self._section_label(body, "1 · Select ISO Image")
        iso_row = tk.Frame(body, bg=BG)
        iso_row.pack(fill="x", pady=(4, 12))
        self._iso_entry = tk.Entry(
            iso_row, textvariable=self._iso_path,
            width=46, bg=BG2, fg=FG, relief="flat",
            insertbackground=FG, font=("Segoe UI", 10),
            disabledbackground=BG2, disabledforeground=FG_DIM
        )
        self._iso_entry.pack(side="left", ipady=6, ipadx=4)
        self._add_border(self._iso_entry)
        RoundedButton(
            iso_row, "Browse…", command=self._browse_iso,
            width=100, height=34, bg=BG2, hover_bg=BORDER
        ).pack(side="left", padx=(8, 0))

        # Drive selection
        self._section_label(body, "2 · Select Target USB Drive")
        drive_row = tk.Frame(body, bg=BG)
        drive_row.pack(fill="x", pady=(4, 12))

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Flash.TCombobox",
            fieldbackground=BG2, background=BG2,
            foreground=FG, bordercolor=BORDER,
            arrowcolor=FG_DIM, selectbackground=ACCENT,
            selectforeground=FG
        )
        style.map(
            "Flash.TCombobox",
            fieldbackground=[("readonly", BG2)],
            selectbackground=[("readonly", ACCENT)],
        )
        self._drive_combo = ttk.Combobox(
            drive_row, textvariable=self._drive_var,
            style="Flash.TCombobox", state="readonly",
            width=44, font=("Segoe UI", 10)
        )
        self._drive_combo.pack(side="left", ipady=5)
        RoundedButton(
            drive_row, "↻", command=self._refresh_drives,
            width=40, height=34, bg=BG2, hover_bg=BORDER,
            font=("Segoe UI", 14)
        ).pack(side="left", padx=(8, 0))

        # Drive info bar
        self._drive_info_var = tk.StringVar(value="")
        tk.Label(
            body, textvariable=self._drive_info_var,
            bg=BG, fg=FG_DIM, font=("Segoe UI", 9), anchor="w"
        ).pack(fill="x", pady=(0, 10))
        self._drive_combo.bind("<<ComboboxSelected>>", self._on_drive_select)

        # Separator
        tk.Frame(body, bg=BORDER, height=1).pack(fill="x", pady=6)

        # ── Progress section ─────────────────────────────────────────────────
        self._section_label(body, "3 · Flash")

        prog_frame = tk.Frame(body, bg=BG)
        prog_frame.pack(fill="x", pady=(6, 4))
        self._prog_canvas = tk.Canvas(
            prog_frame, height=20, bg=BAR_BG,
            highlightthickness=1, highlightbackground=BORDER
        )
        self._prog_canvas.pack(fill="x")
        self._prog_canvas.bind("<Configure>", self._redraw_bar)

        # status & speed row
        info_row = tk.Frame(body, bg=BG)
        info_row.pack(fill="x", pady=(4, 14))
        tk.Label(
            info_row, textvariable=self._status_text,
            bg=BG, fg=FG_DIM, font=("Segoe UI", 9), anchor="w"
        ).pack(side="left")
        tk.Label(
            info_row, textvariable=self._speed_var,
            bg=BG, fg=ACCENT, font=("Segoe UI", 9, "bold"), anchor="e"
        ).pack(side="right")

        # ── Action buttons ────────────────────────────────────────────────────
        btn_row = tk.Frame(body, bg=BG)
        btn_row.pack(fill="x", pady=(0, 6))
        self._flash_btn = RoundedButton(
            btn_row, "⚡  Flash Now", command=self._start_flash,
            width=160, height=40, bg=ACCENT, hover_bg=ACCENT_HOV
        )
        self._flash_btn.pack(side="left")
        self._cancel_btn = RoundedButton(
            btn_row, "✕  Cancel", command=self._cancel_flash,
            width=120, height=40, bg="#4b1212", hover_bg=DANGER,
            state="disabled"
        )
        self._cancel_btn.pack(side="left", padx=(12, 0))

        # Footer
        tk.Label(
            self, text="Uses dd · requires sudo · data on target will be erased",
            bg=BG, fg=FG_DIM, font=("Segoe UI", 8)
        ).pack(pady=(0, 10))

    def _section_label(self, parent, text):
        tk.Label(
            parent, text=text, bg=BG, fg=ACCENT,
            font=("Segoe UI", 10, "bold"), anchor="w"
        ).pack(fill="x")

    def _add_border(self, widget):
        """Wrap widget in a 1-px border frame."""
        # Already done via relief; just highlight on focus
        widget.bind("<FocusIn>",  lambda _: widget.config(highlightbackground=ACCENT, highlightthickness=1))
        widget.bind("<FocusOut>", lambda _: widget.config(highlightthickness=0))

    # ── Drive management ──────────────────────────────────────────────────────

    def _refresh_drives(self):
        self._drives = list_drives()
        labels = [d.label for d in self._drives]
        if not labels:
            labels = ["No drives found"]
        self._drive_combo["values"] = labels
        if labels:
            self._drive_combo.current(0)
        self._on_drive_select()

    def _on_drive_select(self, _=None):
        idx = self._drive_combo.current()
        if 0 <= idx < len(self._drives):
            d = self._drives[idx]
            removable_tag = "✓ Removable" if d.removable else "⚠ Not removable"
            self._drive_info_var.set(
                f"{removable_tag} · {_bytes_to_human(d.size_bytes)} · {d.device}"
            )
        else:
            self._drive_info_var.set("")

    # ── Flash actions ─────────────────────────────────────────────────────────

    def _browse_iso(self):
        path = filedialog.askopenfilename(
            title="Select ISO Image",
            filetypes=[("ISO images", "*.iso"), ("All files", "*.*")]
        )
        if path:
            self._iso_path.set(path)

    def _start_flash(self):
        iso = self._iso_path.get().strip()
        if not iso or not os.path.isfile(iso):
            messagebox.showerror("No ISO", "Please select a valid ISO image file.")
            return

        idx = self._drive_combo.current()
        if idx < 0 or idx >= len(self._drives):
            messagebox.showerror("No Drive", "Please select a USB drive.")
            return

        drive = self._drives[idx]
        if not drive.removable:
            if not messagebox.askyesno(
                "Warning",
                f"{drive.device} is not marked as removable.\n"
                "Are you absolutely sure you want to flash to this device?\n\n"
                "ALL DATA WILL BE PERMANENTLY ERASED.",
                icon="warning"
            ):
                return

        confirmed = messagebox.askyesno(
            "Confirm Flash",
            f"This will ERASE all data on:\n\n  {drive.label}\n\n"
            f"and write:\n  {os.path.basename(iso)}\n\n"
            "This cannot be undone. Continue?",
            icon="warning"
        )
        if not confirmed:
            return

        # Reset UI
        self._progress_var.set(0)
        self._redraw_bar()
        self._set_busy(True)
        self._status_text.set("Starting…")
        self._speed_var.set("")

        self._flash_op = FlashOperation(
            iso_path=iso,
            device=drive.device,
            on_progress=self._on_progress,
            on_done=self._on_done,
        )
        self._flash_op.start()

    def _cancel_flash(self):
        if self._flash_op:
            self._flash_op.cancel()

    # ── Callbacks from background thread ─────────────────────────────────────

    def _on_progress(self, written: int, total: int, speed: float):
        pct = (written / total * 100) if total > 0 else 0
        self.after(0, self._update_progress, pct, written, total, speed)

    def _update_progress(self, pct, written, total, speed):
        self._progress_var.set(pct)
        self._redraw_bar()
        written_h = _bytes_to_human(written)
        total_h   = _bytes_to_human(total)
        self._status_text.set(f"{written_h} / {total_h}  ({pct:.1f}%)")
        if speed > 0:
            self._speed_var.set(f"{_bytes_to_human(speed)}/s")

    def _on_done(self, success: bool, message: str):
        self.after(0, self._finish_ui, success, message)

    def _finish_ui(self, success: bool, message: str):
        self._set_busy(False)
        if success:
            self._progress_var.set(100)
            self._redraw_bar(color=SUCCESS)
            self._status_text.set(message)
            self._speed_var.set("")
            messagebox.showinfo("Done", message)
        else:
            self._redraw_bar(color=DANGER)
            self._status_text.set(message)
            messagebox.showerror("Failed", message)

    # ── Progress bar drawing ──────────────────────────────────────────────────

    def _redraw_bar(self, _=None, color=BAR_FG):
        c = self._prog_canvas
        c.delete("bar")
        pct = self._progress_var.get()
        w   = c.winfo_width()
        h   = c.winfo_height()
        if w < 2:
            return
        fill_w = int(w * pct / 100)
        if fill_w > 0:
            c.create_rectangle(0, 0, fill_w, h, fill=color, outline="", tags="bar")
        # percentage label
        c.delete("label")
        c.create_text(
            w // 2, h // 2,
            text=f"{pct:.0f}%",
            fill=FG, font=("Segoe UI", 8, "bold"),
            tags="label"
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _set_busy(self, busy: bool):
        self._flash_btn.configure(state="disabled" if busy else "normal")
        self._cancel_btn.configure(state="normal" if busy else "disabled")

    def _center(self):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w  = self.winfo_width()
        h  = self.winfo_height()
        x  = (sw - w) // 2
        y  = (sh - h) // 2
        self.geometry(f"+{x}+{y}")


def main():
    app = FlasherApp()
    app.mainloop()


if __name__ == "__main__":
    main()

"""
NeonClock — transparent always-on-top overlay clock & countdown timer for Windows.

Single-file app. Stack: tkinter (overlay window), ntplib (soft NTP correction),
numpy + sounddevice (synthesized tones; falls back to winsound, then silence).

Run:        python neonclock.py
Package:    pyinstaller --onefile --noconsole --name NeonClock neonclock.py

Interaction:
  * Drag the digits to move the overlay.
  * Click the yellow triangle to type a countdown (digits only, filled
    right-to-left as HH:MM:SS). Enter starts, Esc cancels.
  * Click the timer digits to pause/resume a running countdown.
  * Right-click the digits for the menu: Resync NTP / Always on Top / Exit.

The window background is a chroma-key color that Windows renders fully
transparent; transparent pixels do not receive mouse input, so the overlay is
click-through everywhere except on the drawn digits/glow themselves.
"""

import sys
import time
import threading
import datetime
import tkinter as tk
import tkinter.font as tkfont

# ---------------------------------------------------------------- appearance

TRANSPARENT_KEY = "#010203"   # chroma key — never visible, never used for glyphs

CLOCK_COLOR = "#39FF14"       # soft neon green
CLOCK_GLOW = "#124f0a"
TIMER_COLOR = "#FF3333"       # red countdown
TIMER_GLOW = "#4f1010"
ARROW_COLOR = "#FFD700"       # yellow dropdown triangle
ENTRY_COLOR = "#FF8888"       # timer color while typing a new duration

PREFERRED_FONTS = ("DS-Digital", "Consolas", "Courier New")
CLOCK_SIZE = 64
TIMER_SIZE = 34
MARGIN = 24                   # canvas padding so the glow is never clipped

# --------------------------------------------------------------------- audio

AMPLITUDE = 0.15
SAMPLE_RATE = 44100
FADE_S = 0.005                # 5 ms fade in/out on every tone

try:
    import numpy as np
    import sounddevice as sd
    _AUDIO = "sounddevice"
except Exception:
    np = sd = None
    try:
        import winsound
        _AUDIO = "winsound"
    except Exception:
        winsound = None
        _AUDIO = None


def _render_sequence(notes):
    """notes: list of (freq_hz, duration_s, gap_after_s) -> float32 waveform."""
    chunks = []
    fade_n = int(SAMPLE_RATE * FADE_S)
    for freq, dur, gap in notes:
        n = int(SAMPLE_RATE * dur)
        t = np.arange(n) / SAMPLE_RATE
        wave = AMPLITUDE * np.sin(2 * np.pi * freq * t)
        if fade_n and n > 2 * fade_n:
            env = np.ones(n)
            env[:fade_n] = np.linspace(0.0, 1.0, fade_n)
            env[-fade_n:] = np.linspace(1.0, 0.0, fade_n)
            wave *= env
        chunks.append(wave)
        if gap > 0:
            chunks.append(np.zeros(int(SAMPLE_RATE * gap)))
    return np.concatenate(chunks).astype("float32")


def play_notes(notes):
    """Play a tone sequence without blocking the UI. Silent on any failure."""
    def worker():
        try:
            if _AUDIO == "sounddevice":
                sd.play(_render_sequence(notes), SAMPLE_RATE, blocking=True)
            elif _AUDIO == "winsound":
                for freq, dur, gap in notes:
                    winsound.Beep(int(freq), max(50, int(dur * 1000)))
                    if gap > 0:
                        time.sleep(gap)
        except Exception:
            pass
    threading.Thread(target=worker, daemon=True).start()


def timer_ping():
    # Soft double-ping: 880 Hz then 1100 Hz, 80 ms each.
    play_notes([(880, 0.08, 0.06), (1100, 0.08, 0.0)])


def hourly_chime(hour24):
    """Hour-dependent chime, always under 2 s total."""
    hour = hour24 % 12 or 12
    if hour in (3, 6, 9, 12):
        # Harmonic: perfect 4th/5th flavored, gentle and musical.
        notes = [(440, 0.45, 0.08), (550, 0.45, 0.08), (660, 0.55, 0.0)]
    else:
        # Diatonic with minor-2nd tension — deliberately a little uneasy.
        notes = [(440, 0.45, 0.08), (494, 0.45, 0.08), (523, 0.55, 0.0)]
    play_notes(notes)

# ----------------------------------------------------------------------- NTP

NTP_HOSTS = ("time.windows.com", "pool.ntp.org")


class NtpOffset:
    """Holds a soft correction (seconds) applied on top of the system clock."""

    def __init__(self):
        self.offset = 0.0
        self._lock = threading.Lock()

    def now(self):
        with self._lock:
            return time.time() + self.offset

    def resync(self):
        """Query NTP once in the background; fail silently (system time wins)."""
        def worker():
            try:
                import ntplib
            except Exception:
                return
            client = ntplib.NTPClient()
            for host in NTP_HOSTS:
                try:
                    response = client.request(host, version=3, timeout=3)
                    with self._lock:
                        self.offset = response.offset
                    return
                except Exception:
                    continue
        threading.Thread(target=worker, daemon=True).start()

# ----------------------------------------------------------------------- app

class NeonClock:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("NeonClock")
        self.root.overrideredirect(True)          # borderless, no taskbar entry
        self.root.attributes("-topmost", True)
        self.topmost = True
        self.root.config(bg=TRANSPARENT_KEY)
        try:
            # Windows-only: chroma-key transparency; transparent pixels are
            # click-through, so only the digits/glow catch the mouse.
            self.root.attributes("-transparentcolor", TRANSPARENT_KEY)
        except tk.TclError:
            pass
        self._hide_from_taskbar()

        self.ntp = NtpOffset()
        self.ntp.resync()

        # Timer state.
        self.timer_set = 0            # last configured duration, seconds
        self.timer_end = None         # monotonic deadline while running
        self.timer_left = 0           # remaining seconds (frozen while paused)
        self.timer_running = False
        self.entry_mode = False
        self.entry_digits = ""

        self.last_chimed_hour = None

        self._build_canvas()
        self._bind_events()
        self.root.geometry("+120+90")
        self._tick()

    # ------------------------------------------------------------- window

    def _hide_from_taskbar(self):
        """Belt-and-braces WS_EX_TOOLWINDOW so no taskbar button ever appears."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x80, 0x40000
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            pass

    def _pick_font(self, size):
        families = set(tkfont.families(self.root))
        for name in PREFERRED_FONTS:
            if name in families:
                return (name, size, "bold")
        return ("TkFixedFont", size, "bold")

    def _build_canvas(self):
        self.clock_font = self._pick_font(CLOCK_SIZE)
        self.timer_font = self._pick_font(TIMER_SIZE)

        clock_w = tkfont.Font(font=self.clock_font).measure("88:88:88")
        clock_h = tkfont.Font(font=self.clock_font).metrics("linespace")
        timer_w = tkfont.Font(font=self.timer_font).measure("88:88:88")
        timer_h = tkfont.Font(font=self.timer_font).metrics("linespace")
        arrow = timer_h // 2

        width = max(clock_w, timer_w + arrow + 18) + 2 * MARGIN
        height = clock_h + timer_h + 2 * MARGIN + 8
        self.canvas = tk.Canvas(
            self.root, width=width, height=height,
            bg=TRANSPARENT_KEY, highlightthickness=0, bd=0,
        )
        self.canvas.pack()

        cx = width // 2
        clock_y = MARGIN + clock_h // 2
        timer_y = MARGIN + clock_h + 8 + timer_h // 2

        # Soft glow = the same text stamped at small offsets in a dim color.
        offsets = ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1))
        self.clock_glow_ids = [
            self.canvas.create_text(cx + dx, clock_y + dy, text="", fill=CLOCK_GLOW,
                                    font=self.clock_font, tags=("drag",))
            for dx, dy in offsets
        ]
        self.clock_id = self.canvas.create_text(
            cx, clock_y, text="", fill=CLOCK_COLOR, font=self.clock_font,
            tags=("drag",))

        self.timer_glow_ids = [
            self.canvas.create_text(cx + dx, timer_y + dy, text="", fill=TIMER_GLOW,
                                    font=self.timer_font, tags=("drag", "timer"))
            for dx, dy in offsets
        ]
        self.timer_id = self.canvas.create_text(
            cx, timer_y, text="", fill=TIMER_COLOR, font=self.timer_font,
            tags=("drag", "timer"))

        # Yellow downward triangle to the right of the timer digits.
        ax = cx + timer_w // 2 + 14
        self.arrow_id = self.canvas.create_polygon(
            ax, timer_y - arrow // 2,
            ax + arrow, timer_y - arrow // 2,
            ax + arrow // 2, timer_y + arrow // 2,
            fill=ARROW_COLOR, outline="", tags=("arrow",))

    # ------------------------------------------------------------- events

    def _bind_events(self):
        self.canvas.tag_bind("drag", "<ButtonPress-1>", self._drag_start)
        self.canvas.tag_bind("drag", "<B1-Motion>", self._drag_move)
        self.canvas.tag_bind("timer", "<ButtonRelease-1>", self._timer_click)
        self.canvas.tag_bind("arrow", "<Button-1>", self._open_entry)
        self.canvas.tag_bind("drag", "<Button-3>", self._popup_menu)
        self.canvas.tag_bind("arrow", "<Button-3>", self._popup_menu)
        self.root.bind("<Key>", self._on_key)

    def _drag_start(self, event):
        self._drag_origin = (event.x_root, event.y_root)
        self._win_origin = (self.root.winfo_x(), self.root.winfo_y())
        self._dragged = False

    def _drag_move(self, event):
        dx = event.x_root - self._drag_origin[0]
        dy = event.y_root - self._drag_origin[1]
        if abs(dx) > 3 or abs(dy) > 3:
            self._dragged = True
        self.root.geometry(f"+{self._win_origin[0] + dx}+{self._win_origin[1] + dy}")

    def _timer_click(self, _event):
        """Click (not drag) on the timer digits toggles pause/resume."""
        if getattr(self, "_dragged", False) or self.entry_mode:
            return
        if self.timer_running:
            self.timer_left = max(0, round(self.timer_end - time.monotonic()))
            self.timer_running = False
        elif self.timer_left > 0:
            self.timer_end = time.monotonic() + self.timer_left
            self.timer_running = True

    # ------------------------------------------------------- timer entry

    def _open_entry(self, _event=None):
        self.timer_running = False
        self.entry_mode = True
        self.entry_digits = ""
        self.root.focus_force()

    def _close_entry(self, accept):
        if accept and self.entry_digits:
            digits = self.entry_digits.zfill(6)
            hh, mm, ss = int(digits[:2]), int(digits[2:4]), int(digits[4:6])
            total = hh * 3600 + mm * 60 + ss
            if total > 0:
                self.timer_set = total
                self.timer_left = total
                self.timer_end = time.monotonic() + total
                self.timer_running = True
        self.entry_mode = False
        self.entry_digits = ""

    def _on_key(self, event):
        if not self.entry_mode:
            return
        if event.keysym in ("Return", "KP_Enter"):
            self._close_entry(accept=True)
        elif event.keysym == "Escape":
            self._close_entry(accept=False)
        elif event.keysym == "BackSpace":
            self.entry_digits = self.entry_digits[:-1]
        elif event.char.isdigit() and len(self.entry_digits) < 6:
            self.entry_digits += event.char
        self._draw_timer()

    # ------------------------------------------------------ context menu

    def _popup_menu(self, event):
        menu = tk.Menu(
            self.root, tearoff=0, bd=0,
            bg="#101014", fg=CLOCK_COLOR,
            activebackground="#1e1e26", activeforeground="#a8ff9c",
        )
        menu.add_command(label="Resync NTP", command=self.ntp.resync)
        menu.add_command(
            label=f"Always on Top: {'ON' if self.topmost else 'OFF'}",
            command=self._toggle_topmost)
        menu.add_separator()
        menu.add_command(label="Exit", command=self.root.destroy)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _toggle_topmost(self):
        self.topmost = not self.topmost
        self.root.attributes("-topmost", self.topmost)

    # ------------------------------------------------------------ drawing

    @staticmethod
    def _fmt(seconds):
        seconds = max(0, int(seconds))
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

    def _draw_timer(self):
        if self.entry_mode:
            digits = self.entry_digits.zfill(6)
            text = f"{digits[:2]}:{digits[2:4]}:{digits[4:6]}_"
            color = ENTRY_COLOR
        else:
            if self.timer_running:
                remaining = self.timer_end - time.monotonic()
            else:
                remaining = self.timer_left
            text = self._fmt(remaining)
            color = TIMER_COLOR
        for item in self.timer_glow_ids:
            self.canvas.itemconfig(item, text=text)
        self.canvas.itemconfig(self.timer_id, text=text, fill=color)

    def _tick(self):
        # Clock (system time + soft NTP offset).
        now = datetime.datetime.fromtimestamp(self.ntp.now())
        text = now.strftime("%H:%M:%S")
        for item in self.clock_glow_ids:
            self.canvas.itemconfig(item, text=text)
        self.canvas.itemconfig(self.clock_id, text=text)

        # Hourly chime, once per hour, on the hour.
        if now.minute == 0 and now.second == 0 and self.last_chimed_hour != now.hour:
            self.last_chimed_hour = now.hour
            hourly_chime(now.hour)

        # Countdown.
        if self.timer_running and self.timer_end - time.monotonic() <= 0:
            self.timer_running = False
            self.timer_left = self.timer_set   # reset to the set duration, stopped
            timer_ping()
        self._draw_timer()

        self.root.after(100, self._tick)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    NeonClock().run()

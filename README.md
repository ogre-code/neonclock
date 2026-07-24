# NeonClock — Transparent Overlay Clock & Timer (Windows)

A single-file Python overlay: a borderless, fully transparent, always-on-top
neon-green digital clock with a red countdown timer underneath. Click-through
everywhere except on the digits themselves. No taskbar button, no window
chrome.

### Features

- **Clock** — `HH:MM:SS` in soft neon green (`#39FF14`), DS-Digital font if
  installed (monospace fallback), with a soft glow.
- **NTP soft correction** — queries `time.windows.com` / `pool.ntp.org` once
  on launch via `ntplib` and applies the offset to the displayed time; falls
  back silently to system time if offline. Never polls continuously.
- **Countdown timer** — red (`#FF3333`) digits below the clock. Click the
  yellow triangle (`#FFD700`) to type a duration (digits fill right-to-left
  as `HH:MM:SS`; **Enter** starts, **Esc** cancels). Click the timer digits
  to pause/resume. At zero it plays a soft double-ping (880 → 1100 Hz, 80 ms
  each) and resets to the set duration, stopped.
- **Hourly chimes** — synthesized sine tones (≤ 2 s, 5 ms fades, ~0.15
  amplitude): hours 3/6/9/12 get a harmonic 440 → 550 → 660 Hz sequence;
  all other hours get a diatonic 440 → 494 → 523 Hz sequence with a touch
  of minor-second tension.
- **Interaction** — drag the digits to move; right-click for a minimal dark
  menu: `Resync NTP`, `Always on Top: ON/OFF`, `Exit`.

All audio is generated programmatically with `numpy` + `sounddevice`
(automatic fallback to `winsound`, then silence) — no audio files.

### Run

```bat
pip install -r requirements.txt
python neonclock.py
```

Requires Python 3.10+ on Windows (`tkinter` ships with the standard
python.org installer).

### Package as a single .exe

```bat
pip install pyinstaller
pyinstaller --onefile --noconsole --name NeonClock neonclock.py
```

The executable lands in `dist\NeonClock.exe`.

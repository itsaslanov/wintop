# wintop

A btop-style live system monitor for Windows, in a green terminal theme.
See your CPU, every core, RAM, NVIDIA GPU, disks, network and your heaviest apps in one screen while you work.

[![wintop: live PC monitor in the terminal](screenshot.png)](screenshot.png)

## Features

- **CPU**: total load with a live graph, clock speed, and a bar for every core
- **Memory**: used / total RAM, free memory, swap
- **GPU** (NVIDIA): load, VRAM, temperature, fan, clock and power draw
- **Disk & network**: live read/write and download/upload speeds
- **Apps**: top 12 apps with all their processes grouped (e.g. every Chrome process counted as one "Chrome" row), sortable by CPU or memory
- **Storage**: how full each drive is
- Bars and graphs turn **green → yellow → red** as usage rises

## Requirements

- Windows 10 / 11
- Python 3.10+
- An NVIDIA GPU with drivers installed for the GPU cards (everything else works without one)

## Install

```
git clone https://github.com/itsaslanov/wintop.git
cd wintop
pip install -r requirements.txt
```

## Run

```
python pc_monitor.py
```

Or double-click **`PC Monitor.bat`** to open it full-screen in Windows Terminal.

For the best look, use Windows Terminal with the window maximized.

## Keys

| Key | Action |
|---|---|
| `c` | Sort apps by CPU |
| `m` | Sort apps by memory |
| `space` | Freeze / unfreeze the screen |
| `q` | Quit |

## How it works

- System stats come from [psutil](https://github.com/giampaolo/psutil).
- GPU stats come from `nvidia-smi`, which ships with the NVIDIA driver.
- The interface is drawn with [Rich](https://github.com/Textualize/rich) and refreshes every 1.5 seconds.

## License

MIT

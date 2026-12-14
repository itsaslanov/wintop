"""
PC Monitor - btop-style live health monitor for Windows (green theme).

Setup (once):   pip install rich psutil
Run:            python pc_monitor.py
Keys:           c = sort apps by CPU   m = sort apps by memory
                space = freeze         q = quit
"""
import os
import re
import subprocess
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta

import psutil
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

try:
    import msvcrt  # Windows keyboard input
except ImportError:
    msvcrt = None

HIST = 80
G1, G2, G3, MUTED = "bright_green", "green", "#1f6f3f", "grey50"
WARN, BAD = "yellow", "red"
SPARK = "▁▂▃▄▅▆▇█"
GB = 1024 ** 3
MB = 1024 ** 2

# Friendly names for common apps (process name -> label)
FRIENDLY = {
    "claude": "Claude", "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox",
    "code": "VS Code", "opencode": "OpenCode", "node": "Node.js", "python": "Python",
    "pythonw": "Python", "spotify": "Spotify", "steam": "Steam",
    "steamwebhelper": "Steam", "discord": "Discord", "explorer": "File Explorer",
    "windowsterminal": "Terminal", "powershell": "PowerShell", "pwsh": "PowerShell",
    "cmd": "Command Prompt", "ollama": "Ollama", "figma": "Figma",
    "figma_agent": "Figma", "slack": "Slack", "zoom": "Zoom", "msmpeng": "Defender",
    "dwm": "Desktop Window Mgr", "memory compression": "Memory Compression",
    "teams": "Teams", "ms-teams": "Teams", "nvidia overlay": "NVIDIA Overlay",
    "searchhost": "Windows Search", "medal": "Medal", "faceit": "FACEIT",
    "malwarebytes": "Malwarebytes", "mbamservice": "Malwarebytes",
}


def friendly(name):
    base = name.lower().removesuffix(".exe")
    return FRIENDLY.get(base, base[:1].upper() + base[1:])


def run_quiet(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=3,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def gpu_stats():
    q = ("utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,"
         "power.limit,fan.speed,clocks.gr,name")
    try:
        v = [x.strip() for x in run_quiet(
            ["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits"]
        ).splitlines()[0].split(",")]
        f = lambda x: float(x) if re.match(r"^[\d.]+$", x) else 0.0
        return dict(load=f(v[0]), used=f(v[1]), total=f(v[2]), temp=f(v[3]),
                    power=f(v[4]), limit=f(v[5]), fan=f(v[6]), clock=f(v[7]),
                    name=v[8].replace("NVIDIA GeForce ", ""))
    except Exception:
        return None


# ---------- state ----------
class State:
    def __init__(self):
        self.h = defaultdict(lambda: deque(maxlen=HIST))
        self.sort = "cpu"
        self.frozen = False
        self.gpu = None
        self.cores = []
        self.cpu = 0.0
        self.apps = []
        self.ncpu = psutil.cpu_count() or 1
        self.boot = datetime.fromtimestamp(psutil.boot_time())
        psutil.cpu_percent(percpu=True)
        io, net = psutil.disk_io_counters(), psutil.net_io_counters()
        self._io = (io.read_bytes, io.write_bytes) if io else (0, 0)
        self._net = (net.bytes_recv, net.bytes_sent)
        self._t = time.time()
        self._procs = {}
        self.disk_r = self.disk_w = self.down = self.up = 0.0
        self.peak_down = self.peak_up = 0.0

    def poll(self):
        t = time.time()
        dt = max(t - self._t, 1e-3)
        self._t = t

        self.cores = psutil.cpu_percent(percpu=True)
        self.cpu = sum(self.cores) / len(self.cores) if self.cores else 0
        self.freq = psutil.cpu_freq()
        self.ram = psutil.virtual_memory()
        self.swap = psutil.swap_memory()
        self.gpu = gpu_stats()

        io = psutil.disk_io_counters()
        if io:
            self.disk_r = (io.read_bytes - self._io[0]) / dt / MB
            self.disk_w = (io.write_bytes - self._io[1]) / dt / MB
            self._io = (io.read_bytes, io.write_bytes)
        net = psutil.net_io_counters()
        self.down = (net.bytes_recv - self._net[0]) / dt / MB
        self.up = (net.bytes_sent - self._net[1]) / dt / MB
        self._net = (net.bytes_recv, net.bytes_sent)
        self.peak_down, self.peak_up = max(self.peak_down, self.down), max(self.peak_up, self.up)

        self.drives = []
        for p in psutil.disk_partitions(all=False):
            if "cdrom" in p.opts or not p.fstype:
                continue
            try:
                self.drives.append((p.mountpoint, psutil.disk_usage(p.mountpoint)))
            except (PermissionError, OSError):
                pass

        self.apps = self._apps()

        g = self.gpu or {}
        for k, v in (("cpu", self.cpu), ("ram", self.ram.percent), ("gpu", g.get("load", 0)),
                     ("vram", pct(g.get("used", 0), g.get("total", 0))),
                     ("disk", self.disk_r + self.disk_w), ("down", self.down), ("up", self.up),
                     ("temp", g.get("temp", 0))):
            self.h[k].append(v)

    def _apps(self):
        groups = defaultdict(lambda: [0.0, 0, 0])  # cpu, mem, count
        seen = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                name = p.info["name"] or ""
                if not name or name.lower() in ("system idle process", "idle"):
                    continue
                proc = self._procs.get(p.pid) or p
                seen[p.pid] = proc
                cpu = proc.cpu_percent(None) / self.ncpu
                mem = p.info["memory_info"].rss if p.info["memory_info"] else 0
                g = groups[friendly(name)]
                g[0] += cpu
                g[1] += mem
                g[2] += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self._procs = seen
        rows = [(n, c, m, k) for n, (c, m, k) in groups.items()]
        rows.sort(key=lambda r: r[1] if self.sort == "cpu" else r[2], reverse=True)
        return rows


def pct(a, b):
    return 100 * a / b if b else 0


# ---------- drawing ----------
def color_for(p):
    return G1 if p < 70 else WARN if p < 90 else BAD


def spark(values, width, top=100.0):
    vals = list(values)[-width:]
    top = max(top, max(vals, default=0), 1e-9)
    t = Text(" " * (width - len(vals)))
    for v in vals:
        t.append(SPARK[min(7, int(v / top * 7.999))], style=color_for(v / top * 100) if top == 100 else G1)
    return t


def bar(p, width, style=None):
    p = max(0, min(100, p))
    n = round(width * p / 100)
    t = Text("█" * n, style=style or color_for(p))
    t.append("█" * (width - n), style=G3)
    return t


def card(title, value, sub, graph, w, extra=None):
    parts = [Text(value, style=f"bold {G1}", no_wrap=True, overflow="ellipsis"),
             Text(sub, style=MUTED, no_wrap=True, overflow="ellipsis")]
    if extra is not None:
        parts.append(extra)
    parts.append(graph)
    return Panel(Group(*parts), title=f"[{G2}]{title}[/]", title_align="left",
                 border_style=G3, padding=(0, 1))


def rate(v):
    return f"{v * 1024:.0f} KB/s" if v < 1 else f"{v:.1f} MB/s"


def render(st, width):
    width = max(width, 90)
    cw = (width - 4) // 4
    gw = cw - 5
    g = st.gpu or {}

    # header
    up = datetime.now() - st.boot
    head = Text()
    head.append(" PC MONITOR ", style=f"bold black on {G1}")
    head.append(f"  {os.environ.get('COMPUTERNAME', 'PC')}", style=f"bold {G1}")
    head.append(f"   up {str(timedelta(seconds=int(up.total_seconds())))}", style=G2)
    head.append(f"   {len(st._procs)} processes", style=G2)
    head.append("   [FROZEN]" if st.frozen else "   [LIVE]", style=WARN if st.frozen else G1)

    # row 1
    freq = f"{st.freq.current / 1000:.2f} GHz · " if st.freq else ""
    vram_p = pct(g.get("used", 0), g.get("total", 0))
    r1 = Table.grid(expand=True)
    for _ in range(4):
        r1.add_column(ratio=1)
    r1.add_row(
        card("CPU", f"{st.cpu:.0f} %", f"{freq}{psutil.cpu_count(False)} cores · {st.ncpu} threads",
             spark(st.h["cpu"], gw), cw),
        card("Memory", f"{st.ram.used / GB:.1f} / {st.ram.total / GB:.0f} GB",
             f"{st.ram.percent:.0f} % used · {st.ram.available / GB:.1f} GB free",
             spark(st.h["ram"], gw), cw),
        card("GPU", f"{g.get('load', 0):.0f} %" if g else "n/a",
             f"{g.get('name', 'no NVIDIA GPU')}", spark(st.h["gpu"], gw), cw),
        card("VRAM", f"{g.get('used', 0) / 1024:.1f} / {g.get('total', 0) / 1024:.0f} GB" if g else "n/a",
             f"{vram_p:.0f} % used", bar(vram_p, gw), cw),
    )
    # row 2
    r2 = Table.grid(expand=True)
    for _ in range(4):
        r2.add_column(ratio=1)
    r2.add_row(
        card("Disk I/O", f"read {rate(st.disk_r)}", f"write {rate(st.disk_w)}",
             spark(st.h["disk"], gw, 1.0), cw),
        card("Network", f"↓ {rate(st.down)}", f"↑ {rate(st.up)}  · peak ↓ {rate(st.peak_down)}",
             spark(st.h["down"], gw, 0.1), cw),
        card("GPU temp", f"{g.get('temp', 0):.0f} °C" if g else "n/a",
             f"fan {g.get('fan', 0):.0f} % · {g.get('clock', 0):.0f} MHz",
             bar(min(100, g.get("temp", 0)), gw, style=color_for(g.get("temp", 0) + 5)), cw),
        card("GPU power", f"{g.get('power', 0):.0f} W" if g else "n/a",
             f"of {g.get('limit', 0):.0f} W limit",
             bar(pct(g.get("power", 0), g.get("limit", 0)), gw), cw),
    )

    # cores
    per_row = 2 if width < 120 else 3
    core_w = (width - 8) // per_row - 2 - 15
    cores = Table.grid(padding=(0, 2))
    for _ in range(per_row):
        cores.add_column()
    cells = []
    for i, c in enumerate(st.cores):
        t = Text(f"core {i + 1:>2} ", style=G2)
        t.append(bar(c, max(8, core_w)))
        t.append(f" {c:>3.0f}%", style=G1)
        cells.append(t)
    for i in range(0, len(cells), per_row):
        cores.add_row(*(cells[i:i + per_row] + [Text("")] * (per_row - len(cells[i:i + per_row]))))
    cores_panel = Panel(cores, title=f"[{G2}]CPU cores[/]", title_align="left",
                        border_style=G3, padding=(0, 1))

    # apps
    left_w = (width - 4) * 3 // 5
    apps = Table(box=None, header_style=f"bold {G1}", pad_edge=False, expand=True)
    bw = max(6, left_w // 6)
    apps.add_column("APP", style=G1, no_wrap=True, overflow="ellipsis", ratio=1)
    apps.add_column("CPU" + (" ▼" if st.sort == "cpu" else ""), justify="right", min_width=8, no_wrap=True)
    apps.add_column("", no_wrap=True, width=bw)
    apps.add_column("MEMORY" + (" ▼" if st.sort == "mem" else ""), justify="right", min_width=9, no_wrap=True)
    apps.add_column("PROCS", justify="right", style=MUTED, min_width=5, no_wrap=True)
    mem_total = st.ram.total
    for name, cpu, mem, n in st.apps[:12]:
        apps.add_row(name, Text(f"{cpu:4.1f} %", style=color_for(cpu)),
                     bar(pct(mem, mem_total) * 4, bw),
                     f"{mem / GB:.2f} GB" if mem >= GB else f"{mem / MB:.0f} MB", str(n))
    apps_panel = Panel(apps, title=f"[{G2}]Apps[/]  [{MUTED}]c cpu · m memory[/]",
                       title_align="left", border_style=G3, width=left_w, padding=(0, 1))

    # drives + swap
    right_inner = (width - 4) - left_w - 4
    dw = max(6, right_inner - 8 - 12 - 2)
    drv = Table.grid(padding=(0, 1))
    drv.add_column(style=G1, width=8, no_wrap=True, overflow="ellipsis")
    drv.add_column(no_wrap=True, width=dw)
    drv.add_column(style=G2, justify="right", width=12, no_wrap=True)
    for mount, u in st.drives:
        drv.add_row(mount.rstrip("\\"), bar(u.percent, dw),
                    f"{u.used / GB:.0f}/{u.total / GB:.0f} GB")
    drv.add_row("Swap", bar(st.swap.percent, dw), f"{st.swap.used / GB:.1f} GB")
    drv.add_row("RAM", bar(st.ram.percent, dw), f"{st.ram.percent:.0f} %")
    if g:
        drv.add_row("VRAM", bar(vram_p, dw), f"{vram_p:.0f} %")
    drv_panel = Panel(drv, title=f"[{G2}]Storage & memory[/]", title_align="left",
                      border_style=G3, padding=(0, 1))

    bottom = Table.grid()
    bottom.add_row(apps_panel, drv_panel)

    keys = Text(" c sort by CPU   m sort by memory   space freeze   q quit", style=MUTED)
    return Panel(Group(head, Text(""), r1, r2, cores_panel, bottom, keys),
                 border_style=G2, padding=(0, 1),
                 title=f"[bold {G1}]PC Monitor[/] [{MUTED}]{datetime.now():%H:%M:%S}[/]")


def main():
    console = Console()
    st = State()
    time.sleep(0.5)
    st.poll()
    with Live(render(st, console.width), console=console, screen=True,
              refresh_per_second=4) as live:
        last = time.time()
        while True:
            if msvcrt and msvcrt.kbhit():
                k = msvcrt.getwch().lower()
                if k == "q":
                    break
                if k == " ":
                    st.frozen = not st.frozen
                if k in ("c", "m"):
                    st.sort = "cpu" if k == "c" else "mem"
                    st.apps.sort(key=lambda r: r[1] if st.sort == "cpu" else r[2], reverse=True)
            if not st.frozen and time.time() - last >= 1.5:
                st.poll()
                last = time.time()
            live.update(render(st, console.width))
            time.sleep(0.1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

"""Phase 4 - system interaction. Every function returns plain text.

Safety model: nothing here runs arbitrary input.
  * scripts   - only .py files that already sit in ./scripts
  * PowerShell- only the fixed, named commands in PS_COMMANDS below
  * network   - ping / DNS / local info; hostnames are validated
  * security  - read-only local checks; port scan is limited to 127.0.0.1
"""
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import psutil


ROOT = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(ROOT, "scripts")
MAX_OUT = 4000
NOWINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,252}$")


def _clip(text: str) -> str:
    text = text.strip("\r\n ")
    if len(text) > MAX_OUT:
        text = text[:MAX_OUT] + f"\n… (+{len(text) - MAX_OUT} more characters)"
    return text or "(no output)"


def _run(args: list, timeout: int, cwd: str | None = None) -> str:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                           creationflags=NOWINDOW, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return f"[timed out after {timeout}s]"
    except FileNotFoundError:
        return f"[not found: {args[0]}]"
    out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr.strip() else "")
    if p.returncode != 0:
        out += f"\n[exit code {p.returncode}]"
    return _clip(out)


# --------------------------------------------------------------------------
# system monitor
# --------------------------------------------------------------------------
_gpu_name = None


def gpu_name() -> str:
    global _gpu_name
    if _gpu_name is None:
        out = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_VideoController | Select -First 1 -Expand Name)"], 10)
        _gpu_name = out if not out.startswith("[") else "GPU"
    return _gpu_name


def gpu_usage():
    """Returns percent (0-100) or None if it can't be read."""
    if shutil.which("nvidia-smi"):
        out = _run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], 5)
        try:
            return float(out.splitlines()[0])
        except (ValueError, IndexError):
            pass
    out = _run(["powershell", "-NoProfile", "-Command",
                "$s = (Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -ErrorAction Stop).CounterSamples; "
                "($s | Group-Object { ($_.InstanceName -split 'engtype_')[1] } | ForEach-Object "
                "{ ($_.Group | Measure-Object CookedValue -Sum).Sum } | Measure-Object -Maximum).Maximum"], 10)
    try:
        return min(100.0, float(out.strip()))
    except ValueError:
        return None


def snapshot() -> dict:
    """Cheap, non-blocking numbers for the live panel (GPU is added separately)."""
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(os.path.abspath(os.sep))
    return {"cpu": psutil.cpu_percent(interval=None), "ram": vm.percent,
            "ram_used": vm.used / 2**30, "ram_total": vm.total / 2**30,
            "disk": disk.percent}


def system_report() -> str:
    s = snapshot()
    g = gpu_usage()
    boot = time.time() - psutil.boot_time()
    d, h = int(boot // 86400), int(boot % 86400 // 3600)
    procs = sorted(psutil.process_iter(["name", "memory_percent"]),
                   key=lambda p: p.info["memory_percent"] or 0, reverse=True)[:5]
    lines = [
        f"CPU   {s['cpu']:5.1f}%   ({psutil.cpu_count(logical=False)} cores / {psutil.cpu_count()} threads)",
        f"RAM   {s['ram']:5.1f}%   {s['ram_used']:.1f} / {s['ram_total']:.1f} GB",
        f"GPU   {'n/a' if g is None else f'{g:5.1f}%'}   {gpu_name()}",
        f"DISK  {s['disk']:5.1f}%   system drive",
        f"UP    {d}d {h}h",
        "", "Top memory users:",
    ]
    lines += [f"  {p.info['name'][:28]:<28} {p.info['memory_percent'] or 0:5.1f}%" for p in procs]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# approved Python scripts
# --------------------------------------------------------------------------
def list_scripts() -> list:
    if not os.path.isdir(SCRIPTS_DIR):
        return []
    return sorted(f[:-3] for f in os.listdir(SCRIPTS_DIR)
                  if f.endswith(".py") and not f.startswith("_"))


def run_script(name: str) -> str:
    names = list_scripts()
    if not name:
        if not names:
            return f"No scripts yet. Drop .py files into:\n  {SCRIPTS_DIR}"
        return "Approved scripts (run with /script <name>):\n" + "\n".join(f"  {n}" for n in names)
    name = name.removesuffix(".py")
    if name not in names:                       # allowlist: must be a file in ./scripts
        return f"'{name}' is not an approved script. Try /script to list them."
    return _run([sys.executable, "-I", os.path.join(SCRIPTS_DIR, name + ".py")], 30, cwd=SCRIPTS_DIR)


# --------------------------------------------------------------------------
# PowerShell - fixed, named commands only
# --------------------------------------------------------------------------
PS_COMMANDS = {
    "uptime":   ("Time since last boot",
                 "$b=(Get-CimInstance Win32_OperatingSystem).LastBootUpTime; "
                 "$t=(Get-Date)-$b; '{0}d {1}h {2}m' -f $t.Days,$t.Hours,$t.Minutes"),
    "top":      ("Top 10 processes by CPU time",
                 "Get-Process | Sort CPU -Desc | Select -First 10 Name,Id,"
                 "@{n='CPU_s';e={[int]$_.CPU}},@{n='MB';e={[int]($_.WS/1MB)}} | Format-Table -Auto"),
    "disks":    ("Drive usage",
                 "Get-PSDrive -PSProvider FileSystem | Where Used | Select Name,"
                 "@{n='UsedGB';e={[int]($_.Used/1GB)}},@{n='FreeGB';e={[int]($_.Free/1GB)}} | Format-Table -Auto"),
    "services": ("Running services (first 20)",
                 "Get-Service | Where Status -eq Running | Select -First 20 Name,DisplayName | Format-Table -Auto"),
    "updates":  ("Recently installed Windows updates",
                 "Get-HotFix | Sort InstalledOn -Desc | Select -First 8 HotFixID,InstalledOn | Format-Table -Auto"),
    "ip":       ("Network adapters and IPv4 addresses",
                 "Get-NetIPConfiguration | Select InterfaceAlias,@{n='IPv4';e={$_.IPv4Address.IPAddress}},"
                 "@{n='Gateway';e={$_.IPv4DefaultGateway.NextHop}} | Format-Table -Auto"),
    "battery":  ("Battery status", "Get-CimInstance Win32_Battery | Select EstimatedChargeRemaining,BatteryStatus | Format-List"),
}


def run_ps(name: str) -> str:
    if not name or name not in PS_COMMANDS:
        lines = [f"  {k:<9} {v[0]}" for k, v in PS_COMMANDS.items()]
        head = f"Unknown PowerShell command '{name}'.\n" if name else ""
        return head + "Approved PowerShell commands (run with /ps <name>):\n" + "\n".join(lines)
    return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_COMMANDS[name][1]], 20)


# --------------------------------------------------------------------------
# network diagnostics
# --------------------------------------------------------------------------
def _valid_host(host: str) -> bool:
    return bool(HOST_RE.match(host))


def net(sub: str, arg: str) -> str:
    if sub == "ping":
        if not _valid_host(arg):
            return "Usage: /net ping <host>   e.g. /net ping 1.1.1.1"
        return _run(["ping", "-n", "4", arg], 20)
    if sub == "dns":
        if not _valid_host(arg):
            return "Usage: /net dns <host>"
        try:
            ips = sorted({r[4][0] for r in socket.getaddrinfo(arg, None)})
        except socket.gaierror as e:
            return f"Lookup failed: {e}"
        return f"{arg} resolves to:\n" + "\n".join(f"  {ip}" for ip in ips)
    if sub == "route":
        if not _valid_host(arg):
            return "Usage: /net route <host>"
        return _run(["tracert", "-d", "-h", "12", "-w", "800", arg], 45)
    if sub in ("", "status"):
        lines = ["Interfaces:"]
        stats = psutil.net_if_stats()
        for nic, addrs in psutil.net_if_addrs().items():
            if not stats.get(nic) or not stats[nic].isup:
                continue
            v4 = [a.address for a in addrs if a.family == socket.AF_INET]
            if v4 and not v4[0].startswith("169.254"):
                lines.append(f"  {nic[:24]:<24} {v4[0]}")
        t = time.perf_counter()
        try:
            socket.create_connection(("1.1.1.1", 443), timeout=3).close()
            lines.append(f"\nInternet: reachable ({(time.perf_counter() - t) * 1000:.0f} ms to 1.1.1.1)")
        except OSError:
            lines.append("\nInternet: NOT reachable")
        try:
            socket.getaddrinfo("example.com", None)
            lines.append("DNS:      working")
        except socket.gaierror:
            lines.append("DNS:      failing")
        io = psutil.net_io_counters()
        lines.append(f"Traffic:  {io.bytes_recv / 2**20:,.0f} MB down / {io.bytes_sent / 2**20:,.0f} MB up since boot")
        return "\n".join(lines)
    return "Usage: /net [status] | ping <host> | dns <host> | route <host>"


# --------------------------------------------------------------------------
# local cybersecurity utilities (read-only, defensive)
# --------------------------------------------------------------------------
def _listening() -> str:
    rows = {}
    try:
        conns = psutil.net_connections(kind="inet")
    except psutil.AccessDenied:
        return "Access denied. Run the terminal as Administrator to list ports."
    for c in conns:
        if c.status == psutil.CONN_LISTEN and c.laddr:
            try:
                name = psutil.Process(c.pid).name() if c.pid else "?"
            except psutil.Error:
                name = "?"
            rows[(c.laddr.port, c.laddr.ip)] = name
    lines = [f"  {port:<6} {ip:<16} {name}" for (port, ip), name in sorted(rows.items())[:40]]
    exposed = sum(1 for (_, ip) in rows if ip in ("0.0.0.0", "::"))
    return (f"Listening ports ({len(rows)}; {exposed} reachable from the network):\n"
            "  PORT   ADDRESS          PROCESS\n" + "\n".join(lines))


def _scan_localhost() -> str:
    ports = list(range(1, 1025)) + [1433, 3000, 3306, 3389, 5000, 5432, 5900, 8000, 8080, 11434]

    def probe(p):
        with socket.socket() as s:
            s.settimeout(0.25)
            return p if s.connect_ex(("127.0.0.1", p)) == 0 else None
    with ThreadPoolExecutor(64) as ex:
        found = [p for p in ex.map(probe, ports) if p]
    return "Open ports on 127.0.0.1 (this machine only):\n" + (
        "\n".join(f"  {p}" for p in found) if found else "  none")


def _sha256(path: str) -> str:
    path = path.strip().strip('"')
    if not path:
        return "Usage: /sec hash <file path>"
    if not os.path.isfile(path):
        return f"File not found: {path}"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return f"SHA-256  {h.hexdigest()}\nFile     {os.path.abspath(path)}  ({os.path.getsize(path):,} bytes)"


SEC_PS = {
    "defender": ("Windows Defender status",
                 "Get-MpComputerStatus | Select AntivirusEnabled,RealTimeProtectionEnabled,"
                 "AntivirusSignatureLastUpdated,QuickScanEndTime | Format-List"),
    "firewall": ("Firewall profiles",
                 "Get-NetFirewallProfile | Select Name,Enabled,DefaultInboundAction | Format-Table -Auto"),
    "startup":  ("Programs that run at startup",
                 "Get-CimInstance Win32_StartupCommand | Select Name,Location | Format-Table -Auto -Wrap"),
}

SEC_HELP = ("Local security tools (read-only):\n"
            "  ports            listening ports and the process behind each\n"
            "  scan             probe common ports on 127.0.0.1 only\n"
            "  hash <file>      SHA-256 of a file\n"
            "  defender         Windows Defender status\n"
            "  firewall         firewall profiles\n"
            "  startup          programs that start with Windows")


def sec(sub: str, arg: str) -> str:
    if sub == "ports":
        return _listening()
    if sub == "scan":
        return _scan_localhost()
    if sub == "hash":
        return _sha256(arg)
    if sub in SEC_PS:
        return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SEC_PS[sub][1]], 20)
    return SEC_HELP

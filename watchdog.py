"""Proactive watchdog: notices trouble on this PC and reports it in character. Read-only.

check() returns a list of (key, detail) alerts. Each kind of alert has a cooldown so you are
never nagged. Checks: sustained high CPU, high RAM, low disk space, low battery, new ports opened
to the network, and Windows Defender / firewall being switched off while the app is running.
"""
import json
import os
import time

import psutil

import config
import tools


class Watchdog:
    def __init__(self):
        self.cpu_hist: list = []
        self.baseline_ports = None
        self.ports_ok = True
        self.last_alert: dict = {}
        self.sec_state: dict = {}
        self.last_sec = 0.0
        self.last_run = 0.0
        self.last_summary = "not run yet"

    # ---- helpers ----
    def _cooldown(self, key: str) -> bool:
        """True when this alert may fire now (and arms the cooldown)."""
        now = time.time()
        if now - self.last_alert.get(key, 0) < config.WATCHDOG_COOLDOWN:
            return False
        self.last_alert[key] = now
        return True

    @staticmethod
    def _top(by: str) -> str:
        try:
            if by == "cpu":
                procs = list(psutil.process_iter(["name"]))
                for p in procs:
                    try:
                        p.cpu_percent(None)
                    except psutil.Error:
                        pass
                time.sleep(0.6)
                best = max(procs, key=lambda p: _safe(p.cpu_percent, None))
            else:
                best = max(psutil.process_iter(["name", "memory_percent"]),
                           key=lambda p: p.info.get("memory_percent") or 0)
            return best.info.get("name") or "an unknown process"
        except Exception:
            return "an unknown process"

    def _listening_exposed(self):
        try:
            conns = psutil.net_connections(kind="inet")
        except (psutil.AccessDenied, PermissionError):
            self.ports_ok = False
            return None
        found = {}
        for c in conns:
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.ip in ("0.0.0.0", "::"):
                try:
                    name = psutil.Process(c.pid).name() if c.pid else "unknown"
                except psutil.Error:
                    name = "unknown"
                found[c.laddr.port] = name
        return found

    # ---- the checks ----
    def check(self) -> list:
        alerts = []
        self.last_run = time.time()

        cpu = psutil.cpu_percent(interval=None)
        self.cpu_hist = (self.cpu_hist + [cpu])[-config.WATCHDOG_CPU_SAMPLES:]
        if len(self.cpu_hist) == config.WATCHDOG_CPU_SAMPLES and min(self.cpu_hist) >= config.WATCHDOG_CPU \
                and self._cooldown("cpu"):
            alerts.append(("cpu", f"Your processor has been pinned near {cpu:.0f} percent for a while. "
                                  f"The main culprit appears to be {self._top('cpu')}."))

        ram = psutil.virtual_memory().percent
        if ram >= config.WATCHDOG_RAM and self._cooldown("ram"):
            alerts.append(("ram", f"Memory is {ram:.0f} percent full. The biggest user is {self._top('ram')}."))

        free = 0.0
        try:
            free = psutil.disk_usage(os.path.abspath(os.sep)).free / 2 ** 30
            if free < config.WATCHDOG_DISK_FREE_GB and self._cooldown("disk"):
                alerts.append(("disk", f"Your system drive has only {free:.0f} gigabytes free."))
        except OSError:
            pass

        bat = getattr(psutil, "sensors_battery", lambda: None)()
        if bat and not bat.power_plugged and bat.percent <= 15 and self._cooldown("battery"):
            alerts.append(("battery", f"The battery is down to {bat.percent:.0f} percent and not charging."))

        if self.ports_ok:
            found = self._listening_exposed()
            if found is not None:
                if self.baseline_ports is None:
                    self.baseline_ports = set(found)                      # first look = what is normal
                else:
                    new = {p: n for p, n in found.items() if p not in self.baseline_ports}
                    self.baseline_ports |= set(new)
                    if new:
                        p, n = sorted(new.items())[0]
                        extra = f" and {len(new) - 1} more" if len(new) > 1 else ""
                        alerts.append(("port", f"{n} just opened port {p}{extra} to your network."))

        if time.time() - self.last_sec >= config.WATCHDOG_SECURITY_EVERY:
            self.last_sec = time.time()
            alerts += self._security()

        self.last_summary = (f"CPU {cpu:.0f}%  RAM {ram:.0f}%  disk free {free:.0f} GB  "
                             f"exposed ports {len(self.baseline_ports or [])}")
        return alerts

    def _security(self) -> list:
        out = []
        cmd = ("$d = Get-MpComputerStatus -ErrorAction SilentlyContinue; "
               "$f = Get-NetFirewallProfile | Select Name,Enabled; "
               "[pscustomobject]@{rtp = $d.RealTimeProtectionEnabled; fw = @($f | % { [bool]$_.Enabled })} "
               "| ConvertTo-Json -Compress")
        raw = tools._run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], 25)
        try:
            data = json.loads(raw)
        except ValueError:
            return out
        rtp, fw = data.get("rtp"), data.get("fw") or []
        fw_on = all(fw) if fw else None
        for key, now_on, text in (("defender", rtp, "Windows Defender real-time protection has been switched off."),
                                  ("firewall", fw_on, "One of your Windows firewall profiles has been switched off.")):
            if now_on is None:
                continue
            was_on = self.sec_state.get(key)
            self.sec_state[key] = bool(now_on)
            if was_on and not now_on and self._cooldown(key):      # only on a change while we are watching
                out.append((key, text))
        return out

    def report(self) -> str:
        state = "on" if config.WATCHDOG else "off"
        return (f"Watchdog is {state}. Checks every {config.WATCHDOG_INTERVAL}s. Last look: {self.last_summary}\n"
                f"  Alerts when: CPU >= {config.WATCHDOG_CPU}% for {config.WATCHDOG_CPU_SAMPLES} checks, "
                f"RAM >= {config.WATCHDOG_RAM}%, disk free < {config.WATCHDOG_DISK_FREE_GB} GB, battery <= 15%,\n"
                f"  a new port opens to the network, or Defender / the firewall is switched off.")


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return 0

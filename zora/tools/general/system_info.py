"""
Zora System Info Tool
=====================
Reports CPU, memory, disk, uptime, and process stats via psutil.
No external API — fully local.
"""

import logging
import platform
import time

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)


class SystemInfoTool(BaseTool):
    name        = "system_info"
    description = (
        "Get current system stats: CPU usage, memory, disk space, "
        "uptime, OS info, and top processes."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "section": {
                "type": "string",
                "enum": ["all", "cpu", "memory", "disk", "processes", "os"],
                "default": "all",
                "description": "Which section to show (default: all)",
            },
        },
        "required": [],
    }

    async def run(self, section: str = "all") -> str:
        try:
            import psutil
        except ImportError:
            return "[system_info] psutil not installed. Run: pip install psutil"

        parts = []

        if section in ("all", "os"):
            parts.append(_os_info())

        if section in ("all", "cpu"):
            parts.append(_cpu_info(psutil))

        if section in ("all", "memory"):
            parts.append(_mem_info(psutil))

        if section in ("all", "disk"):
            parts.append(_disk_info(psutil))

        if section in ("all", "processes"):
            parts.append(_proc_info(psutil))

        return "\n\n".join(parts)


def _os_info() -> str:
    uname = platform.uname()
    boot  = time.time() - __import__("psutil").boot_time()
    days  = int(boot // 86400)
    hrs   = int((boot % 86400) // 3600)
    mins  = int((boot % 3600) // 60)
    uptime = f"{days}d {hrs}h {mins}m" if days else f"{hrs}h {mins}m"
    return (
        f"[OS]\n"
        f"  System   : {uname.system} {uname.release}\n"
        f"  Node     : {uname.node}\n"
        f"  Machine  : {uname.machine}\n"
        f"  Uptime   : {uptime}"
    )


def _cpu_info(psutil) -> str:
    cpu_pct  = psutil.cpu_percent(interval=0.5)
    cpu_cnt  = psutil.cpu_count(logical=True)
    phys_cnt = psutil.cpu_count(logical=False)
    try:
        freq = psutil.cpu_freq()
        freq_str = f"{freq.current:.0f} MHz" if freq else "N/A"
    except Exception:
        freq_str = "N/A"
    return (
        f"[CPU]\n"
        f"  Usage    : {cpu_pct:.1f}%\n"
        f"  Cores    : {phys_cnt} physical, {cpu_cnt} logical\n"
        f"  Freq     : {freq_str}"
    )


def _mem_info(psutil) -> str:
    vm  = psutil.virtual_memory()
    swp = psutil.swap_memory()
    return (
        f"[Memory]\n"
        f"  Total    : {_fmt_bytes(vm.total)}\n"
        f"  Used     : {_fmt_bytes(vm.used)}  ({vm.percent:.1f}%)\n"
        f"  Available: {_fmt_bytes(vm.available)}\n"
        f"  Swap     : {_fmt_bytes(swp.used)} / {_fmt_bytes(swp.total)}"
    )


def _disk_info(psutil) -> str:
    lines = ["[Disk]"]
    try:
        partitions = psutil.disk_partitions(all=False)
        for p in partitions[:6]:
            try:
                usage = psutil.disk_usage(p.mountpoint)
                lines.append(
                    f"  {p.mountpoint:<18} "
                    f"{_fmt_bytes(usage.used)} / {_fmt_bytes(usage.total)} "
                    f"({usage.percent:.1f}%)"
                )
            except PermissionError:
                pass
    except Exception as exc:
        lines.append(f"  (error: {exc})")
    return "\n".join(lines)


def _proc_info(psutil) -> str:
    lines = ["[Top Processes by CPU]"]
    try:
        procs = sorted(
            psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]),
            key=lambda p: p.info.get("cpu_percent") or 0,
            reverse=True,
        )[:8]
        for p in procs:
            cpu = p.info.get("cpu_percent") or 0
            mem = p.info.get("memory_percent") or 0
            pid = p.info.get("pid", "?")
            name = (p.info.get("name") or "?")[:20]
            lines.append(f"  {pid:>6}  {name:<20}  CPU {cpu:5.1f}%  MEM {mem:4.1f}%")
    except Exception as exc:
        lines.append(f"  (error: {exc})")
    return "\n".join(lines)


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"

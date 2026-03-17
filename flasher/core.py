"""
Core flashing logic using dd command.
"""

import subprocess
import threading
import os
import re
import shutil
from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass
class DriveInfo:
    device: str          # e.g. /dev/sdb
    model: str
    size: str
    size_bytes: int
    removable: bool
    vendor: str = ""

    @property
    def label(self) -> str:
        parts = []
        if self.vendor:
            parts.append(self.vendor)
        if self.model:
            parts.append(self.model)
        name = " ".join(parts) if parts else self.device
        return f"{name} — {self.size} ({self.device})"


def list_drives() -> list[DriveInfo]:
    """Return removable block devices (USB drives, etc.)."""
    drives: list[DriveInfo] = []
    try:
        result = subprocess.run(
            [
                "lsblk", "-d", "-o",
                "NAME,MODEL,SIZE,RM,VENDOR,TYPE",
                "--bytes", "--json"
            ],
            capture_output=True, text=True, check=True
        )
        import json
        data = json.loads(result.stdout)
        for dev in data.get("blockdevices", []):
            if dev.get("type") != "disk":
                continue
            removable = str(dev.get("rm", "0")) in ("1", "true", "True")
            device = f"/dev/{dev['name']}"
            model = (dev.get("model") or "").strip()
            vendor = (dev.get("vendor") or "").strip()
            raw_size = dev.get("size", "0")
            try:
                size_bytes = int(raw_size)
            except (ValueError, TypeError):
                size_bytes = 0
            size_human = _bytes_to_human(size_bytes)
            drives.append(DriveInfo(
                device=device,
                model=model,
                size=size_human,
                size_bytes=size_bytes,
                removable=removable,
                vendor=vendor,
            ))
    except Exception as e:
        print(f"[list_drives] error: {e}")
    # Show removable first, then others
    drives.sort(key=lambda d: (not d.removable, d.device))
    return drives


def _bytes_to_human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


class FlashOperation:
    """Manages a single dd flash operation in a background thread."""

    def __init__(
        self,
        iso_path: str,
        device: str,
        block_size: str = "4M",
        on_progress: Optional[Callable[[int, int, float], None]] = None,
        on_done: Optional[Callable[[bool, str], None]] = None,
    ):
        self.iso_path = iso_path
        self.device = device
        self.block_size = block_size
        self.on_progress = on_progress   # (bytes_written, total_bytes, speed_bps)
        self.on_done = on_done           # (success, message)

        self._thread: Optional[threading.Thread] = None
        self._process: Optional[subprocess.Popen] = None
        self._cancelled = False
        self.total_bytes = os.path.getsize(iso_path)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancelled = True
        if self._process and self._process.poll() is None:
            self._process.kill()

    # ------------------------------------------------------------------
    def _run(self) -> None:
        if not shutil.which("dd"):
            self._finish(False, "dd not found on this system.")
            return

        # Unmount any mounted partitions of the target device
        self._unmount(self.device)

        cmd = [
            "sudo", "dd",
            f"if={self.iso_path}",
            f"of={self.device}",
            f"bs={self.block_size}",
            "conv=fsync",
            "status=progress",
        ]

        try:
            self._process = subprocess.Popen(
                cmd,
                stderr=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except FileNotFoundError:
            self._finish(False, "sudo or dd not found.")
            return

        bytes_written = 0
        # dd writes progress to stderr with \r
        buf = ""
        while True:
            char = self._process.stderr.read(1)
            if not char:
                break
            if char in ("\r", "\n"):
                self._parse_progress(buf.strip(), bytes_written)
                # update bytes_written from last parse
                m = re.search(r"(\d+)\s+bytes", buf)
                if m:
                    bytes_written = int(m.group(1))
                buf = ""
            else:
                buf += char

        self._process.wait()
        rc = self._process.returncode

        if self._cancelled:
            self._finish(False, "Operation cancelled by user.")
            return

        if rc == 0:
            # sync
            subprocess.run(["sync"], check=False)
            self._finish(True, "Flash completed successfully!")
        else:
            stderr_tail = buf.strip()
            self._finish(False, f"dd exited with code {rc}. {stderr_tail}")

    def _parse_progress(self, line: str, prev_bytes: int) -> None:
        if not line or not self.on_progress:
            return
        # dd progress line: "524288000 bytes (524 MB, 500 MiB) copied, 12 s, 43.7 MB/s"
        m_bytes = re.search(r"^(\d+)\s+bytes", line)
        m_speed = re.search(r"([\d.]+)\s*([KMGT]?)B/s", line)
        if not m_bytes:
            return
        written = int(m_bytes.group(1))
        speed = 0.0
        if m_speed:
            val = float(m_speed.group(1))
            unit = m_speed.group(2)
            multiplier = {"K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}.get(unit, 1.0)
            speed = val * multiplier
        self.on_progress(written, self.total_bytes, speed)

    def _unmount(self, device: str) -> None:
        """Try to unmount all partitions of the given device."""
        try:
            result = subprocess.run(
                ["lsblk", "-ln", "-o", "NAME,MOUNTPOINT", device],
                capture_output=True, text=True
            )
            for line in result.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1]:
                    subprocess.run(["sudo", "umount", f"/dev/{parts[0]}"], capture_output=True)
        except Exception:
            pass

    def _finish(self, success: bool, message: str) -> None:
        if self.on_done:
            self.on_done(success, message)

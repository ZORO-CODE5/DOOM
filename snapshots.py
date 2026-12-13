"""Per-file and whole-workspace snapshot/rollback management for DOOM."""

from datetime import datetime
from pathlib import Path
import shutil
import time


WORKSPACE_IGNORE = {
    ".doom",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
}


class SnapshotManager:
    """Creates, lists, and restores file and whole-workspace snapshots under .doom/."""

    def __init__(self, workspace_root: Path):
        self.workspace_root = Path(workspace_root).resolve()
        self.snapshots_dir = self.workspace_root / ".doom" / "snapshots"
        self.ws_snapshots_dir = self.workspace_root / ".doom" / "workspace_snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.ws_snapshots_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Single-file snapshots
    # ------------------------------------------------------------------

    def create_snapshot(self, relative_path_str: str) -> tuple[bool, str]:
        """Backs up the existing file before an overwrite or major edit."""
        try:
            source_file = (self.workspace_root / relative_path_str).resolve()
            if not source_file.exists() or not source_file.is_file():
                return False, f"Cannot snapshot '{relative_path_str}': file does not exist."

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            sanitized_name = str(relative_path_str).replace("/", "_").replace("\\", "_")
            backup_filename = f"{sanitized_name}.{timestamp}.bak"
            backup_path = self.snapshots_dir / backup_filename

            shutil.copy2(source_file, backup_path)
            return True, f"Snapshot created: {backup_filename}"

        except Exception as e:
            return False, f"Failed to create snapshot: {e}"

    def list_snapshots(self, relative_path_str: str = "") -> list[dict[str, str]]:
        """Lists available file snapshots, optionally filtered by file path."""
        snapshots = []
        target_prefix = ""
        if relative_path_str:
            target_prefix = str(relative_path_str).replace("/", "_").replace("\\", "_")

        for backup_file in sorted(self.snapshots_dir.glob("*.bak"), reverse=True):
            if target_prefix and not backup_file.name.startswith(target_prefix):
                continue

            parts = backup_file.name.split(".")
            if len(parts) >= 3:
                original_file = ".".join(parts[:-2])
                raw_time = parts[-2]
                try:
                    dt = datetime.strptime(raw_time, "%Y%m%d_%H%M%S")
                    formatted_time = dt.strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    formatted_time = raw_time

                snapshots.append({
                    "original": original_file,
                    "timestamp": formatted_time,
                    "backup_path": str(backup_file),
                })

        return snapshots

    def restore_latest_snapshot(self, relative_path_str: str) -> tuple[bool, str]:
        """Restores the most recent snapshot for the specified file."""
        try:
            matching = self.list_snapshots(relative_path_str)
            if not matching:
                return False, f"No snapshots found for '{relative_path_str}'."

            latest_backup = Path(matching[0]["backup_path"])
            target_file = (self.workspace_root / relative_path_str).resolve()

            if not target_file.is_relative_to(self.workspace_root):
                return False, f"Access denied: '{relative_path_str}' is outside workspace."

            shutil.copy2(latest_backup, target_file)
            return True, f"Restored '{relative_path_str}' from snapshot ({matching[0]['timestamp']})."

        except Exception as e:
            return False, f"Failed to restore snapshot: {e}"

    # ------------------------------------------------------------------
    # Whole-workspace snapshots
    # ------------------------------------------------------------------

    def create_workspace_snapshot(self) -> tuple[bool, str]:
        """Captures a full workspace checkpoint ignoring .doom, .git, .venv, and caches."""
        try:
            snap_id = str(int(time.time() * 1000))
            target = self.ws_snapshots_dir / snap_id
            target.mkdir(parents=True, exist_ok=True)
            for item in self.workspace_root.iterdir():
                if item.name in WORKSPACE_IGNORE:
                    continue
                dest = target / item.name
                if item.is_dir():
                    shutil.copytree(
                        item,
                        dest,
                        ignore=shutil.ignore_patterns(*WORKSPACE_IGNORE),
                    )
                else:
                    shutil.copy2(item, dest)
            return True, f"Workspace snapshot created: {snap_id}"
        except Exception as exc:
            return False, f"Workspace snapshot failed: {exc}"

    def list_workspace_snapshots(self) -> list[dict[str, str]]:
        snaps = []
        for d in sorted(self.ws_snapshots_dir.iterdir(), key=lambda p: p.name, reverse=True):
            if not d.is_dir():
                continue
            try:
                ts_ms = int(d.name)
                label = datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                label = d.name
            snaps.append({"id": d.name, "timestamp": label, "path": str(d)})
        return snaps

    def restore_latest_workspace_snapshot(self) -> tuple[bool, str]:
        """Restores the entire workspace to the most recent workspace snapshot."""
        snaps = self.list_workspace_snapshots()
        if not snaps:
            return False, "No workspace snapshots found."
        source = Path(snaps[0]["path"])
        try:
            for item in self.workspace_root.iterdir():
                if item.name in WORKSPACE_IGNORE:
                    continue
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
            for item in source.iterdir():
                dest = self.workspace_root / item.name
                if item.is_dir():
                    shutil.copytree(item, dest)
                else:
                    shutil.copy2(item, dest)
            return True, f"Restored workspace from snapshot {snaps[0]['id']} ({snaps[0]['timestamp']})."
        except Exception as exc:
            return False, f"Failed to restore workspace snapshot: {exc}"

"""Background jobs so large files and mesh edits don't freeze the UI."""

from __future__ import annotations

import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from ..core.process import JobCancelled, JobFailed, ProcessJob
from ..core.convert import to_polydata
from ..core.document import MeshDocument
from ..core.project import ProjectMeshMissing, is_project, load_project
from ..core.units import Unit


class LoadSignals(QObject):
    loaded = Signal(object, object)  # MeshDocument, pyvista.PolyData
    failed = Signal(str, str)  # path, message
    mesh_missing = Signal(str, str)  # project path, expected mesh path


class LoadMeshJob(QRunnable):
    """Open a mesh file or a project (``mesh_override`` relocates a project's mesh)."""

    def __init__(self, path: str | Path, unit: Unit, mesh_override: str | Path | None = None):
        super().__init__()
        self.path = Path(path)
        self.unit = unit
        self.mesh_override = mesh_override
        self.signals = LoadSignals()

    def run(self) -> None:
        try:
            if is_project(self.path):
                doc = load_project(self.path, self.mesh_override)
            else:
                doc = MeshDocument.open(self.path, self.unit)
            polydata = to_polydata(doc.mesh)
        except ProjectMeshMissing as exc:
            self.signals.mesh_missing.emit(str(exc.project_path), str(exc.expected))
        except Exception as exc:
            self.signals.failed.emit(str(self.path), str(exc))
        else:
            self.signals.loaded.emit(doc, polydata)


class ProcessSignals(QObject):
    progress = Signal(float, str)
    finished = Signal(object)  # the job's result
    failed = Signal(str, str)  # message, details
    cancelled = Signal()


class ProcessRunner(QRunnable):
    """Waits for a ``ProcessJob`` (a mesh edit in a child process) on a
    pool thread and relays its progress and outcome as signals."""

    def __init__(self, job: ProcessJob):
        super().__init__()
        self.job = job
        self.signals = ProcessSignals()

    def run(self) -> None:
        try:
            result = self.job.run(self.signals.progress.emit)
        except JobCancelled:
            self.signals.cancelled.emit()
        except JobFailed as exc:
            self.signals.failed.emit(str(exc), exc.details)
        except Exception as exc:
            self.signals.failed.emit(str(exc), traceback.format_exc())
        else:
            self.signals.finished.emit(result)

    def cancel(self) -> None:
        self.job.cancel()

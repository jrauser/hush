"""Runs train_model() on a Qt worker thread, reporting progress via signals.

Shared by the Train dialog and the phone remote's Retrain button.
"""

import logging

from PyQt6.QtCore import QThread, pyqtSignal

from hush.train import TrainingError, train_model

logger = logging.getLogger(__name__)


class TrainWorker(QThread):
    progress = pyqtSignal(str, int, int)   # stage, current, total
    # Not "finished": that would shadow QThread.finished, which fires on any exit.
    succeeded = pyqtSignal(object)         # TrainResult
    failed = pyqtSignal(str)               # error message

    def __init__(self, db_path, extractor_name, model_out=None, notes=None):
        super().__init__()
        self.db_path = db_path
        self.model_out = model_out
        self.extractor_name = extractor_name
        self.notes = notes

    def run(self):
        try:
            result = train_model(
                db_path=self.db_path,
                model_out=self.model_out,
                extractor_name=self.extractor_name,
                notes=self.notes,
                on_progress=lambda stage, cur, total: self.progress.emit(stage, cur, total),
            )
            self.succeeded.emit(result)
        except TrainingError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            logger.exception("Training failed unexpectedly")
            self.failed.emit(f"Unexpected error: {exc}")

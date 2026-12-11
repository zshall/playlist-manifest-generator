from threading import Event, Lock


class OperationStopped(Exception):
    pass


class Operation:
    def __init__(self, report=None):
        self.report = report
        self._stopped = Event()
        self._lock = Lock()
        self._committing = False

    def log(self, message, *, detail=False):
        if self.report is not None:
            self.report(message, detail)

    def stop(self):
        with self._lock:
            if self._committing:
                return False
            self._stopped.set()
            return True

    @property
    def stopping(self):
        return self._stopped.is_set()

    def check(self):
        if self.stopping:
            raise OperationStopped()

    def wait(self, seconds):
        if self._stopped.wait(seconds):
            raise OperationStopped()

    def begin_commit(self):
        with self._lock:
            self.check()
            self._committing = True

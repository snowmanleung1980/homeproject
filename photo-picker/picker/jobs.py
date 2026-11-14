"""簡單的背景工作 (索引 / 匯入 / 同步)。與批次 Runner 各自獨立, 可同時進行。"""
import threading
import time


class StopJob(Exception):
    pass


class Job:
    def __init__(self):
        self.thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.state = {"active": False, "name": "", "done": 0, "total": 0, "message": "", "eta_sec": None}
        self._t0 = 0.0

    def is_active(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, name: str, fn, *args) -> bool:
        if self.is_active():
            return False
        self._stop.clear()
        self._t0 = time.time()
        self.state = {"active": True, "name": name, "done": 0, "total": 0, "message": "", "eta_sec": None}
        self.thread = threading.Thread(target=self._run, args=(fn, args), daemon=True)
        self.thread.start()
        return True

    def _run(self, fn, args):
        try:
            fn(self, *args)
        except StopJob:
            self.state["message"] = "已停止"
        except Exception as e:  # noqa: BLE001
            self.state["message"] = f"錯誤: {type(e).__name__}: {e}"[:300]
        finally:
            self.state["active"] = False

    def stop(self):
        self._stop.set()

    def check(self):
        if self._stop.is_set():
            raise StopJob()

    def progress(self, done: int | None = None, total: int | None = None, message: str | None = None):
        if total is not None:
            self.state["total"] = total
            self.state["done"] = 0
            self._t0 = time.time()
        if done is not None:
            self.state["done"] = done
        if message is not None:
            self.state["message"] = message
        d, t = self.state["done"], self.state["total"]
        el = time.time() - self._t0
        self.state["eta_sec"] = int(el / d * (t - d)) if d > 5 and t > d and el > 0 else None

    def snapshot(self) -> dict:
        return dict(self.state)

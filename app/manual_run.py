import logging
from queue import Empty, Queue
from threading import Event, Thread


DEFAULT_SSE_HEARTBEAT_SECONDS = 15


class ManualRunStream:
    """Bridge a manual-run subprocess to SSE without letting disconnects abort it."""

    def __init__(
        self,
        process,
        task_name,
        log_line,
        finalize,
        heartbeat_seconds=DEFAULT_SSE_HEARTBEAT_SECONDS,
    ):
        self._process = process
        self.task_name = task_name
        self._log_line = log_line
        self._finalize = finalize
        self._heartbeat_seconds = max(0.05, float(heartbeat_seconds))
        self._queue = Queue()
        self._stream_active = Event()
        self._stream_active.set()
        self._reader = Thread(
            target=self._pump_output,
            name=f"manual-run-{task_name}",
            daemon=True,
        )
        self._reader.start()

    def _pump_output(self):
        last_was_empty = False
        try:
            for line in iter(self._process.stdout.readline, ""):
                stripped_line = line.strip()
                is_empty = not stripped_line
                if is_empty and last_was_empty:
                    continue

                try:
                    self._log_line(stripped_line)
                except Exception as exc:
                    logging.warning(
                        "记录手动运行任务 [%s] 输出失败: %s",
                        self.task_name,
                        exc,
                    )

                last_was_empty = is_empty
                if self._stream_active.is_set():
                    self._queue.put(("line", line))
        except Exception as exc:
            logging.warning(
                "读取手动运行任务 [%s] 输出失败: %s",
                self.task_name,
                exc,
            )
        finally:
            try:
                self._process.stdout.close()
            except Exception:
                pass
            try:
                returncode = self._process.wait()
            except Exception as exc:
                logging.warning(
                    "等待手动运行任务 [%s] 结束失败: %s",
                    self.task_name,
                    exc,
                )
                returncode = (
                    self._process.returncode
                    if self._process.returncode is not None
                    else -1
                )
            try:
                self._finalize(returncode)
            except Exception as exc:
                logging.warning(
                    "收尾手动运行任务 [%s] 失败: %s",
                    self.task_name,
                    exc,
                )
            if self._stream_active.is_set():
                self._queue.put(("done", returncode))

    def iter_sse(self):
        try:
            yield ": connected\n\n"
            while True:
                try:
                    event, value = self._queue.get(timeout=self._heartbeat_seconds)
                except Empty:
                    yield ": keepalive\n\n"
                    continue

                if event == "line":
                    yield f"data: {value.rstrip('\r\n')}\n\n"
                    continue
                if value != 0:
                    yield (
                        f"data: >>> 手动运行任务 [{self.task_name}] "
                        f"返回非零退出码: {value}\n\n"
                    )
                yield "data: [DONE]\n\n"
                return
        except GeneratorExit:
            self.detach()
            raise

    def detach(self):
        self._stream_active.clear()

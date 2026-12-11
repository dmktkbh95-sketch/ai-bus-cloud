"""Host-owned persistent local review lane. No independent authority or network."""
from concurrent.futures import ThreadPoolExecutor


class LocalReviewLane:
    """Called only by the existing locked CLI coordinator, not by author threads.

    One future at a time; completed results must be consumed before another
    dispatch. The worker function keeps all existing review/integration gates.
    """
    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._future = None
        self._closed = False

    @property
    def busy(self):
        return self._future is not None

    @property
    def running(self):
        return self._future is not None and not self._future.done()

    def submit(self, fn, *args, **kwargs):
        if self._closed:
            raise RuntimeError("review_lane_closed")
        if self.busy:
            return False
        self._future = self._pool.submit(fn, *args, **kwargs)
        return True

    def collect(self):
        if self._future is None or not self._future.done():
            return None
        future, self._future = self._future, None
        return future.result()

    def attach(self, result):
        observed = self.collect()
        if observed is not None:
            rows, metrics = observed
            result = {**result, "reviews": rows,
                      "review": rows[-1] if rows else None, **metrics}
        return {**result, "review_in_flight": self.running}

    def close(self):
        self._closed = True
        self._pool.shutdown(wait=True)
        return self.collect()

"""The workers' shared failure-reporting policy."""

import logging
import unittest
from unittest import mock

from utils.memory import MemoryReadError
from utils.worker_log import READ_FAILURE_LOG_INTERVAL, WorkerLog

logger = logging.getLogger("tests.worker_log")


class WorkerLogTest(unittest.TestCase):
    def test_read_failures_are_logged_but_throttled(self) -> None:
        log = WorkerLog(logger, "RCS")
        clock = [1000.0]
        with (
            mock.patch("utils.worker_log.time.monotonic", side_effect=lambda: clock[0]),
            self.assertLogs(logger, logging.WARNING) as logs,
        ):
            log.read_failed(MemoryReadError(0x1234, 8))
            clock[0] += READ_FAILURE_LOG_INTERVAL / 2
            log.read_failed(MemoryReadError(0x1234, 8))
            clock[0] += READ_FAILURE_LOG_INTERVAL
            log.read_failed(MemoryReadError(0x5678, 4))
        self.assertEqual(len(logs.records), 2)
        self.assertIn("0x1234", logs.output[0])
        self.assertIn("0x5678", logs.output[1])

    def test_bugs_are_logged_with_a_traceback_once_per_type(self) -> None:
        log = WorkerLog(logger, "Triggerbot")
        with self.assertLogs(logger, logging.WARNING) as logs:
            for error in (ZeroDivisionError(), ZeroDivisionError(), KeyError("x")):
                try:
                    raise error
                except (ZeroDivisionError, KeyError) as exc:
                    log.bug(exc)
        self.assertEqual(len(logs.records), 2)
        self.assertTrue(all(record.exc_info and record.exc_info[2] for record in logs.records))  # with traceback


if __name__ == "__main__":
    unittest.main()

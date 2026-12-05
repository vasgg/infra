import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

source = Path(__file__).resolve().parent.parent / "scripts/bot-watch.py"
if not source.exists():
    source = Path(__file__).with_name("bot-watch.py")
spec = importlib.util.spec_from_file_location("watch", source)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name, value in (("ROOT", self.root), ("boot_id", lambda: "boot")):
            patcher = patch.object(watch, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.current = {unit: {"Id": unit, "ActiveState": "active", "SubState": "running",
                               "NRestarts": "0"} for unit in watch.UNITS}
        self.state_patch = patch.object(watch, "states", lambda: self.current)
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.send_patch = patch.object(watch, "send")
        self.send = self.send_patch.start()
        self.addCleanup(self.send_patch.stop)
        watch.check()
        self.send.reset_mock()

    def test_stable_services_are_quiet(self):
        watch.check()
        self.send.assert_not_called()

    def test_failed_delivery_preserves_event_and_state(self):
        unit = watch.UNITS[0]
        watch.record(unit)
        self.current[unit]["NRestarts"] = "1"
        original = (self.root / "state.json").read_text()
        self.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            watch.check()
        self.assertTrue(list(self.root.glob(f"{unit}.*.pending")))
        self.assertEqual(original, (self.root / "state.json").read_text())
        self.send.side_effect = None
        watch.check()
        self.assertFalse(list(self.root.glob(f"{unit}.*.pending")))
        self.assertEqual(watch.load(self.root / "state.json")["units"][unit]["restarts"], 1)

    def test_down_and_recovery_are_reported(self):
        unit = watch.UNITS[0]
        self.current[unit]["ActiveState"] = "inactive"
        self.current[unit]["SubState"] = "dead"
        watch.check()
        self.assertIn("ВНИМАНИЕ", self.send.call_args.args[0])
        self.current[unit]["ActiveState"] = "active"
        self.current[unit]["SubState"] = "running"
        watch.check()
        self.assertIn("Служба работает", self.send.call_args.args[0])
        self.assertEqual(self.send.call_count, 2)

    def test_short_crash_is_reported_after_restart(self):
        unit = watch.UNITS[0]
        watch.record(unit)
        self.current[unit]["NRestarts"] = "1"
        watch.check()
        self.assertIn("Процесс завершился", self.send.call_args.args[0])
        self.assertIn("перезапусков: 1", self.send.call_args.args[0])

    def test_crash_loop_is_throttled_but_retained(self):
        unit = watch.UNITS[0]
        watch.record(unit)
        watch.check()
        watch.record(unit)
        watch.check()
        self.assertEqual(self.send.call_count, 1)
        self.assertTrue(list(self.root.glob(f"{unit}.*.pending")))
        with patch.object(watch.time, "time", return_value=watch.time.time() + 301):
            watch.check()
        self.assertEqual(self.send.call_count, 2)
        self.assertFalse(list(self.root.glob(f"{unit}.*.pending")))

    def test_changed_restart_counter_is_reported_without_stop_hook(self):
        self.current[watch.UNITS[0]]["NRestarts"] = "2"
        watch.check()
        self.assertIn("перезапусков: 2", self.send.call_args.args[0])

    def test_new_event_during_delivery_is_retained(self):
        unit = watch.UNITS[0]
        watch.record(unit)
        first = set(self.root.glob(f"{unit}.*.pending"))
        self.send.side_effect = lambda text: watch.record(unit)
        watch.check()
        remaining = set(self.root.glob(f"{unit}.*.pending"))
        self.assertEqual(len(remaining), 1)
        self.assertFalse(first & remaining)


if __name__ == "__main__":
    unittest.main()

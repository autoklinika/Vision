"""Pure mocks of the actual physical-facing Core entry points; no ROS graph."""
import tempfile
import threading
import time
import types
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from manual_service_doubles import isolated_services
from vision_api.access import ReportUnavailable, MotionSupersededByHold
from vision_station.host import CoreHost


def feedback(enabled=False, stamp=None):
    return {"graph": "ACTIVE", "observer": "ACTIVE",
            "parameters": {"values": {"control_enabled": False, "auto_enable": False}},
            "joints": {"rows": [{"velocityRadS": 0.0} for _ in range(7)]},
            "motors": {"stamp": time.time() if stamp is None else stamp,
                       "rows": [{"enabled": enabled} for _ in range(7)]}}


class ManualCoreMockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.transport = Mock()
        self.transport.ready.return_value = True
        self.transport.drive_owner.return_value = True
        self.transport.invoke_drive.return_value = types.SimpleNamespace(success=True)
        self.host = CoreHost(Path(self.tmp.name) / "library", nero_directory=self.tmp.name,
                             manual_dev_twist=self.transport, manual_dev_drive=True)
        self.instance = self.host.station_report()["instanceId"]
        self.modules = isolated_services()
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def command(self, action, instance=None):
        return self.host.manual_dev_drive_command({"instanceId": instance or self.instance,
            "action": action, "sentAt": time.time_ns() // 1_000_000})

    def test_incompatible_mode_obsolete_instance_and_busy_lifecycle(self):
        with patch.object(self.host, "nero_report", return_value=feedback()):
            with self.assertRaises(ReportUnavailable):
                self.host.manual_dev_servo_input({})
            with self.assertRaises(ReportUnavailable):
                self.command("HOLD", "b" * 32)
            acquired = threading.Event()
            release = threading.Event()
            def lock():
                with self.host._lifecycle_lock:
                    acquired.set()
                    release.wait(5)
            thread = threading.Thread(target=lock)
            thread.start()
            try:
                self.assertTrue(acquired.wait(2))
                with self.assertRaises(ReportUnavailable):
                    self.command("HOLD")
            finally:
                release.set()
                thread.join()
            self.transport.invoke_drive.assert_not_called()

    def test_hold_reserved_during_preparation_cancels_enable_before_dispatch(self):
        from concurrent.futures import ThreadPoolExecutor

        host = CoreHost(Path(self.tmp.name) / "pending", nero_directory=self.tmp.name,
                        manual_dev_twist=self.transport, manual_dev_drive=True, manual_dev_motion=True)
        self.host = host
        self.instance = host.station_report()["instanceId"]
        self.transport.stop_snapshot.return_value = (1, 2, 3, 4)
        entered, release = threading.Event(), threading.Event()

        def prepare(_feedback):
            entered.set()
            self.assertTrue(release.wait(3))

        self.transport.prepare_measured_controller.side_effect = prepare
        with patch.object(host, "nero_report", side_effect=lambda: feedback(False)):
            self.command("HOLD")
            self.transport.invoke_drive.reset_mock()
            with ThreadPoolExecutor(max_workers=2) as pool:
                enabling = pool.submit(self.command, "ENABLE")
                try:
                    self.assertTrue(entered.wait(2))
                    holding = pool.submit(self.command, "HOLD")
                    deadline = time.monotonic() + 0.5
                    while not host._dev_hold.locked() and time.monotonic() < deadline:
                        time.sleep(0.001)
                    self.assertTrue(host._dev_hold.locked())
                finally:
                    release.set()
                with self.assertRaises(ReportUnavailable):
                    enabling.result(timeout=2)
                result = holding.result(timeout=2)
            self.assertFalse(result["available"])
            self.assertIs(result["drive"]["gateAcknowledged"], False)
            self.assertEqual([call.args[0] for call in self.transport.invoke_drive.call_args_list],
                             ["control_enable", "emergency_stop"])
            self.transport.publish.assert_not_called()

    def test_unknown_gate_outcome_still_requests_hold_and_latches_uncertainty(self):
        self.transport.invoke_drive.side_effect = [TimeoutError(), types.SimpleNamespace()]
        with patch.object(self.host, "nero_report", return_value=feedback()):
            with self.assertRaises(ReportUnavailable):
                self.command("HOLD")
            self.assertIsNone(self.host.manual_dev_servo_report()["drive"]["gateAcknowledged"])
            with self.assertRaises(ReportUnavailable):
                self.command("ENABLE")
            self.assertEqual([entry.args[0] for entry in self.transport.invoke_drive.call_args_list],
                             ["control_enable", "emergency_stop"])

    def test_expiry_after_gate_checks_never_dispatches_open(self):
        for delay_at in ("lock", "controller", "service", None):
            with self.subTest(delay_at=delay_at):
                self.transport.reset_mock(side_effect=True)
                host = CoreHost(Path(self.tmp.name) / f"expiry-{delay_at}", nero_directory=self.tmp.name,
                                manual_dev_twist=self.transport, manual_dev_drive=True, manual_dev_motion=True)
                host._manual_gate_ack = False
                host._manual_motion_snapshot = "snapshot"
                self.transport.stop_snapshot.return_value = "snapshot"
                self.transport.ready.return_value = True
                now = [1_000_000_000]
                def delay(stage):
                    if delay_at == stage:
                        now[0] += 151_000_000
                    return True
                @contextmanager
                def lock(_):
                    delay("lock")
                    yield
                self.transport.lock_gate_open.side_effect = lock
                self.transport.controller_matches.side_effect = lambda *a, **k: delay("controller")
                dispatched = []
                def invoke(name, request, *, before_send=None):
                    if before_send is not None:
                        delay("service")
                        before_send()
                    dispatched.append((name, request.data))
                    return types.SimpleNamespace(success=True)
                self.transport.invoke_drive.side_effect = invoke
                intent = {"instanceId": host.station_report()["instanceId"], "key": "ArrowUp",
                          "linearMmS": 1, "angularDegS": 1, "sentAt": 1000}
                with patch("vision_station.servo_input.time.time_ns", side_effect=lambda: now[0]), \
                     patch.object(host, "nero_report", return_value=feedback(True)):
                    if delay_at is None:
                        self.assertTrue(host.manual_dev_servo_input(intent)["drive"]["gateAcknowledged"])
                        self.assertEqual(dispatched, [("control_enable", True)])
                    else:
                        with self.assertRaises(ReportUnavailable):
                            host.manual_dev_servo_input(intent)
                        self.assertNotIn(("control_enable", True), dispatched)
                        self.assertIsNone(host._manual_motion_snapshot)
                        self.assertIsNone(host._manual_gate_ack)
                        self.assertTrue(host._manual_drive_uncertain)
                    self.transport.publish.assert_not_called()

    def test_gate_ack_and_startup_config_do_not_replace_drive_telemetry(self):
        host = self.host
        host._manual_dev_motion = True
        host._manual_motion_snapshot = "snapshot"
        self.transport.stop_snapshot.return_value = "snapshot"
        for startup, ack, enabled, available in (
                (False, False, True, True), (False, True, True, True),
                (True, False, True, False), (None, False, True, False),
                (False, True, False, False), (False, None, True, False)):
            with self.subTest(startup=startup, ack=ack, enabled=enabled):
                observed = feedback(enabled)
                observed["parameters"]["values"]["control_enabled"] = startup
                host._manual_gate_ack = ack
                with patch.object(host, "nero_report", return_value=observed):
                    report = host.manual_dev_servo_report()
                self.assertIs(report["available"], available)
                self.assertIs(report["drive"]["gateAcknowledged"], ack)
                self.assertEqual(report["drive"]["enabled"], [enabled] * 7)

    def test_hold_conflict_requires_fresh_motion_for_current_instance(self):
        host = self.host
        host._manual_dev_motion = True
        now = time.time_ns() // 1_000_000
        intent = dict(instanceId=self.instance, key="ArrowUp", linearMmS=1, angularDegS=1, sentAt=now)
        with host._dev_hold, host._lifecycle_lock:
            with self.assertRaises(MotionSupersededByHold):
                host.manual_dev_servo_input(intent)
            for change in (dict(key=None), dict(sentAt=now-151), dict(instanceId="0"*32)):
                with self.assertRaises(ReportUnavailable) as error:
                    host.manual_dev_servo_input({**intent, **change})
                self.assertIs(type(error.exception), ReportUnavailable)
        host._dev_hold_completed_ms = now + 1
        with self.assertRaises(MotionSupersededByHold):
            host.manual_dev_servo_input(intent)
        host._manual_drive_uncertain = True
        with self.assertRaises(ReportUnavailable) as error:
            host.manual_dev_servo_input(intent)
        self.assertIs(type(error.exception), ReportUnavailable)
        self.transport.publish.assert_not_called()

    def test_gate_only_never_falls_through_to_velocity(self):
        intent = dict(instanceId=self.instance, key="ArrowUp", linearMmS=1, angularDegS=1,
                      sentAt=time.time_ns() // 1_000_000, gateOnly=True)
        for connected, gate, flag in [(False, False, True), (True, True, True), (True, False, 1)]:
            self.host._manual_dev_motion = connected
            self.host._manual_gate_ack = gate
            with self.assertRaises(ReportUnavailable):
                self.host.manual_dev_servo_input({**intent, "gateOnly": flag})
        self.transport.publish.assert_not_called()
        self.transport.invoke_drive.assert_not_called()

    def test_connected_enable_stays_closed_until_fresh_input_and_stop_revokes_it(self):
        host = CoreHost(Path(self.tmp.name) / "motion-library", nero_directory=self.tmp.name,
                        manual_dev_twist=self.transport, manual_dev_drive=True, manual_dev_motion=True)
        self.host = host
        self.instance = host.station_report()["instanceId"]
        sequence = Mock()
        self.transport.prepare_measured_controller.side_effect = lambda _: sequence.reset_controller()
        self.transport.stop_snapshot.return_value = (1, 2, 3, 4)
        self.transport.lock_gate_open.return_value = nullcontext()
        self.transport.controller_matches.return_value = True
        enabled = False

        def invoke(name, request, *, before_send=None):
            nonlocal enabled
            if before_send is not None:
                before_send()
            sequence.vendor(name, request.data)
            if name == "enable_agx_arm":
                enabled = request.data
            return types.SimpleNamespace(success=True)

        def key(code="ArrowUp", **extra):
            return host.manual_dev_servo_input({**extra, "instanceId": self.instance, "key": code,
                "linearMmS": 1, "angularDegS": 1, "sentAt": time.time_ns() // 1_000_000})

        self.transport.invoke_drive.side_effect = invoke
        with patch.object(host, "nero_report", side_effect=lambda: feedback(enabled)):
            self.command("HOLD")
            with self.assertRaises(ReportUnavailable):
                key()
            enabled_report = self.command("ENABLE")
            self.assertTrue(enabled_report["available"])
            self.assertFalse(enabled_report["drive"]["gateAcknowledged"])
            self.assertEqual([entry[0] for entry in sequence.mock_calls[-2:]], ["reset_controller", "vendor"])
            key(None)
            self.assertEqual(self.transport.invoke_drive.call_count, 3)
            key(gateOnly=True)
            self.assertTrue(sequence.vendor.call_args.args[1])
            self.transport.publish.assert_not_called()
            key()
            self.transport.publish.assert_called_once()
            self.transport.stop_snapshot.return_value = (1, 2, 5, 6)
            self.assertIsNone(host.manual_dev_servo_report()["drive"]["gateAcknowledged"])
            with self.assertRaises(ReportUnavailable):
                key()
            self.assertEqual(self.transport.publish.call_count, 1)
            self.assertEqual(self.transport.invoke_drive.call_count, 4)

    def test_connected_reset_failure_and_stop_during_reset_prevent_enable(self):
        for stop_during_reset in (False, True):
            with self.subTest(stop_during_reset=stop_during_reset):
                host = CoreHost(Path(self.tmp.name) / f"motion-{stop_during_reset}", nero_directory=self.tmp.name,
                                manual_dev_twist=self.transport, manual_dev_drive=True, manual_dev_motion=True)
                host._manual_gate_ack = False
                self.transport.stop_snapshot.side_effect = ["before", "after"]
                self.transport.prepare_measured_controller.side_effect = (
                    None if stop_during_reset else RuntimeError("reset failed"))
                with patch.object(host, "nero_report", side_effect=lambda: feedback(False)):
                    with self.assertRaises(ReportUnavailable):
                        host.manual_dev_drive_command({"instanceId": host.station_report()["instanceId"],
                            "action": "ENABLE", "sentAt": time.time_ns() // 1_000_000})
                    self.assertFalse(host.manual_dev_servo_report()["available"])
                    self.transport.invoke_drive.assert_not_called()

    def test_stale_or_contradictory_feedback_never_confirms(self):
        for observed in (feedback(True, stamp=0), feedback(False, stamp=10**12)):
            with self.subTest(observed=observed):
                self.host._manual_gate_ack = False
                self.host._manual_drive_uncertain = False
                with patch.object(self.host, "nero_report", side_effect=[feedback(), observed]), \
                     patch("vision_station.host.time.monotonic", side_effect=[0, 0, 4]), \
                     patch("vision_station.host.time.sleep"):
                    with self.assertRaises(ReportUnavailable):
                        self.command("ENABLE")
                self.assertIsNone(self.host._manual_gate_ack)
                self.assertTrue(self.host._manual_drive_uncertain)

    def test_report_contradiction_after_confirmation_is_unknown(self):
        self.host._manual_gate_ack = False
        with patch.object(self.host, "nero_report", side_effect=[feedback(), feedback(True, 10**12), feedback(False)]):
            with self.assertRaises(ReportUnavailable):
                self.command("ENABLE")
        self.assertTrue(self.host._manual_drive_uncertain)
        self.assertIsNone(self.host._manual_gate_ack)


if __name__ == "__main__":
    unittest.main()

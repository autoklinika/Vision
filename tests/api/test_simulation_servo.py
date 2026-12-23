"""Simulation input: real auth/IPC boundaries, no ROS or physical hardware."""
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_station
from vision_api.access import ReportUnavailable
from vision_api.identity import IdentityStore, provision_account
from vision_api.station import StationApplication
from vision_station.client import RemoteStationOwner
from vision_station.host import CoreHost
from vision_station.server import CoreServer
from vision_station.servo_input import KEYS, velocity

PATH = "/api/v1/simulation/servo"
HEADERS = {"HTTP_ORIGIN": "http://127.0.0.1:18490",
           "HTTP_X_VISION_CLIENT": "webgui", "REMOTE_ADDR": "127.0.0.1"}


class SimulationServoTests(unittest.TestCase):
    def intent(self, key="PageUp", **overrides):
        return {"instanceId": "a" * 32, "key": key, "linearMmS": 5,
                "angularDegS": 2, "sentAt": time.time_ns() // 1_000_000, **overrides}

    def test_all_twelve_keys_and_release_in_si(self):
        for key, (axis, sign) in KEYS.items():
            value = self.intent(key)
            result = velocity(value, now_ms=value["sentAt"])
            expected = [0.] * 6
            expected[axis] = sign * (.005 if axis < 3 else math.radians(2))
            self.assertEqual(result, tuple(expected))
        value = self.intent(None)
        self.assertEqual(velocity(value, now_ms=value["sentAt"]), (0.,) * 6)

    def test_reject_stale_future_invalid_or_unbounded_input(self):
        now = 100000
        for changes in ({"sentAt": now-151}, {"sentAt": now+1}, {"key": "KeyZ"},
                        {"key": []}, {"linearMmS": 6}, {"linearMmS": True},
                        {"linearMmS": float("nan")}, {"angularDegS": 3},
                        {"instanceId": "bad"}, {"extra": 1}):
            value = self.intent(**{"sentAt": now, **changes})
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                velocity(value, now_ms=now)

    def test_normal_core_cannot_publish(self):
        with tempfile.TemporaryDirectory() as root:
            host = CoreHost(Path(root) / "library")
            report = host.simulation_servo_report()
            self.assertFalse(report["available"])
            with self.assertRaises(ReportUnavailable):
                host.simulation_servo_input(self.intent(instanceId=report["instanceId"]))
            with self.assertRaises(ValueError):
                CoreHost(Path(root) / "library", session_root=root, simulation_twist=Mock())

    def test_simulation_cannot_share_physical_station_composition(self):
        with tempfile.TemporaryDirectory() as root:
            for option in ("nero_directory", "nero_history_directory", "nero_clear_transport",
                           "luxonis_directory", "luxonis_ir", "composition_factory"):
                publish = Mock()
                with self.subTest(option=option), self.assertRaises(ValueError):
                    CoreHost(Path(root) / "library", simulation_twist=publish,
                             **{option: Mock()})
                publish.assert_not_called()

    def test_core_drops_foreign_stale_and_contended_input(self):
        with tempfile.TemporaryDirectory() as root:
            publish = Mock()
            host = CoreHost(Path(root) / "library", simulation_twist=publish)
            instance = host.simulation_servo_report()["instanceId"]
            with self.assertRaises(ReportUnavailable):
                host.simulation_servo_input(self.intent())
            with self.assertRaises(ValueError):
                host.simulation_servo_input(self.intent(instanceId=instance, sentAt=1))
            entered, release = threading.Event(), threading.Event()
            def hold():
                with host._lifecycle_lock:
                    entered.set()
                    release.wait(2)
            worker = threading.Thread(target=hold)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                with self.assertRaises(ReportUnavailable):
                    host.simulation_servo_input(self.intent(instanceId=instance))
            finally:
                release.set(); worker.join()
            publish.assert_not_called()
            self.assertTrue(host.simulation_servo_input(self.intent(instanceId=instance))["available"])
            publish.assert_called_once()
            self.assertEqual(publish.call_args.args[0], (0., 0., .005, 0., 0., 0.))

    def test_drive_fixture_admits_only_current_intent_and_feedback(self):
        with tempfile.TemporaryDirectory() as root:
            publish = Mock()
            state = {"enabled":[False]*7, "gateAcknowledged":False}
            def service(action):
                if action == "ENABLE":
                    state.update(enabled=[True]*7, gateAcknowledged=True)
                elif action == "HOLD":
                    state.update(gateAcknowledged=False)
                elif action == "DISABLE":
                    state.update(enabled=[False]*7, gateAcknowledged=False)
                return dict(state)
            vendor = Mock(side_effect=service)
            host = CoreHost(Path(root)/"library", simulation_twist=publish, simulation_drive=vendor)
            instance = host.station_report()["instanceId"]
            def command(action, **changes):
                return host.simulation_drive_command({"instanceId":instance, "action":action,
                    "sentAt":time.time_ns()//1_000_000, **changes})
            with self.assertRaises(ReportUnavailable):
                host.simulation_servo_input(self.intent(instanceId=instance))
            with self.assertRaises(ValueError):
                command("RESET")
            with self.assertRaises(ValueError):
                command("ENABLE", sentAt=1)
            with self.assertRaises(ReportUnavailable):
                host.simulation_drive_command({"instanceId":"b"*32,"action":"ENABLE","sentAt":time.time_ns()//1_000_000})
            self.assertEqual(command("ENABLE")["drive"]["enabled"], [True]*7)
            host.simulation_servo_input(self.intent(instanceId=instance))
            publish.assert_called_once()
            state["enabled"]=[True]*6+[None]
            with self.assertRaises(ReportUnavailable):
                host.simulation_servo_input(self.intent(instanceId=instance))
            state["enabled"]=[True]*7
            self.assertFalse(command("HOLD")["drive"]["gateAcknowledged"])
            with self.assertRaises(ReportUnavailable):
                host.simulation_servo_input(self.intent(instanceId=instance))
            self.assertEqual(command("DISABLE")["drive"]["enabled"], [False]*7)
            self.assertEqual([x.args[0] for x in vendor.call_args_list if x.args[0] is not None],
                             ["ENABLE","HOLD","DISABLE"])
            publish.assert_called_once()

    def test_tcp_rejects_active_session_and_old_instance_after_restart(self):
        with tempfile.TemporaryDirectory() as root:
            publish = Mock()
            host = CoreHost(Path(root)/"one", simulation_twist=publish)
            instance = host.station_report()["instanceId"]
            station = host.station_report()
            with patch.object(host, "station_report", return_value={**station, "state": "ACTIVE"}):
                with self.assertRaises(ReportUnavailable):
                    host.simulation_servo_input(self.intent(instanceId=instance))
            restarted = CoreHost(Path(root)/"two", simulation_twist=publish)
            with self.assertRaises(ReportUnavailable):
                restarted.simulation_servo_input(self.intent(instanceId=instance))
            publish.assert_not_called()

    def test_manual_api_rejects_unknown_drive_result(self):
        fixture = test_station.StationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        state = {"enabled": [True]*7, "gateAcknowledged": True}
        drive = Mock(side_effect=lambda action: state if action is None else None)
        host = CoreHost(fixture.root/"sim-library", simulation_twist=Mock(), simulation_drive=drive)
        provision_account(fixture.accounts, "simoperator", fixture.password, role="operator")
        fixture.app = StationApplication(identity=IdentityStore(fixture.accounts), owner=host,
            dist_root=fixture.dist, origins=["http://127.0.0.1:18493"], manual_dev_servo=True)
        headers = {**HEADERS, "HTTP_ORIGIN": "http://127.0.0.1:18493"}
        login = fixture.request("/api/v1/auth/login", method="POST", host="127.0.0.1:18493",
            headers=headers, value={"username": "simoperator", "password": fixture.password})
        cookie = login["headers"]["Set-Cookie"].split(";")[0]
        intent = {"instanceId": host.station_report()["instanceId"], "action": "ENABLE",
                  "sentAt": time.time_ns()//1_000_000}
        response = fixture.request("/api/v1/devices/nero/manual/drive", method="POST",
            host="127.0.0.1:18493", cookie=cookie, headers=headers, value=intent)
        self.assertEqual(response["status"], 503)
        self.assertIsNone(host.manual_dev_servo_report()["drive"]["gateAcknowledged"])

    def test_unknown_or_contradictory_drive_result_inhibits_fixture(self):
        for action, result, feedback in (
            ("ENABLE", None, {"enabled": [True]*7, "gateAcknowledged": True}),
            ("ENABLE", {"enabled": [True]*7, "gateAcknowledged": True},
             {"enabled": [False]*7, "gateAcknowledged": False}),
            ("HOLD", {"enabled": [True]*7, "gateAcknowledged": True},
             {"enabled": [True]*7, "gateAcknowledged": True}),
            ("DISABLE", {"enabled": [True]*7, "gateAcknowledged": False},
             {"enabled": [True]*7, "gateAcknowledged": False}),
        ):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as root:
                publish = Mock()
                drive = Mock(side_effect=lambda request: feedback if request is None else result)
                host = CoreHost(Path(root)/"library", simulation_twist=publish, simulation_drive=drive)
                instance = host.station_report()["instanceId"]
                def command(name):
                    return host.manual_dev_drive_command({"instanceId": instance, "action": name,
                        "sentAt": time.time_ns()//1_000_000})
                with self.assertRaises(ReportUnavailable):
                    command(action)
                self.assertIsNone(host.manual_dev_servo_report()["drive"]["gateAcknowledged"])
                with self.assertRaises(ReportUnavailable):
                    command("ENABLE")
                with self.assertRaises(ReportUnavailable):
                    host.manual_dev_servo_input(self.intent(instanceId=instance))
                publish.assert_not_called()

    def test_uncertain_simulation_drive_outcome_remains_inhibited(self):
        with tempfile.TemporaryDirectory() as root:
            publish = Mock()
            state = {"enabled": [False]*7, "gateAcknowledged": False}
            actions = []
            def fixture(action):
                if action is not None:
                    actions.append(action)
                if action == "ENABLE":
                    # A fake provider reports success later, despite the
                    # original request timing out. No ROS or hardware calls.
                    state.update(enabled=[True]*7, gateAcknowledged=True)
                    raise TimeoutError("simulated unknown response")
                if action == "HOLD":
                    state.update(gateAcknowledged=False)
                if action == "DISABLE":
                    state.update(enabled=[False]*7, gateAcknowledged=False)
                return dict(state)
            host = CoreHost(Path(root)/"library", simulation_twist=publish,
                            simulation_drive=fixture)
            instance = host.station_report()["instanceId"]
            def command(action):
                return host.manual_dev_drive_command({"instanceId":instance,
                    "action":action,"sentAt":time.time_ns()//1_000_000})
            with self.assertRaises(ReportUnavailable):
                command("ENABLE")
            self.assertIsNone(host.manual_dev_servo_report()["drive"]["gateAcknowledged"])
            with self.assertRaises(ReportUnavailable):
                host.manual_dev_servo_input(self.intent(instanceId=instance))
            with self.assertRaises(ReportUnavailable):
                command("ENABLE")
            self.assertIsNone(command("HOLD")["drive"]["gateAcknowledged"])
            self.assertIsNone(command("DISABLE")["drive"]["gateAcknowledged"])
            with self.assertRaises(ReportUnavailable):
                command("ENABLE")
            self.assertEqual(actions,["ENABLE","HOLD","DISABLE"])
            publish.assert_not_called()

    def test_drive_endpoint_default_denied_and_role_checked(self):
        fixture = test_station.StationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        drive = Mock(return_value={"enabled":[False]*7, "gateAcknowledged":False})
        host = CoreHost(fixture.root/"sim-library", simulation_twist=Mock(), simulation_drive=drive)
        with CoreServer(fixture.root/"ipc"/"core.sock", host) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                owner=RemoteStationOwner(fixture.root/"ipc"/"core.sock")
                instance=owner.station_report()["instanceId"]
                path="/api/v1/simulation/drive"
                def post(cookie=None, headers=HEADERS, **changes):
                    return fixture.request(path, method="POST", cookie=cookie, headers=headers,
                        value={"instanceId":instance,"action":"DISABLE","sentAt":time.time_ns()//1_000_000,**changes})
                _,reader=fixture.login()
                self.assertEqual(post(reader)["status"],405)
                provision_account(fixture.accounts,"simoperator",fixture.password,role="operator")
                fixture.app=StationApplication(identity=IdentityStore(fixture.accounts),owner=owner,
                    dist_root=fixture.dist,origins=["http://127.0.0.1:18490"],simulation_servo=True)
                _,reader=fixture.login()
                self.assertEqual(post()["status"],401)
                self.assertEqual(post(reader)["status"],403)
                login=fixture.request("/api/v1/auth/login",method="POST",headers=HEADERS,
                    value={"username":"simoperator","password":fixture.password})
                cookie=login["headers"]["Set-Cookie"].split(";")[0]
                self.assertEqual(post(cookie, headers={**HEADERS,"REMOTE_ADDR":"192.0.2.1"})["status"],403)
                self.assertEqual(post(cookie, headers={**HEADERS,"HTTP_ORIGIN":"https://other.example"})["status"],403)
                drive.assert_not_called()
                self.assertEqual(post(cookie)["status"],200)
                self.assertEqual([x.args[0] for x in drive.call_args_list if x.args[0] is not None],["DISABLE"])
            finally:
                server.shutdown()
                thread.join()

    def test_authenticated_loopback_api_to_real_core_socket(self):
        fixture = test_station.StationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        publish = Mock()
        host = CoreHost(fixture.root / "sim-library", simulation_twist=publish)
        with CoreServer(fixture.root / "ipc" / "core.sock", host) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                owner = RemoteStationOwner(fixture.root / "ipc" / "core.sock")
                instance = owner.station_report()["instanceId"]
                # Ordinary application exposes neither simulation read nor write.
                _, reader = fixture.login()
                self.assertEqual(fixture.request(PATH, cookie=reader, headers=HEADERS)["status"], 404)
                self.assertEqual(fixture.request(PATH, method="POST", cookie=reader, headers=HEADERS,
                    value=self.intent(instanceId=instance))["status"], 405)
                self.assertRaises(ValueError, StationApplication, identity=fixture.identity,
                    owner=owner, dist_root=fixture.dist, origins=["https://station.example"], simulation_servo=True)
                provision_account(fixture.accounts, "simoperator", fixture.password, role="operator")
                fixture.app = StationApplication(identity=IdentityStore(fixture.accounts), owner=owner,
                    dist_root=fixture.dist, origins=["http://127.0.0.1:18490"], simulation_servo=True)
                self.assertEqual(fixture.request(PATH, headers=HEADERS)["status"], 401)
                _, reader = fixture.login()
                self.assertEqual(fixture.request(PATH, cookie=reader, headers=HEADERS)["status"], 403)
                login = fixture.request("/api/v1/auth/login", method="POST", headers=HEADERS,
                    value={"username":"simoperator","password":fixture.password})
                self.assertEqual(login["status"], 200)
                cookie=login["headers"]["Set-Cookie"].split(";")[0]
                self.assertEqual(fixture.request(PATH, cookie=cookie, headers={**HEADERS, "REMOTE_ADDR":"192.0.2.1"})["status"], 403)
                self.assertEqual(fixture.request(PATH, method="POST", cookie=cookie, headers={**HEADERS, "HTTP_ORIGIN":"https://other.example"},
                    value=self.intent(instanceId=instance))["status"], 403)
                self.assertTrue(fixture.request(PATH, cookie=cookie, headers=HEADERS)["json"]["available"])
                publish.assert_not_called()
                # Use real timestamp with the real socket round trip.
                result=fixture.request(PATH, method="POST", cookie=cookie, headers=HEADERS,
                    value=self.intent(instanceId=instance))
                self.assertEqual(result["status"], 200)
                self.assertEqual(result["json"]["instanceId"], instance)
                publish.assert_called_once()
            finally:
                server.shutdown()
                thread.join()

"""Disconnected physical DEV input: actual auth/socket boundary with a test publisher."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_station
from manual_service_doubles import isolated_services
from vision_api.access import ReportUnavailable
from vision_api.identity import IdentityStore, provision_account
from vision_api.station import StationApplication
from vision_station.client import RemoteStationOwner
from vision_station.host import CoreHost
from vision_station.server import CoreServer
from vision_station.servo_input import KEYS, velocity

PATH = "/api/v1/devices/nero/manual"
ORIGIN = "http://127.0.0.1:18493"
HEADERS = {"HTTP_ORIGIN": ORIGIN, "HTTP_X_VISION_CLIENT": "webgui",
           "REMOTE_ADDR": "127.0.0.1"}


def observation():
    return {"graph": "ACTIVE", "observer": "ACTIVE", "joints": {},
            "motors": {"rows": [{"enabled": False} for _ in range(7)]},
            "parameters": {"values": {"control_enabled": False, "auto_enable": False}}}


class ManualDevServoTests(unittest.TestCase):
    def intent(self, instance, key="ArrowUp", **overrides):
        return {"instanceId": instance, "key": key, "linearMmS": 1,
                "angularDegS": 1, "sentAt": time.time_ns() // 1_000_000, **overrides}

    def test_explicit_disconnected_opt_in_only(self):
        with tempfile.TemporaryDirectory() as root:
            host = CoreHost(Path(root) / "library")
            self.assertFalse(host.manual_dev_servo_report()["available"])
            with self.assertRaises(ReportUnavailable):
                host.manual_dev_servo_input(self.intent(host.station_report()["instanceId"]))
            with self.assertRaises(ValueError):
                CoreHost(Path(root) / "library", manual_dev_twist=Mock())
            with self.assertRaises(ValueError):
                CoreHost(Path(root) / "library", nero_directory=root,
                         manual_dev_twist=Mock(), simulation_twist=Mock())

    def test_current_input_only_with_fresh_disconnected_graph(self):
        with tempfile.TemporaryDirectory() as root:
            pub = Mock()
            pub.ready.return_value = True
            host = CoreHost(Path(root) / "library", nero_directory=root, manual_dev_twist=pub)
            instance = host.station_report()["instanceId"]
            with patch.object(host, "nero_report", return_value=observation()) as report:
                for key in (*KEYS, None):
                    intent = self.intent(instance, key)
                    host.manual_dev_servo_input(intent)
                    pub.publish.assert_called_with(velocity(intent, now_ms=intent["sentAt"]), intent["sentAt"])
                self.assertEqual(pub.publish.call_count, 13)
                with self.assertRaises(ValueError):
                    host.manual_dev_servo_input(self.intent(instance, sentAt=1))
                with self.assertRaises(ReportUnavailable):
                    host.manual_dev_servo_input(self.intent("b"*32))
                pub.ready.return_value = False
                with self.assertRaises(ReportUnavailable):
                    host.manual_dev_servo_input(self.intent(instance))
                pub.ready.return_value = True
                for key in ("control_enabled", "auto_enable"):
                    x=observation();x["parameters"]["values"][key]=True;report.return_value=x
                    with self.assertRaises(ReportUnavailable):
                        host.manual_dev_servo_input(self.intent(instance))
                x=observation();x["motors"]["rows"][0]["enabled"]=True;report.return_value=x
                with self.assertRaises(ReportUnavailable):
                    host.manual_dev_servo_input(self.intent(instance))
                x=observation();x["joints"]=None;report.return_value=x
                with self.assertRaises(ReportUnavailable):
                    host.manual_dev_servo_input(self.intent(instance))
                self.assertEqual(pub.publish.call_count, 13)

    @isolated_services()
    def test_stationary_drive_binding_and_fail_closed(self):
        from std_srvs.srv import Empty, SetBool
        with tempfile.TemporaryDirectory() as root:
            pub = Mock()
            pub.ready.return_value = True
            pub.drive_owner.return_value = True
            pub.invoke_drive.side_effect = lambda name, request: (Empty.Response() if name == "emergency_stop"
                                                                else SetBool.Response(success=True))
            host = CoreHost(Path(root) / "library", nero_directory=root,
                            manual_dev_twist=pub, manual_dev_drive=True)
            instance = host.station_report()["instanceId"]
            def command(action, **kw):
                return host.manual_dev_drive_command({"instanceId": instance, "action": action,
                    "sentAt": time.time_ns() // 1_000_000, **kw})
            before = observation()
            before["joints"] = {"rows": [{"velocityRadS": 0.0} for _ in range(7)]}
            def fresh_drives(enabled):
                result = observation()
                result["joints"] = before["joints"]
                result["motors"]["stamp"] = time.time()
                result["motors"]["rows"] = [{"enabled": enabled} for _ in range(7)]
                return result
            with patch.object(host, "nero_report", return_value=before) as monitor:
                self.assertIsNone(host.manual_dev_servo_report()["drive"]["gateAcknowledged"])
                with self.assertRaises(ReportUnavailable): command("ENABLE")
                with self.assertRaises(ReportUnavailable): host.manual_dev_servo_input(self.intent(instance))
                with self.assertRaises(ReportUnavailable): command("HOLD", instanceId="b" * 32)
                with self.assertRaises(ValueError): command("HOLD", sentAt=1)
                pub.ready.return_value = False
                command("HOLD")
                self.assertEqual([c.args[0] for c in pub.invoke_drive.call_args_list], ["control_enable", "emergency_stop"])
                self.assertFalse(pub.invoke_drive.call_args_list[0].args[1].data)
                with self.assertRaises(ReportUnavailable): command("ENABLE")
                pub.ready.return_value = True
                monitor.side_effect = lambda: fresh_drives(True) if pub.invoke_drive.call_count >= 3 else before
                enabled = command("ENABLE")
                self.assertEqual(pub.invoke_drive.call_args_list[-1].args[0], "enable_agx_arm")
                self.assertTrue(pub.invoke_drive.call_args_list[-1].args[1].data)
                self.assertEqual(pub.invoke_drive.call_count, 3)
                self.assertEqual(enabled["drive"]["enabled"], [True] * 7)
                self.assertFalse(enabled["drive"]["gateAcknowledged"])
                self.assertFalse(enabled["available"])
                with self.assertRaises(ReportUnavailable): host.manual_dev_servo_input(self.intent(instance))
                pub.drive_owner.return_value = False
                with self.assertRaises(ReportUnavailable): command("DISABLE")
                self.assertEqual(pub.invoke_drive.call_count, 3)
                pub.drive_owner.return_value = True
                monitor.side_effect = lambda: fresh_drives(False)
                disabled = command("DISABLE")
                self.assertEqual([c.args[0] for c in pub.invoke_drive.call_args_list[-2:]],
                                 ["control_enable", "enable_agx_arm"])
                self.assertTrue(all(not c.args[1].data for c in pub.invoke_drive.call_args_list[-2:]))
                self.assertEqual(disabled["drive"]["enabled"], [False] * 7)
                self.assertFalse(disabled["drive"]["gateAcknowledged"])
                # A timed-out ENABLE may still be executing at the vendor.
                pub.invoke_drive.side_effect = TimeoutError()
                with self.assertRaises(ReportUnavailable): command("ENABLE")
                self.assertEqual(pub.invoke_drive.call_count, 6)
                self.assertIsNone(host.manual_dev_servo_report()["drive"]["gateAcknowledged"])
                pub.invoke_drive.side_effect = lambda name, request: (Empty.Response() if name == "emergency_stop"
                                                                        else SetBool.Response(success=True))
                self.assertIsNone(command("HOLD")["drive"]["gateAcknowledged"])
                self.assertIsNone(command("DISABLE")["drive"]["gateAcknowledged"])
                with self.assertRaises(ReportUnavailable): command("ENABLE")
                self.assertEqual(pub.invoke_drive.call_count, 10)
                pub.publish.assert_not_called()

    def test_operator_local_api_real_ipc_and_no_drive_endpoint(self):
        fixture = test_station.StationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        pub=Mock();pub.ready.return_value=True
        host=CoreHost(fixture.root/"dev-library",nero_directory=fixture.root,manual_dev_twist=pub)
        with patch.object(host,"nero_report",return_value=observation()), CoreServer(fixture.root/"ipc"/"core.sock",host) as server:
            thread=threading.Thread(target=server.serve_forever);thread.start()
            try:
                owner=RemoteStationOwner(fixture.root/"ipc"/"core.sock")
                instance=owner.station_report()["instanceId"]
                _,reader=fixture.login()
                self.assertEqual(fixture.request(PATH,cookie=reader)["status"],404)
                self.assertEqual(fixture.request(PATH,method="POST",cookie=reader,value=self.intent(instance))["status"],405)
                provision_account(fixture.accounts,"devoperator",fixture.password,role="operator")
                fixture.app=StationApplication(identity=IdentityStore(fixture.accounts),owner=owner,
                    dist_root=fixture.dist,origins=[ORIGIN,"https://station.example"],manual_dev_servo=True)
                def req(target=PATH,**kwargs):
                    return fixture.request(target,host="127.0.0.1:18493",**kwargs)
                self.assertEqual(req(headers=HEADERS)["status"],401)
                _,reader=fixture.login(host="127.0.0.1:18493")
                self.assertEqual(req(cookie=reader,headers=HEADERS)["status"],403)
                login=req("/api/v1/auth/login",method="POST",headers=HEADERS,
                    value={"username":"devoperator","password":fixture.password})
                self.assertEqual(login["status"],200)
                cookie=login["headers"]["Set-Cookie"].split(";")[0]
                self.assertEqual(req(cookie=cookie,headers={**HEADERS,"REMOTE_ADDR":"192.0.2.1"})["status"],403)
                self.assertEqual(fixture.request(PATH,host="station.example",cookie=cookie,
                    headers={"REMOTE_ADDR":"127.0.0.1","HTTP_ORIGIN":"https://station.example"})["status"],403)
                self.assertEqual(req(method="POST",cookie=cookie,headers={"REMOTE_ADDR":"127.0.0.1"},
                    value=self.intent(instance))["status"],403)
                capability=req(cookie=cookie,headers=HEADERS)["json"]
                self.assertTrue(capability["available"])
                self.assertIsNone(capability["drive"])
                self.assertEqual(req(method="POST",cookie=cookie,headers=HEADERS,value=self.intent(instance))["status"],200)
                pub.publish.assert_called_once()
                # No drive action is reachable from the commissioned-off DEV.
                for path in ("/api/v1/simulation/drive", "/api/v1/devices/nero/drive",
                             PATH+"/drive"):
                    for action in ("ENABLE", "HOLD", "DISABLE"):
                        self.assertEqual(req(path,method="POST",cookie=cookie,
                            headers=HEADERS,value={"instanceId":instance,"action":action,
                                                   "sentAt":time.time_ns()//1_000_000})["status"],
                                         503 if path==PATH+"/drive" else 405)
                self.assertIsNone(req(cookie=cookie,headers=HEADERS)["json"]["drive"])
                pub.publish.assert_called_once()
            finally:
                server.shutdown();thread.join()

    def test_stationary_commissioning_through_manual_api_and_ipc(self):
        self._stationary_commissioning_through_manual_api_and_ipc()

    def test_slow_vendor_response_through_manual_api_and_ipc(self):
        # Cross the former 12-second IPC deadline. Mock provider only.
        self._stationary_commissioning_through_manual_api_and_ipc(enable_delay=13.0)

    @isolated_services()
    def _stationary_commissioning_through_manual_api_and_ipc(self, enable_delay=0.0):
        from std_srvs.srv import Empty, SetBool
        fixture = test_station.StationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        state = {"enabled": False}
        def feedback():
            value = observation()
            value["joints"] = {"rows": [{"velocityRadS": 0.0} for _ in range(7)]}
            value["motors"]["stamp"] = time.time()
            value["motors"]["rows"] = [{"enabled": state["enabled"]} for _ in range(7)]
            return value
        def vendor(name, request):
            if name == "enable_agx_arm":
                if request.data and enable_delay:
                    time.sleep(enable_delay)
                state["enabled"] = request.data
            return Empty.Response() if name == "emergency_stop" else SetBool.Response(success=True)
        pub = Mock()
        pub.ready.return_value = True
        pub.drive_owner.return_value = True
        pub.invoke_drive.side_effect = vendor
        host = CoreHost(fixture.root / "commissioning-library", nero_directory=fixture.root,
                        manual_dev_twist=pub, manual_dev_drive=True)
        with patch.object(host, "nero_report", side_effect=feedback), CoreServer(fixture.root / "ipc" / "core.sock", host) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                owner = RemoteStationOwner(fixture.root / "ipc" / "core.sock")
                instance = owner.station_report()["instanceId"]
                provision_account(fixture.accounts, "devoperator", fixture.password, role="operator")
                fixture.app = StationApplication(identity=IdentityStore(fixture.accounts), owner=owner,
                    dist_root=fixture.dist, origins=[ORIGIN], manual_dev_servo=True)
                def req(target=PATH, **kwargs):
                    return fixture.request(target, host="127.0.0.1:18493", **kwargs)
                login = req("/api/v1/auth/login", method="POST", headers=HEADERS,
                            value={"username": "devoperator", "password": fixture.password})
                self.assertEqual(login["status"], 200)
                cookie = login["headers"]["Set-Cookie"].split(";")[0]
                def command(action, **overrides):
                    return req(PATH + "/drive", method="POST", cookie=cookie, headers=HEADERS,
                               value={"instanceId": instance, "action": action,
                                      "sentAt": time.time_ns() // 1_000_000, **overrides})
                initial = req(cookie=cookie, headers=HEADERS)["json"]
                self.assertFalse(initial["available"])
                self.assertIsNone(initial["drive"]["gateAcknowledged"])
                self.assertEqual(command("ENABLE")["status"], 503)
                self.assertEqual(command("HOLD", sentAt=1)["status"], 503)
                pub.invoke_drive.assert_not_called()
                self.assertFalse(command("HOLD")["json"]["drive"]["gateAcknowledged"])
                self.assertEqual(command("ENABLE")["json"]["drive"]["enabled"], [True] * 7)
                self.assertEqual(req(method="POST", cookie=cookie, headers=HEADERS,
                                     value=self.intent(instance))["status"], 503)
                self.assertEqual(command("DISABLE")["json"]["drive"]["enabled"], [False] * 7)
                self.assertEqual([x.args[0] for x in pub.invoke_drive.call_args_list],
                                 ["control_enable", "emergency_stop", "enable_agx_arm", "control_enable", "enable_agx_arm"])
                pub.publish.assert_not_called()
            finally:
                server.shutdown()
                thread.join()

    def test_isolated_drive_and_keyboard_cycle_through_manual_api_and_ipc(self):
        fixture = test_station.StationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        state={"enabled":[False]*7,"gateAcknowledged":False}
        actions=[]
        def vendor(action):
            if action is not None:
                actions.append(action)
                if action=="ENABLE":state.update(enabled=[True]*7,gateAcknowledged=True)
                if action=="DISABLE":state.update(enabled=[False]*7,gateAcknowledged=False)
                if action=="HOLD":state.update(gateAcknowledged=False)
            return dict(state)
        drive=Mock(side_effect=vendor)
        publish=Mock()
        host=CoreHost(fixture.root/"isolated-library",simulation_twist=publish,simulation_drive=drive)
        with CoreServer(fixture.root/"ipc"/"core.sock",host) as server:
            thread=threading.Thread(target=server.serve_forever);thread.start()
            try:
                owner=RemoteStationOwner(fixture.root/"ipc"/"core.sock")
                instance=owner.station_report()["instanceId"]
                provision_account(fixture.accounts,"devoperator",fixture.password,role="operator")
                fixture.app=StationApplication(identity=IdentityStore(fixture.accounts),owner=owner,
                    dist_root=fixture.dist,origins=[ORIGIN],manual_dev_servo=True)
                def req(target=PATH,**kwargs):
                    return fixture.request(target,host="127.0.0.1:18493",**kwargs)
                login=req("/api/v1/auth/login",method="POST",headers=HEADERS,
                    value={"username":"devoperator","password":fixture.password})
                self.assertEqual(login["status"],200)
                cookie=login["headers"]["Set-Cookie"].split(";")[0]
                def command(action, **overrides):
                    value={"instanceId":instance,"action":action,"sentAt":time.time_ns()//1_000_000,**overrides}
                    return req(PATH+"/drive",method="POST",cookie=cookie,headers=HEADERS,value=value)
                def key(code, **overrides):
                    value=self.intent(instance,code,**overrides)
                    return req(method="POST",cookie=cookie,headers=HEADERS,value=value)
                initial=req(cookie=cookie,headers=HEADERS)["json"]
                self.assertEqual(initial["schema"],"vision.api.manual-dev-servo.v1")
                self.assertEqual(initial["drive"],state)
                self.assertEqual(command("ENABLE",sentAt=1)["status"],503)
                self.assertEqual(command("ENABLE",instanceId="b"*32)["status"],503)
                self.assertEqual(key("ArrowUp")["status"],503)
                self.assertEqual(actions,[])
                publish.assert_not_called()
                enabled=command("ENABLE")
                self.assertEqual(enabled["status"],200)
                self.assertEqual(enabled["json"]["drive"],{"enabled":[True]*7,"gateAcknowledged":True})
                for code in (*KEYS,None):
                    intent=self.intent(instance,code)
                    result=req(method="POST",cookie=cookie,headers=HEADERS,value=intent)
                    self.assertEqual(result["status"],200,code)
                    self.assertEqual(result["json"]["schema"],"vision.api.manual-dev-servo.v1")
                    self.assertEqual(result["json"]["instanceId"],instance)
                    publish.assert_called_with(velocity(intent,now_ms=intent["sentAt"]),intent["sentAt"])
                self.assertEqual(publish.call_count,13)
                self.assertEqual(key("ArrowUp",sentAt=1)["status"],503)
                self.assertEqual(key("ArrowUp",instanceId="b"*32)["status"],503)
                state["enabled"]=[True]*6+[None]
                self.assertEqual(key("ArrowUp")["status"],503)
                state["enabled"]=[True]*7
                self.assertEqual(command("HOLD")["json"]["drive"],{"enabled":[True]*7,"gateAcknowledged":False})
                self.assertEqual(key("ArrowUp")["status"],503)
                self.assertEqual(command("DISABLE")["json"]["drive"],{"enabled":[False]*7,"gateAcknowledged":False})
                self.assertEqual(key("ArrowUp")["status"],503)
                self.assertEqual(publish.call_count,13)
                self.assertEqual(actions,["ENABLE","HOLD","DISABLE"])
                # The simulation endpoints must remain unavailable on the DEV listener.
                for path in ("/api/v1/simulation/servo","/api/v1/simulation/drive"):
                    self.assertEqual(req(path,method="POST",cookie=cookie,headers=HEADERS,
                        value=self.intent(instance))["status"],405)
                self.assertEqual(publish.call_count,13)
            finally:
                server.shutdown();thread.join()

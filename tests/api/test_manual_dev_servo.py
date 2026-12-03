"""Disconnected physical DEV input: actual auth/socket boundary with a test publisher."""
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

    def test_isolated_drive_fixture_through_manual_api_and_ipc(self):
        fixture = test_station.StationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        state={"enabled":[False]*7,"gateAcknowledged":False}
        actions=[]
        def vendor(action):
            if action is not None:
                actions.append(action)
                if action=="ENABLE":state.update(enabled=[True]*7)
                if action=="DISABLE":state.update(enabled=[False]*7)
                if action=="HOLD":state.update(gateAcknowledged=False)
            return dict(state)
        drive=Mock(side_effect=vendor)
        host=CoreHost(fixture.root/"isolated-library",simulation_twist=Mock(),simulation_drive=drive)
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
                self.assertEqual(req(cookie=cookie,headers=HEADERS)["json"]["drive"],state)
                self.assertEqual(command("ENABLE",sentAt=1)["status"],503)
                self.assertEqual(command("ENABLE",instanceId="b"*32)["status"],503)
                self.assertEqual(actions,[])
                self.assertEqual(command("ENABLE")["json"]["drive"]["enabled"],[True]*7)
                self.assertEqual(command("HOLD")["json"]["drive"]["gateAcknowledged"],False)
                self.assertEqual(command("DISABLE")["json"]["drive"]["enabled"],[False]*7)
                self.assertEqual(actions,["ENABLE","HOLD","DISABLE"])
            finally:
                server.shutdown();thread.join()

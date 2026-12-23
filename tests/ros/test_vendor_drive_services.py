"""Stock ROS service message contracts; no ROS node, CAN, or live requests."""
import unittest
import sys
import types
from dataclasses import dataclass
from unittest.mock import Mock, call, patch

from vision_station.servo_input import DevServoPublisher, velocity, vendor_drive_action, vendor_gate_request


@dataclass
class BoolRequest:
    data: bool = False


@dataclass
class BoolResponse:
    success: bool = False


@dataclass
class EmptyMessage:
    pass


class VendorDriveServicesTest(unittest.TestCase):
    def setUp(self):
        # Stub message contracts too: never import ROS or create a context.
        services = types.ModuleType("std_srvs.srv")
        services.Empty = types.SimpleNamespace(Request=EmptyMessage, Response=EmptyMessage)
        services.SetBool = types.SimpleNamespace(Request=BoolRequest, Response=BoolResponse)
        package = types.ModuleType("std_srvs")
        package.srv = services
        modules = patch.dict(sys.modules, {"std_srvs": package, "std_srvs.srv": services})
        modules.start()
        self.addCleanup(modules.stop)
        from std_srvs.srv import Empty, SetBool
        self.empty=Empty
        self.boolean=SetBool
        self.trace=Mock()
        self.trace.invoke.side_effect=lambda name, request: (
            Empty.Response() if name=="emergency_stop" else SetBool.Response(success=True))

    def action(self, action):
        vendor_drive_action(action, invoke=self.trace.invoke,
                            acknowledge_gate=self.trace.ack, confirm_drives=self.trace.confirm)

    def test_enable_never_opens_gate(self):
        self.action("ENABLE")
        self.assertEqual(self.trace.mock_calls,[
            call.invoke("enable_agx_arm",self.boolean.Request(data=True)),
            call.confirm(True)])

    def test_hold_closes_gate_and_only_requests_stop(self):
        self.action("HOLD")
        self.assertEqual(self.trace.mock_calls,[
            call.ack(None),call.invoke("control_enable",self.boolean.Request(data=False)),
            call.ack(False),call.invoke("emergency_stop",self.empty.Request())])

    def test_disable_closes_gate_and_confirms_drives_off(self):
        self.action("DISABLE")
        self.assertEqual(self.trace.mock_calls,[
            call.ack(None),call.invoke("control_enable",self.boolean.Request(data=False)),
            call.ack(False),call.invoke("enable_agx_arm",self.boolean.Request(data=False)),
            call.confirm(False)])

    def test_hold_requests_stop_even_when_gate_closure_is_unconfirmed(self):
        for result, error in ((self.boolean.Response(success=False), RuntimeError),
                              (TimeoutError("unknown gate outcome"), TimeoutError)):
            with self.subTest(result=result):
                self.trace.reset_mock()
                self.trace.invoke.side_effect = [result, self.empty.Response()]
                with self.assertRaises(error):
                    self.action("HOLD")
                self.assertEqual(self.trace.mock_calls, [
                    call.ack(None), call.invoke("control_enable", self.boolean.Request(data=False)),
                    call.invoke("emergency_stop", self.empty.Request())])

    def test_disable_requires_acknowledged_gate_closure(self):
        self.trace.invoke.side_effect = [self.boolean.Response(success=False)]
        with self.assertRaises(RuntimeError):
            self.action("DISABLE")
        self.assertEqual(self.trace.mock_calls, [
            call.ack(None), call.invoke("control_enable", self.boolean.Request(data=False))])

    def test_enable_rejection_does_not_confirm_or_retry(self):
        self.trace.invoke.side_effect=None
        self.trace.invoke.return_value=self.boolean.Response(success=False)
        with self.assertRaises(RuntimeError): self.action("ENABLE")
        self.assertEqual(self.trace.mock_calls,[
            call.invoke("enable_agx_arm",self.boolean.Request(data=True))])

    def test_unknown_service_outcome_no_retry(self):
        self.trace.invoke.side_effect=TimeoutError("unknown")
        with self.assertRaises(TimeoutError): self.action("ENABLE")
        self.assertEqual(self.trace.mock_calls,[
            call.invoke("enable_agx_arm",self.boolean.Request(data=True))])

    def test_missing_stop_response_is_not_a_confirmed_hold(self):
        self.trace.invoke.side_effect=[self.boolean.Response(success=True),None]
        with self.assertRaises(RuntimeError): self.action("HOLD")
        self.assertEqual(self.trace.mock_calls,[
            call.ack(None),call.invoke("control_enable",self.boolean.Request(data=False)),
            call.ack(False),call.invoke("emergency_stop",self.empty.Request())])

    def test_missing_drive_feedback_does_not_retry_or_open_gate(self):
        self.trace.confirm.side_effect=RuntimeError("no feedback")
        with self.assertRaises(RuntimeError): self.action("ENABLE")
        self.assertEqual(self.trace.mock_calls,[
            call.invoke("enable_agx_arm",self.boolean.Request(data=True)),call.confirm(True)])

    def test_unknown_action_does_not_call_services(self):
        with self.assertRaises(ValueError): self.action("RESTART")
        self.assertEqual(self.trace.mock_calls,[])

    def test_explicit_gate_command_uses_stock_service(self):
        vendor_gate_request(self.trace.invoke,self.trace.ack,True)
        self.assertEqual(self.trace.mock_calls,[
            call.ack(None),call.invoke("control_enable",self.boolean.Request(data=True)),call.ack(True)])

    def test_expiry_during_service_wait_or_executor_setup_prevents_send(self):
        for stage in ("discovery", "executor", None):
            with self.subTest(stage=stage):
                now = [1_000_000_000]
                def delay(where):
                    if stage == where:
                        now[0] += 151_000_000
                    return True
                transport = object.__new__(DevServoPublisher)
                transport.context = object()
                transport.node = object()
                transport.drive_owner = Mock(return_value=True)
                client = Mock()
                client.wait_for_service.side_effect = lambda **kw: delay("discovery")
                client.call_async.return_value.done.return_value = True
                client.call_async.return_value.result.return_value = self.boolean.Response(success=True)
                transport.drive_clients = {"control_enable": client}
                ros = types.ModuleType("rclpy")
                ros.spin_until_future_complete = Mock()
                executors = types.ModuleType("rclpy.executors")
                executor = Mock()
                def construct(**kw):
                    delay("executor")
                    return executor
                executors.SingleThreadedExecutor = construct
                intent = {"instanceId": "a" * 32, "key": "ArrowUp",
                          "linearMmS": 1, "angularDegS": 1, "sentAt": 1000}
                with patch.dict(sys.modules, {"rclpy": ros, "rclpy.executors": executors}), \
                     patch("vision_station.servo_input.time.time_ns", side_effect=lambda: now[0]):
                    if stage is None:
                        transport.invoke_drive("control_enable", self.boolean.Request(True),
                                               before_send=lambda: velocity(intent))
                        client.call_async.assert_called_once()
                        ros.spin_until_future_complete.assert_called_once()
                    else:
                        with self.assertRaisesRegex(ValueError, "expired MANUAL input"):
                            transport.invoke_drive("control_enable", self.boolean.Request(True),
                                                   before_send=lambda: velocity(intent))
                        client.call_async.assert_not_called()
                        ros.spin_until_future_complete.assert_not_called()
                executor.shutdown.assert_called_once()


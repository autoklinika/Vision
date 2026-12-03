"""Stock ROS service message contracts; no ROS node, CAN, or live requests."""
import unittest
from unittest.mock import Mock, call

from vision_station.servo_input import vendor_drive_action, vendor_gate_request


class VendorDriveServicesTest(unittest.TestCase):
    def setUp(self):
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

    def test_gate_rejection_does_not_continue_or_claim_acknowledgement(self):
        for action in ("HOLD","DISABLE"):
            with self.subTest(action=action):
                self.trace.reset_mock()
                self.trace.invoke.side_effect=None
                self.trace.invoke.return_value=self.boolean.Response(success=False)
                with self.assertRaises(RuntimeError): self.action(action)
                self.assertEqual(self.trace.mock_calls,[
                    call.ack(None),call.invoke("control_enable",self.boolean.Request(data=False))])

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


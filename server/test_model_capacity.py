"""Exercise the actual capacity gate given to the lab and the App's shared budget."""
from contextlib import ExitStack
import unittest
from unittest.mock import patch

import server


class ModelCapacityTests(unittest.TestCase):
    def test_lab_cannot_take_the_last_two_app_slots(self):
        request = server.Handler.__new__(server.Handler)
        request.path, request.command = '/guiguillm/api/sessions', 'POST'
        with patch.object(server.lab_api, 'route') as route:
            request.dispatch(None)
        lab_capacity = route.call_args.kwargs['model_capacity']
        with ExitStack() as active:
            for _ in range(6):
                active.enter_context(lab_capacity())
            with self.assertRaises(server.Fault) as denied:
                active.enter_context(lab_capacity())
            self.assertEqual((denied.exception.status, denied.exception.code), (429, 'busy'))
            active.enter_context(server.gated())
            active.enter_context(server.gated())
            with self.assertRaises(server.Fault):
                active.enter_context(server.gated())

    def test_rejected_lab_requests_do_not_leak_capacity(self):
        with ExitStack() as active:
            for _ in range(8):
                active.enter_context(server.gated())
            with self.assertRaises(server.Fault):
                active.enter_context(server.lab_capacity())
        with self.assertRaises(TimeoutError), server.lab_capacity():
            raise TimeoutError()
        with ExitStack() as active:
            for _ in range(6):
                active.enter_context(server.lab_capacity())

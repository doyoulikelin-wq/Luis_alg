"""Compare the client-computed flow links with the backend's independent calendar and channel selection."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "llm"))
sys.path.insert(0, str(ROOT / "shape"))
import shape_context
from storage import Fault


class ShapeContextParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        output = subprocess.check_output(["node", str(ROOT / "shape/test_shape.cjs"), "--json"], text=True)
        cls.fixture = json.loads(output)
        cls.profile = dict(calendar="solar", year=2000, month=1, day=2, hour=3, minute=4,
                           gender=cls.fixture["gender"], hour_known=True, birth_timezone=cls.fixture["timezone"])

    def test_client_selections_round_trip(self):
        self.assertEqual(list(shape_context.birth_chart(self.profile)[1].values()), self.fixture["pillars"])
        for link in self.fixture["matches"]:
            with self.subTest(**link):
                payload = dict(version=2, mode="explicit", profile_revision="fixture", screen="compare",
                               observed_at=self.fixture["observed_at"], timezone=self.fixture["timezone"], **link)
                selected = shape_context.validate(payload, self.profile, "fixture")
                self.assertEqual(selected, payload)
                self.assertIn("本命落点", shape_context.describe("为什么这个核亮", selected, self.profile))
                with self.assertRaises(Fault) as invalid:
                    shape_context.validate({**payload, "target_slot": (payload["target_slot"] + 2) % 8},
                                           self.profile, "fixture")
                self.assertEqual(invalid.exception.code, "invalid_shape_context")
                with self.assertRaises(Fault) as outdated:
                    shape_context.validate(payload, self.profile, "new-fixture")
                self.assertEqual(outdated.exception.code, "profile_changed")


if __name__ == "__main__":
    unittest.main()

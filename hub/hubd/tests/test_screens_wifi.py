"""Who is on the screens' own Wi-Fi (screens_wifi.py), with a made-up access point."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import screens_wifi  # noqa: E402

LIST = ("3@1;192.168.1.1;--;AA:AA:AA:AA:AA:01;wired;;100;Allow@2;0.0.0.0;--;AA:AA:AA:AA:AA:02;wireless;172;73;Allow"
        "@3;192.168.1.3;A;B;AA:AA:AA:AA:AA:03;wireless;;80;Allow")
NEIGHBOURS = """IP address       HW type     Flags       HW address            Mask     Device
192.168.1.1      0x1         0x2         aa:aa:aa:aa:aa:01     *        eth0
192.168.1.2      0x1         0x2         aa:aa:aa:aa:aa:02     *        eth0
192.168.1.3      0x1         0x2         aa:aa:aa:aa:aa:03     *        eth0
192.168.1.9      0x1         0x0         00:00:00:00:00:00     *        eth0
"""


class ScreensWifiTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.now, self.asked, self.logged = 100.0, [], []
        self.codes = {}
        self.password_path = os.path.join(folder, "password")
        with open(self.password_path, "w") as f:
            f.write("a<b&c\n")
        neighbours = os.path.join(folder, "arp")
        with open(neighbours, "w") as f:
            f.write(NEIGHBOURS)
        self.make = lambda **cfg: screens_wifi.ScreensWifi(
            cfg, self.password_path, log=self.logged.append, neighbours=neighbours, clock=lambda: self.now,
            access_point=screens_wifi.Netgear("192.168.1.8", post=self.post))
        self.wifi = self.make()

    def post(self, url, body, headers):
        action = headers["SOAPAction"].split("#")[1]
        self.asked.append((action, body.decode(), headers.get("Cookie")))
        answer = {"Get5GInfo": "<NewSSID>Tom &amp; Jo-5G</NewSSID>",
                  "GetAttachDevice": "<NewAttachDevice>%s</NewAttachDevice>" % LIST}.get(action, "")
        return (answer + "<ResponseCode>%s</ResponseCode>" % self.codes.get(action, "000"),
                "Token=abc; Path=/" if action == "SOAPLogin" else None)

    def test_who_is_on_it(self):
        self.assertIsNone(self.wifi.has("192.168.1.2"))                     # not asked yet
        self.assertEqual(self.wifi.look(), screens_wifi.ASK_EVERY_S)
        self.assertEqual(self.wifi.name(), "Tom & Jo")
        self.assertIs(self.wifi.has("::ffff:192.168.1.2"), True)
        self.assertIs(self.wifi.has("192.168.1.3"), True)                   # a name with a ";" in it
        self.assertIs(self.wifi.has("192.168.1.1"), False)                  # listed, but by cable
        self.assertEqual(self.wifi.others(["192.168.1.2", "192.168.1.1", None]), 1)
        for unknown in ("192.168.1.9", "192.168.1.77", "fe80::1", None):
            self.assertIsNone(self.wifi.has(unknown))

    def test_one_sign_in_for_many_lists(self):
        self.wifi.look()
        self.wifi.look()
        self.assertEqual([action for action, _, _ in self.asked],
                         ["SOAPLogin", "Get5GInfo", "GetAttachDevice", "GetAttachDevice"])
        self.assertIn("<Password>a&lt;b&amp;c</Password>", self.asked[0][1])
        self.assertEqual(self.asked[-1][2], "Token=abc")

    def test_a_session_that_ended_is_made_again_and_the_old_list_runs_out(self):
        self.wifi.look()
        self.codes["GetAttachDevice"] = "401"
        for _ in range(3):
            self.assertEqual(self.wifi.look(), screens_wifi.ASK_EVERY_S)
        self.assertEqual(len(self.logged), 1)                               # said once
        self.assertIs(self.wifi.has("192.168.1.2"), True)
        self.now += screens_wifi.LIST_GOOD_FOR_S
        self.assertIsNone(self.wifi.has("192.168.1.2"))
        self.assertIsNone(self.wifi.name())
        del self.codes["GetAttachDevice"]
        self.wifi.look()
        self.assertIs(self.wifi.has("192.168.1.2"), True)

    def test_a_wrong_password_is_not_tried_again_and_again(self):
        self.codes["SOAPLogin"] = "401"
        self.assertEqual(self.wifi.look(), screens_wifi.REFUSED_WAIT_S)
        self.assertEqual(len(self.asked), 1)
        self.assertNotIn("a<b&c", "".join(self.logged))
        os.remove(self.password_path)
        self.assertEqual(self.wifi.look(), screens_wifi.REFUSED_WAIT_S)
        self.assertEqual(len(self.asked), 1)                                # without one it isn't asked at all

    def test_from_the_settings(self):
        self.wifi = self.make(name="Gallery")                               # the user's own word for it
        self.wifi.look()
        self.assertEqual(self.wifi.name(), "Gallery")
        made = screens_wifi.ScreensWifi({"type": "netgear", "address": "192.168.1.8"}, self.password_path)
        self.assertIsInstance(made.access_point, screens_wifi.Netgear)
        for none in (None, {"type": None}, {"type": "netgear", "address": None},
                     {"type": "toaster", "address": "192.168.1.8"}):
            nothing = screens_wifi.ScreensWifi(none, self.password_path)
            nothing.run(stop=None)                                          # over at once
            self.assertIsNone(nothing.has("192.168.1.2"))


if __name__ == "__main__":
    unittest.main()

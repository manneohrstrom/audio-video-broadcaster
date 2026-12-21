"""Phone notifications (notify.py): what goes to ntfy, and that nothing is sent without a topic."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import notify  # noqa: E402


class NotifierTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.topic_path = os.path.join(self.tmp, "ntfy_topic")
        self.posts = []
        self.notifier = notify.Notifier(self.topic_path, post=lambda url, body: self.posts.append((url, json.loads(body))),
                                        background=False, log=lambda text: None)

    def set_topic(self, text):
        with open(self.topic_path, "w") as f:
            f.write(text)

    def test_without_a_topic_nothing_is_sent(self):
        self.assertFalse(self.notifier.configured())
        self.assertFalse(self.notifier.send("Session ready", "2 takes"))
        self.assertEqual(self.posts, [])
        with self.assertRaises(notify.NotConfigured):
            self.notifier.send_now("Test", "hello")

    def test_a_topic_name_goes_to_ntfy_sh_as_json(self):
        self.set_topic("studio-k3j9x2q8w\n")
        self.assertTrue(self.notifier.send("Video ready: Blue in Grün", "11:02 · 9.1 GB", priority=notify.HIGH,
                                           tags=["film_frames"]))
        url, document = self.posts[0]
        self.assertEqual(url, "https://ntfy.sh/")
        self.assertEqual(document, {"topic": "studio-k3j9x2q8w", "title": "Video ready: Blue in Grün",
                                    "message": "11:02 · 9.1 GB", "priority": 4, "tags": ["film_frames"],
                                    "click": notify.HUB_PAGE})

    def test_a_whole_url_picks_another_server(self):
        self.set_topic("https://ntfy.example.org/studio-topic/")
        self.notifier.send("Hi", "there", click=None)
        url, document = self.posts[0]
        self.assertEqual((url, document["topic"]), ("https://ntfy.example.org/", "studio-topic"))
        self.assertNotIn("click", document)

    def test_a_failed_send_is_logged_not_raised(self):
        self.set_topic("studio-topic")
        logged = []

        def broken(url, body):
            raise OSError("network is unreachable")
        notifier = notify.Notifier(self.topic_path, post=broken, background=False, log=logged.append)
        self.assertTrue(notifier.send("Hi", "there"))
        self.assertIn("network is unreachable", logged[0])
        with self.assertRaises(OSError):
            notifier.send_now("Hi", "there")


class TextTest(unittest.TestCase):
    def test_durations_and_sizes(self):
        self.assertEqual(notify.duration_text(662), "11:02")
        self.assertEqual(notify.duration_text(3725), "1:02:05")
        self.assertEqual(notify.size_text(9_100_000_000), "9.1 GB")
        self.assertEqual(notify.size_text(640_000_000), "640 MB")

    def test_names_from_the_hub_page(self):
        names = {"takes": {"20261208-204906": "Sunday jam"}, "cameras": {"phone-k7q2": "Paul's Pixel"}}
        self.assertEqual(notify.take_label("20261208-204906", names), "Sunday jam (20261208-204906)")
        self.assertEqual(notify.take_label("20261208-210000", names), "20261208-210000")
        self.assertEqual(notify.camera_label("phone-k7q2-part2", names), "Paul's Pixel")
        self.assertEqual(notify.camera_label("phone-zz11", names, "Pixel 7"), "Pixel 7")


if __name__ == "__main__":
    unittest.main()

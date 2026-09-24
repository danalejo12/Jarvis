import time
import unittest
from app.tools.notifications import Notification, NotificationScheduler

class TestNotification(unittest.TestCase):
    def test_send_notification(self):
        scheduler = NotificationScheduler()
        scheduler.schedule_notification('Test Message', 1)
        start_time = time.time()
        scheduler.send_notifications()
        end_time = time.time()
        self.assertTrue(end_time - start_time >= 1)

if __name__ == '__main__':
    unittest.main()
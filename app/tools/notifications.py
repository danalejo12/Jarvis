import time

class Notification:
    def __init__(self, message, delay):
        self.message = message
        self.delay = delay

    def send(self):
        time.sleep(self.delay)
        print(f'Notification: {self.message}')

class NotificationScheduler:
    def __init__(self):
        self.notifications = []

    def schedule_notification(self, message, delay):
        notification = Notification(message, delay)
        self.notifications.append(notification)

    def send_notifications(self):
        for notification in self.notifications:
            notification.send()

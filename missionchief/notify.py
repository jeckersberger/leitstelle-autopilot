"""Desktop notification through Windows itself, no extra package needed. Does nothing on other systems."""
import os
import subprocess
from xml.sax.saxutils import escape, quoteattr

APP_ID = r"{1AC14E77-02E7-4E5D-B744-2E4FF4F9F5C8}\WindowsPowerShell\v1.0\powershell.exe"  # a registered sender
_SCRIPT = """
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($env:BOT_TOAST_XML)
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:BOT_TOAST_APP).Show($toast)
"""


def toast_xml(title, text, url=None):
    """The notification; a click opens `url`."""
    click = f' activationType="protocol" launch={quoteattr(url)}' if url else ""
    return (f'<toast{click}><visual><binding template="ToastGeneric"><text>{escape(title)}</text>'
            f'<text>{escape(text)}</text></binding></visual></toast>')


def show(title, text, url=None):
    """Shows the notification; True if Windows accepted it. Never raises."""
    if os.name != "nt":
        return False
    try:  # the texts travel as environment variables, so they can never become part of the script
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT], capture_output=True, timeout=30,
            env={**os.environ, "BOT_TOAST_XML": toast_xml(title, text, url), "BOT_TOAST_APP": APP_ID},
            creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
        return result.returncode == 0 and not result.stderr
    except (OSError, subprocess.SubprocessError):
        return False

import os
import time
from dataclasses import dataclass, field
from queue import Queue
from socket import socket
from threading import Lock, Thread
import pickle

import win32api
import win32con

from PyQt6.QtCore import QBuffer

from sp2mp.screenshotter import ScreenShotter

from enum import Enum

from sp2mp.tunnel import Tunnel
from sp2mp.crypt import aes_encrypt


class EventProtocol(Enum):
    KEYBOARD = b"\01"


@dataclass
class KeyboardEvent:
    key_code: int
    key_down: bool


@dataclass
class Client:
    host: str
    port: int
    queue: Queue = field(default_factory=Queue)
    sender_thread: Thread = field(init=False, default=None)
    client_thread: Thread = field(init=False, default=None)
    socket: socket = field(init=False, default=None)


class Broadcaster:
    _hwnd: int
    _clients: list[Client]
    _screenshot_thread: Thread
    _lock: Lock
    _fps: int
    _key: bytes
    _tunnel: Tunnel
    _enable_crypt: bool

    def __init__(self, hwnd: int, hosts: list[str], ports: list[int], enable_crypt: bool, key: bytes = b"") -> None:
        self._hwnd = hwnd
        self._clients = [Client(host, port) for host, port in zip(hosts, ports)]
        self._lock = Lock()
        self._fps = 60
        self._key = key
        self._enable_crypt = enable_crypt
        self._tunnel = Tunnel()

        if self._enable_crypt and not self._key:
            raise ValueError("Encryption enabled but no key provided.")

    def add_new_client(self, host: str, port: int, auto_broadcast: bool = False) -> None:
        client = Client(host, port)
        self._clients.append(client)
        if auto_broadcast:
            self._begin_client_thread(client)

    def _begin_client_thread(self, client: Client) -> None:
        # Thread to send screenshots to the client.
        thread = Thread(target=self._send_screenshots, args=(client,))
        thread.daemon = True
        thread.start()
        client.sender_thread = thread

        # Thread to receive key and mouse events from the client.
        thread = Thread(target=self._recv_events, args=(client,))
        thread.daemon = True
        thread.start()
        client.client_thread = thread

    def broadcast(self) -> None:
        self._screenshot_thread = Thread(target=self._screenshot_loop, args=(self._fps,))
        self._screenshot_thread.daemon = True
        self._screenshot_thread.start()

        for client in self._clients:
            self._begin_client_thread(client)

    def reset_hwnd(self, hwnd: int) -> None:
        with self._lock:
            self._hwnd = hwnd

        # Reset the screenshot thread to use the new hwnd.
        if self._screenshot_thread and self._screenshot_thread.is_alive():
            self._screenshot_thread.join(timeout=1)
            self._screenshot_thread = Thread(target=self._screenshot_loop, args=(self._fps,))
            self._screenshot_thread.daemon = True
            self._screenshot_thread.start()

    def _screenshot_loop(self, fps: int) -> None:
        while True:
            screenshot = ScreenShotter.take_screenshot(self._hwnd)
            for client in self._clients:
                client.queue.put(screenshot)

            # Sleep to maintain the desired FPS
            time.sleep(1 / fps)

    def _send_screenshots(self, client: Client) -> None:
        client.socket = socket()
        client.socket.connect((client.host, client.port))

        while True:
            screenshot = client.queue.get()
            if screenshot is None:
                break

            # Serialize the screenshot and send it over the socket.
            buffer = QBuffer()
            buffer.open(QBuffer.OpenModeFlag.WriteOnly)
            screenshot.save(buffer, "JPG")
            data = buffer.data() + b"\n"  # Append newline to indicate end of image data
            data = data.data()
            if self._enable_crypt:
                dtaa = aes_encrypt(self._key, data)
            client.socket.sendall(data)

            # Close the buffer after sending, and mark the task as done.
            buffer.close()
            client.queue.task_done()

    def _recv_events(self, client: Client) -> None:
        # Wait for the server to create the socket.
        while client.socket is None:
            pass
        time.sleep(1)

        # Receive key and mouse events from the client.
        while True:
            data = client.socket.recv(1024)
            if not data:
                break

            if data[0] == EventProtocol.KEYBOARD.value[0]:
                self._handle_keyboard_event(data[1:])

    def _handle_keyboard_event(self, data: bytes) -> None:
        key_event = pickle.loads(data)

        # Send key events to this machine.
        if key_event.key_down:
            win32api.PostMessage(self._hwnd, win32con.WM_KEYDOWN, key_event.key_code, 0)
        else:
            win32api.PostMessage(self._hwnd, win32con.WM_KEYUP, key_event.key_code, 0)

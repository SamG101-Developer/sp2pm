from pyngrok import ngrok


class Tunnel:
    """
    Allow the client, say localhost:20000, to also broadcast through a HTTP tunnel so devices on different networks can
    access the stream. This will use encryption to hide the content from non-authorized viewers.
    """

    def __init__(self) -> None:
        self._url = ngrok.connect("30000")
        print(f"Ngrok tunnel established at {self._url}")

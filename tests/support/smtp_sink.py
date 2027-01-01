"""A mail server of the tests' own on this machine: it takes every mail and keeps it."""

import contextlib
import socketserver
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field


@dataclass
class Sink:
    """What a mail server got. `extensions` are the lines it offers after EHLO."""

    port: int = 0
    extensions: tuple[str, ...] = ()
    commands: list[str] = field(default_factory=list)
    mails: list[bytes] = field(default_factory=list)


@contextlib.contextmanager
def mail_server(sink: Sink) -> Iterator[Sink]:
    class Session(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.say("220 sink")
            while line := self.rfile.readline():
                command = line.decode("utf-8", "replace").strip()
                sink.commands.append(command)
                verb = command.split(" ", 1)[0].upper()
                if verb == "EHLO":
                    offered = ("sink", *sink.extensions)
                    for number, extension in enumerate(offered, 1):
                        dash = " " if number == len(offered) else "-"
                        self.say(f"250{dash}{extension}")
                elif verb == "AUTH":
                    self.say("235 ok")
                elif verb == "DATA":
                    self.say("354 go on")
                    mail = b""
                    while (part := self.rfile.readline()) not in (b".\r\n", b""):
                        mail += part
                    sink.mails.append(mail)
                    self.say("250 ok")
                elif verb == "QUIT":
                    self.say("221 bye")
                    return
                else:
                    self.say("250 ok")

        def say(self, line: str) -> None:
            self.wfile.write(line.encode() + b"\r\n")

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    with Server(("127.0.0.1", sink.port), Session) as server:
        sink.port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield sink
        finally:
            server.shutdown()

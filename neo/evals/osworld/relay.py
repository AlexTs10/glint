"""One loopback connection at a time over Docker exec's stdin/stdout."""

import contextlib
import socket
import struct
import sys
import threading

SIZE = struct.Struct("!I")
CHUNK = 64 * 1024


def pipe(sock, src, dest):
    """Frame TCP chunks so closing one Drive session leaves stdio ready for the next."""

    def from_socket():
        try:
            while data := sock.recv(CHUNK):
                dest.write(SIZE.pack(len(data)) + data)
                dest.flush()
        finally:
            dest.write(SIZE.pack(0))
            dest.flush()

    sender = threading.Thread(target=from_socket, daemon=True)
    sender.start()
    while True:
        header = src.read(SIZE.size)
        if not header:
            raise EOFError("Relay closed")
        (size,) = SIZE.unpack(header)
        if not size:
            break
        if size > CHUNK:
            raise ValueError("Invalid relay packet")
        data = src.read(size)
        if len(data) != size:
            raise EOFError("Unexpected relay EOF")
        sock.sendall(data)
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_WR)
    sender.join(timeout=15)
    if sender.is_alive():
        raise TimeoutError("Drive relay did not close")


def serve():
    source, dest = sys.stdin.buffer, sys.stdout.buffer
    with socket.create_server(("127.0.0.1", 18710)) as server:
        dest.write(b"ready\n")
        dest.flush()
        while True:
            sock, _ = server.accept()
            with sock:
                dest.write(b"connect\n")
                dest.flush()
                pipe(sock, source, dest)


if __name__ == "__main__":
    serve()

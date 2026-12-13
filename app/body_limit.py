"""Request-body size limit that counts the bytes actually received.

Checking only the Content-Length header misses chunked uploads, which carry no
such header. For methods that can carry a body, this middleware reads the body
up to the limit before the application sees it (the limit is small, so
buffering it is cheap) and answers 413 as soon as the limit is crossed.
"""
import json

MAX_BODY_BYTES = 65_536
BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class BodyLimitMiddleware:
    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in BODY_METHODS:
            return await self.app(scope, receive, send)
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            return await self.too_large(send)

        messages, received = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            received += len(message.get("body", b""))
            if received > self.max_bytes:
                return await self.too_large(send)
            messages.append(message)
            if not message.get("more_body", False):
                break

        replay = iter(messages)

        async def replayed():
            message = next(replay, None)
            return message if message is not None else await receive()

        await self.app(scope, replayed, send)

    async def too_large(self, send):
        body = json.dumps({"detail": "Yêu cầu quá lớn."}).encode()
        await send({"type": "http.response.start", "status": 413, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
            (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})

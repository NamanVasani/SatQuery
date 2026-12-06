"""Count streaming multipart bytes before a parser can spool an unlimited file."""

from fastapi import HTTPException


class UploadBodyLimit:
    """ASGI middleware that rejects request bodies over a size limit."""

    def __init__(self, app, max_bytes=51 * 1024 * 1024):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/uploads/"):
            return await self.app(scope, receive, send)
        consumed = 0

        async def bounded_receive():
            nonlocal consumed
            message = await receive()
            if message["type"] == "http.request":
                consumed += len(message.get("body", b""))
                if consumed > self.max_bytes:
                    raise HTTPException(413, "Upload request exceeds the 50 MiB file limit")
            return message

        return await self.app(scope, bounded_receive, send)

"""Errors raised by the business layer. The API turns them into {"detail": "..."} responses."""


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message

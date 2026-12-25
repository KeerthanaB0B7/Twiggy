"""Service-layer errors. Messages are written so a model (or user) can act on them."""


class ServiceError(Exception):
    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.message = message
        self.code = code
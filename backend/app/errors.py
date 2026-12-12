"""Errors with a stable code the client can act on."""


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


class ModelUnavailable(AppError):
    def __init__(
        self, message: str = "The language model is not responding. Please try again shortly."
    ) -> None:
        super().__init__(503, "model_unavailable", message)


class ModelBusy(ModelUnavailable):
    def __init__(self) -> None:
        super().__init__("The assistant has reached its usage limit. Please try again later.")


def not_found(what: str) -> AppError:
    return AppError(404, "not_found", f"{what} not found.")

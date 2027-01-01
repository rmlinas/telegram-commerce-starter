class ApiError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "error", extra: dict | None = None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code
        self.extra = extra or {}


class QuoteConflict(Exception):
    def __init__(self, address: dict, shipping_method_id: int, detail: str):
        super().__init__(detail)
        self.address = address
        self.shipping_method_id = shipping_method_id
        self.detail = detail

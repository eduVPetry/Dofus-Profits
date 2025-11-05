from typing import Any

class MockerFixture:
    def patch(self, target: str, *args: Any, **kwargs: Any) -> Any: ...

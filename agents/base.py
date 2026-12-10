from abc import ABC, abstractmethod
from typing import Any

class Agent(ABC):
    @abstractmethod
    def run(self, **context: Any) -> Any:
        raise NotImplementedError

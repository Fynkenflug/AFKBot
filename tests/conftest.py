import pytest
from fake_game import FakeGame


@pytest.fixture
def game():
    return FakeGame()

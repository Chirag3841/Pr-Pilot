from api.auth import is_token_valid

def test_valid():
    assert is_token_valid(100, 50)

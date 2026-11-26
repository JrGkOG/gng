def pytest_configure(config):
    config.addinivalue_line("markers", "slow: waits on real SDK timers (about 10 s); deselect with -m 'not slow'")

"""Hermes dashboard and foreground memory enrollment."""


def register(ctx):
    from .native_setup import start
    start()

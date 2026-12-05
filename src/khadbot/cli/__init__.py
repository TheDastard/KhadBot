"""
cli/__init__.py — Rich-powered CLI for KhadBot's raid review.

Public surface:
    from khadbot.cli import run_cli          # main REPL
"""

from khadbot.cli.cli import run_cli

__all__ = [
    "run_cli",
]

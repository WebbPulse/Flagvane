"""Deliberately broken module for a CI probe."""
import os
import subprocess

def probe( )->int:
    """Fail lint, format, types and bandit."""
    subprocess.call("ls", shell=True)
    return   "text"

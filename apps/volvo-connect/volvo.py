#!/usr/bin/env python3
"""Entry point: python3 volvo.py --help"""
import sys

from volvo_connect.cli import main

if __name__ == "__main__":
    sys.exit(main())

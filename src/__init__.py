"""Pocket Option Signal Entry Optimizer.

A pluggable pipeline that:
  1. Listens for trade signals (pair, direction, expiry) from Telegram.
  2. Buffers a live tick feed for the signaled pair.
  3. Runs a micro-structure entry optimizer to time the strike price.
  4. Hands the final decision to a broker executor to place the trade.

See README.md for setup and architecture notes.
"""

__version__ = "0.1.0"

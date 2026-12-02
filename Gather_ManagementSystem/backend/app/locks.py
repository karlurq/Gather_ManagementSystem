"""Locks shared by the business modules (one server process)."""
import threading

# Makes "is it free?" and "take it" one step: event seats, venue bookings and team assignments.
writes = threading.RLock()

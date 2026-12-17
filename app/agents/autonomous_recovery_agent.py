"""Coordinate safe recovery probes and surface failures for the operation owner."""

from app.services.recovery_service import process_recovery_job, review_native_failures


class AutonomousRecoveryAgent:
    def run_cycle(self):
        outcome = process_recovery_job()
        review_native_failures()
        return outcome


autonomous_recovery_agent = AutonomousRecoveryAgent()

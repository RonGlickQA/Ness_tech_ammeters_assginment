from Ammeters.base_ammeter import AmmeterEmulatorBase
from src.utils.Utils import generate_random_float


class CircutorAmmeter(AmmeterEmulatorBase):
    """Emulator of a CIRCUTOR ammeter: a Rogowski coil, which integrates voltage over time (I = sum of V x dt)."""
    command = b'MEASURE_CIRCUTOR -get_measurement'

    def measure_current(self) -> float:
        """One reading: ten random voltages (0.1-1.0 V) times one random time step (0.001-0.01 s), summed."""
        num_samples = 10
        time_step = generate_random_float(0.001, 0.01)  # Time step (0.001s - 0.01s)
        voltages = [generate_random_float(0.1, 1.0) for _ in range(num_samples)]  # Voltage values

        print(f"CIRCUTOR Ammeter - Voltages: {voltages}, Time Step: {time_step}s")
        current = sum(v * time_step for v in voltages)
        print(f"Current: {current}A")
        return current

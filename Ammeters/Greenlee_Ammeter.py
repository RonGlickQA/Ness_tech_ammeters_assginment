from Ammeters.base_ammeter import AmmeterEmulatorBase
from src.utils.Utils import generate_random_float


class GreenleeAmmeter(AmmeterEmulatorBase):
    """Emulator of a Greenlee ammeter, which measures by Ohm's law (I = V / R)."""
    command = b'MEASURE_GREENLEE -get_measurement'

    def measure_current(self) -> float:
        """One reading: a random voltage (1-10 V) divided by a random resistance (0.1-100 Ohm)."""
        voltage = generate_random_float(1.0, 10.0)  # Random voltage (1V - 10V)
        resistance = generate_random_float(0.1, 100.0)  # Random resistance (0.1Ω - 100Ω)
        current = voltage / resistance
        # "Ohm", not the Greek letter: before Python 3.15, redirected output on Windows cannot write it and crashes
        print(f"Greenlee Ammeter - Voltage: {voltage}V, Resistance: {resistance} Ohm, Current: {current}A")
        return current

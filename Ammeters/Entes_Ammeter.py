from Ammeters.base_ammeter import AmmeterEmulatorBase
from src.utils.Utils import generate_random_float


class EntesAmmeter(AmmeterEmulatorBase):
    """Emulator of an ENTES ammeter, which measures by the Hall effect (I = B x K)."""
    command = b'MEASURE_ENTES -get_data'

    def measure_current(self) -> float:
        """One reading: a random magnetic field (0.01-0.1 T) times a random calibration factor (500-2000)."""
        magnetic_field = generate_random_float(0.01, 0.1)  # Magnetic field strength (0.01T - 0.1T)
        calibration_factor = generate_random_float(500, 2000)  # Calibration factor (500 - 2000)
        current = magnetic_field * calibration_factor
        print(f"ENTES Ammeter - Magnetic Field: {magnetic_field}T, Calibration Factor: {calibration_factor}, "
              f"Current: {current}A")
        return current

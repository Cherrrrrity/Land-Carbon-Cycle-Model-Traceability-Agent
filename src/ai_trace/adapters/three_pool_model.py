"""Synthetic one-day Euler step. Stock units are kg C m-2."""

DT = 1.0
C_INPUT = 2.0
K_VEG = 0.10
K_LITTER_TO_SOIL = 0.20
K_LITTER_RESP = 0.10
K_SOIL_RESP = 0.05


def step(veg: float, litter: float, soil: float) -> tuple[float, float, float]:
    incoming = C_INPUT
    veg_to_litter = K_VEG * veg
    litter_to_soil = K_LITTER_TO_SOIL * litter
    litter_respiration = K_LITTER_RESP * litter
    soil_respiration = K_SOIL_RESP * soil

    veg_next = veg + DT * (incoming - veg_to_litter)
    litter_next = litter + DT * (veg_to_litter - litter_to_soil - litter_respiration)
    soil_next = soil + DT * (litter_to_soil - soil_respiration)
    return veg_next, litter_next, soil_next
